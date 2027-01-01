"""Fork: QR attendance for offline classes, with an optional one-minute paper. The instructor starts attendance; the dialog
projects a code that changes every 30 s; an enrolled student scans it in the
installed app with a registered phone and is marked present, through the same
LMS Live Class Participant rows hand ticks write (lms/lms/offline_class.py).

Students act only on themselves: no student endpoint takes a student argument.
Every submission and registration is a JSON array signed by the phone's two keys,
ECDSA P-256 (not extractable, so it can't leave the phone) and ML-DSA-65
(quantum-resistant); both must verify.

site_config: minute_paper_ip_ranges (the institute's network, default any) and
minute_paper_excluded_ranges (its VPN).
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import random
import secrets
from datetime import timedelta

import frappe
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, mldsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime, nowdate
from frappe.utils.password import get_decrypted_password, set_encrypted_password
from pypika.terms import Criterion, Field

from lms.lms.access.batch import can_run_live_classes
from lms.lms.doctype.minute_paper_response.minute_paper_response import response_name
from lms.lms.frozen_batch import is_learner_in
from lms.lms.gradebook import learners_of
from lms.lms.learner_methods import allow_learners
from lms.lms.offline_class import (
	FINALISE_AFTER,
	ROW_FIELDS,
	add_participant,
	attendance_rows,
	log_attendance,
	managed_class,
	offline_class_row,
	request_meta,
)

ROTATION = 30  # seconds a QR code window lasts
OPEN_MINUTES = 10  # attendance window
SUBMIT_SECONDS = 5 * 60  # from scan to submission
MIN_FEEDBACK = 5
MAX_WORDS, MAX_CHARS, MIN_CHARS = 128, 1500, 3
MAX_MESSAGE = 16 * 1024
REGISTER_TAG, PAPER_TAG = "lms-attendance/register/v1", "lms-attendance/paper/v1"


# --- shared checks -----------------------------------------------------------


def _enrolled(batch: str | None = None) -> bool:
	if batch:
		return is_learner_in(batch)
	return bool(frappe.db.exists("LMS Batch Enrollment", {"member": frappe.session.user}))


def _require_enrolled(batch: str | None = None) -> None:
	if frappe.session.user == "Guest" or not _enrolled(batch):
		frappe.throw(_("Only a batch's students can mark attendance."), frappe.PermissionError)


def _check_network() -> None:
	"""Institute ranges minus the VPN's (site_config). With no minute_paper_ip_ranges
	set, every address is inside; the excluded ranges still apply."""
	ip = ipaddress.ip_address(frappe.local.request_ip or "0.0.0.0")
	allowed = frappe.conf.get("minute_paper_ip_ranges") or []
	excluded = frappe.conf.get("minute_paper_excluded_ranges") or []
	inside = not allowed or any(ip in ipaddress.ip_network(r, strict=False) for r in allowed)
	if not inside or any(ip in ipaddress.ip_network(r, strict=False) for r in excluded):
		frappe.throw(_("Connect to the institute Wi-Fi, without VPN, to mark attendance."))


def is_open(row: frappe._dict) -> bool:
	return row.class_status == "Attendance open" and now_datetime() < get_datetime(row.attendance_closes_at)


def _b64d(value: str) -> bytes:
	return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _redis_key(kind: str, value: str) -> str:
	return f"{frappe.local.site}:minute_paper:{kind}:{value}"


# --- states and finalise -----------------------------------------------------


def finalise(row: frappe._dict) -> None:
	"""Once no submission can still arrive (5 minutes after close), end the period:
	count attendees. Runs on the first request after that,
	so there is no scheduler job; safe to run twice."""
	if row.class_status != "Attendance open" or now_datetime() < (
		get_datetime(row.attendance_closes_at) + FINALISE_AFTER
	):
		return
	attendees = frappe.db.count("LMS Live Class Participant", {"live_class": row.name})
	frappe.db.set_value(
		"LMS Live Class", row.name, {"class_status": "Ended", "attendees": attendees}, update_modified=False
	)
	row.class_status = "Ended"


# --- instructor ----------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def attendance_start(live_class: str, minute_paper: bool = True) -> dict:
	"""Open QR attendance for OPEN_MINUTES, with a new secret."""
	row = managed_class(live_class)
	if str(row.date) != nowdate():
		frappe.throw(_("Attendance can be started only on the class's date."))
	if is_open(row):
		frappe.throw(_("Attendance is already open."))
	set_encrypted_password("LMS Live Class", live_class, secrets.token_hex(32), "qr_secret")
	closes_at = now_datetime() + timedelta(minutes=OPEN_MINUTES)
	frappe.db.set_value(
		"LMS Live Class",
		live_class,
		{
			"class_status": "Attendance open",
			"attendance_closes_at": closes_at,
			"minute_paper": cint(minute_paper),
		},
		update_modified=False,
	)
	return {"closes_at": closes_at}


@frappe.whitelist(methods=["POST"])
def attendance_close(live_class: str) -> dict:
	"""Stop taking scans. Papers of scans already made can still arrive."""
	row = managed_class(live_class)
	if is_open(row):
		frappe.db.set_value(
			"LMS Live Class", live_class, "attendance_closes_at", now_datetime(), update_modified=False
		)
	return {"closed": True}


def _mac(secret: str, live_class: str, window: int) -> str:
	digest = hmac.new(secret.encode(), f"{live_class}|{window}".encode(), hashlib.sha256).digest()
	return base64.b32encode(digest[:16]).decode().rstrip("=")


@frappe.whitelist(methods=["POST"])
def attendance_qr(live_class: str) -> dict:
	"""The current code, as QR modules to project, with the projector's counts."""
	from pyqrcode import create

	row = managed_class(live_class)
	if not is_open(row):
		frappe.throw(_("Attendance isn't open."))
	now = now_datetime()
	window = int(now.timestamp()) // ROTATION
	code = f"{live_class}.{window}.{_mac(get_decrypted_password('LMS Live Class', live_class, 'qr_secret'), live_class, window)}"
	return {
		# Rows of 0/1 modules, quiet zone included; the dialog draws them (no SVG to trust).
		"modules": create(code, error="M").text(quiet_zone=4).split(),
		"next_in": ROTATION - int(now.timestamp()) % ROTATION,
		"closes_in": (get_datetime(row.attendance_closes_at) - now).total_seconds(),
		"present": frappe.db.count("LMS Live Class Participant", {"live_class": live_class}),
		"enrolled": len(learners_of(row.batch_name)),
	}


@frappe.whitelist(methods=["POST"])
def attendance_spot_check(live_class: str, n: int = 5) -> list[dict]:
	"""N random present students, to call out; the missing ones are unticked by hand."""
	present = [row for row in attendance_rows(managed_class(live_class)) if row["present"]]
	picked = random.SystemRandom().sample(present, min(max(n, 0), len(present)))
	return [{key: row[key] for key in ("enrollment", "member_name")} for row in picked]


@frappe.whitelist(methods=["POST"])
def report(live_class: str) -> dict:
	"""Attendance by roll number with the named papers, and the feedback without names,
	once at least MIN_FEEDBACK students gave it, sorted by its text so its order can't be
	matched to the papers' submission times. (It is saved with names: `_save_feedback`.)"""
	row = managed_class(live_class, changing=False)
	feedback = frappe.get_all(
		"Minute Paper Feedback", {"live_class": live_class}, pluck="feedback", order_by="feedback asc"
	)
	return {
		"title": row.title,
		"date": row.date,
		"students": attendance_rows(row),
		"feedback": feedback if len(feedback) >= MIN_FEEDBACK else [],
	}


# --- devices -------------------------------------------------------------------


def _key_id(ecdsa_spki: bytes, mldsa_public: bytes) -> str:
	return hashlib.sha256(ecdsa_spki + mldsa_public).digest()[:8].hex()


def approval_code(key_id: str) -> str:
	code = base64.b32encode(bytes.fromhex(key_id)[:5]).decode()
	return f"{code[:4]}-{code[4:]}"


def _verify(message: str, ecdsa_spki: bytes, mldsa_public: bytes, ecdsa_sig: str, mldsa_sig: str) -> None:
	"""Both signatures over the exact bytes received, or a PermissionError."""
	data = message.encode()
	try:
		ecdsa_key = serialization.load_der_public_key(ecdsa_spki)
		if not isinstance(ecdsa_key, ec.EllipticCurvePublicKey) or ecdsa_key.curve.name != "secp256r1":
			raise ValueError
		raw = _b64d(ecdsa_sig)  # WebCrypto's r||s, not DER
		if len(raw) != 64:
			raise ValueError
		ecdsa_key.verify(
			encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])),
			data,
			ec.ECDSA(hashes.SHA256()),
		)
		mldsa.MLDSA65PublicKey.from_public_bytes(mldsa_public).verify(_b64d(mldsa_sig), data)
	except (InvalidSignature, ValueError, TypeError):
		frappe.throw(
			_("This phone's signature doesn't match. Register the phone again."), frappe.PermissionError
		)


def _parse(message: str, tag: str, length: int) -> list[str]:
	if len(message) > MAX_MESSAGE:
		frappe.throw(_("Invalid message."))
	try:
		items = json.loads(message)
	except ValueError:
		items = None
	if not (isinstance(items, list) and len(items) == length and items[0] == tag) or not all(
		isinstance(i, str) for i in items
	):
		frappe.throw(_("Invalid message."))
	return items


def _device_state(device: frappe._dict | None) -> dict:
	if not device:
		return {"status": None}
	return {
		"status": device.status,
		"code": approval_code(device.key_id) if device.status == "Pending" else None,
	}


@allow_learners
@frappe.whitelist(methods=["POST"])
def device_mine(key_id: str | None = None) -> dict:
	"""This install's device, as the logged-in student sees it, and whether the account
	has no phone yet (its first is accepted at once)."""
	enrolled = frappe.session.user != "Guest" and _enrolled()
	device = (
		frappe.db.get_value(
			"Student Device",
			{"key_id": key_id, "student": frappe.session.user},
			["status", "key_id"],
			as_dict=True,
		)
		if key_id and enrolled
		else None
	)
	has_device = enrolled and frappe.db.exists("Student Device", {"student": frappe.session.user})
	return {
		"enrolled": enrolled,
		**_device_state(device),
		"first_phone": bool(enrolled and not has_device),
	}


@allow_learners
@frappe.whitelist(methods=["POST"])
def device_challenge() -> str:
	"""What the phone signs to register, good for SUBMIT_SECONDS."""
	_require_enrolled()
	_check_network()
	challenge = secrets.token_urlsafe(24)
	frappe.cache.set_value(
		_redis_key("challenge", frappe.session.user), challenge, expires_in_sec=SUBMIT_SECONDS
	)
	return challenge


@allow_learners
@frappe.whitelist(methods=["POST"])
def device_register(message: str, ecdsa_signature: str, mldsa_signature: str) -> dict:
	"""Register the caller's phone by its two public keys, signed by both."""
	student = frappe.session.user
	_require_enrolled()
	_check_network()
	_tag, signed_student, challenge, ecdsa_b64, mldsa_b64 = _parse(message, REGISTER_TAG, 5)
	expected = frappe.cache.get_value(_redis_key("challenge", student))
	if signed_student != student or not expected or not hmac.compare_digest(challenge, expected):
		frappe.throw(_("The registration expired. Try again."))
	ecdsa_spki, mldsa_public = _b64d(ecdsa_b64), _b64d(mldsa_b64)
	_verify(message, ecdsa_spki, mldsa_public, ecdsa_signature, mldsa_signature)
	frappe.cache.delete_value(_redis_key("challenge", student))

	key_id = _key_id(ecdsa_spki, mldsa_public)
	existing = frappe.db.get_value(
		"Student Device", {"key_id": key_id}, ["student", "status", "key_id"], as_dict=True
	)
	if existing:
		if existing.student != student:
			frappe.throw(_("This phone is registered to another student."), frappe.PermissionError)
		return {"key_id": key_id, **_device_state(existing)}

	# A phone belongs to the account, not a batch: the account's first phone is accepted at
	# once, any later one (even after a revoke) waits for an instructor. The row lock on the
	# user keeps two first phones registered together from both being accepted.
	frappe.db.get_value("User", student, "name", for_update=True)
	first = not frappe.db.exists("Student Device", {"student": student})
	status = "Active" if first else "Pending"
	# nosemgrep: lms-unjustified-ignore-permissions - enrollment and both signatures were checked above; the doctype grants System Manager only
	frappe.get_doc(
		{
			"doctype": "Student Device",
			"student": student,
			"status": status,
			"key_id": key_id,
			"ecdsa_public_key": ecdsa_b64,
			"mldsa_public_key": mldsa_b64,
			"registration_message": message,
			"ecdsa_signature": ecdsa_signature,
			"mldsa_signature": mldsa_signature,
			**request_meta(),
		}
	).insert(ignore_permissions=True)
	return {
		"key_id": key_id,
		"status": status,
		"code": approval_code(key_id) if status == "Pending" else None,
	}


def _device_for_instructor(device: str) -> frappe._dict:
	row = frappe.db.get_value("Student Device", device, ["name", "student", "status", "key_id"], as_dict=True)
	batches = frappe.get_all("LMS Batch Enrollment", {"member": row.student}, pluck="batch") if row else []
	if not row or not any(can_run_live_classes(b) for b in batches):
		frappe.throw(
			_("Only an instructor of this student's batch can change their phones."), frappe.PermissionError
		)
	return row


def phone_counts(batch: str) -> dict:
	"""How many of the batch's students have an approved phone, and how many wait for one."""
	rows = frappe.get_all(
		"Student Device",
		{"student": ["in", list(learners_of(batch))], "status": ["in", ["Active", "Pending"]]},
		["status", "student"],
		distinct=True,
	)
	return {
		"approved": sum(r.status == "Active" for r in rows),
		"pending": sum(r.status == "Pending" for r in rows),
	}


def phone_filter(batch: str, phone: str, member: Field) -> Criterion:
	"""The batch dashboard's "Phones waiting" filter: the condition on `member` (a query
	column) for students with a phone waiting for approval. The batch's instructors only."""
	if phone != "waiting":
		frappe.throw(_("Unknown phone filter."))
	if not can_run_live_classes(batch):
		frappe.throw(_("Only this batch's instructors can see students' phones."), frappe.PermissionError)
	Device = frappe.qb.DocType("Student Device")
	return member.isin(frappe.qb.from_(Device).select(Device.student).where(Device.status == "Pending"))


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_batch_phones(batch: str) -> dict[str, dict] | None:
	"""Enrollment -> that learner's phone, for the batch dashboard of whoever approves and revokes
	phones there; None for its other staff. A phone is the account's, so this holds in all their batches."""
	if not can_run_live_classes(batch):
		return None
	learners = learners_of(batch)
	phones: dict[str, dict] = {}
	for device in frappe.get_all(
		"Student Device",
		{"student": ["in", list(learners)]},
		["name", "student", "status", "creation"],
		order_by="creation",  # the latest of each status stays
	):
		phones.setdefault(learners[device.student], {})[device.status] = device
	return {
		enrollment: {
			"status": next(status for status in ("Pending", "Active", "Revoked") if status in mine),
			"pending": mine["Pending"].name if "Pending" in mine else None,
			"pending_since": mine["Pending"].creation if "Pending" in mine else None,
			"active": mine["Active"].name if "Active" in mine else None,
		}
		for enrollment, mine in phones.items()
	}


@frappe.whitelist(methods=["POST"])
def device_approve(device: str, code: str) -> dict:
	"""Approve the student's waiting phone whose code the instructor typed (`device` is any
	of that student's phones: the dashboard row shows one). It becomes their one phone:
	the approved one before it and any other waiting one are revoked."""
	row = _device_for_instructor(device)
	typed = (code or "").replace("-", "").replace(" ", "").upper()
	waiting = frappe.get_all(
		"Student Device", {"student": row.student, "status": "Pending"}, ["name", "key_id"]
	)
	if not waiting:
		frappe.throw(_("No phone of this student is waiting for approval."))
	match = next(
		(d for d in waiting if hmac.compare_digest(typed, approval_code(d.key_id).replace("-", ""))),
		None,
	)
	if not match:
		frappe.throw(_("That code doesn't match the one on the student's phone."))
	now = now_datetime()
	for old in frappe.get_all(
		"Student Device",
		{"student": row.student, "status": ["in", ["Active", "Pending"]], "name": ["!=", match.name]},
		pluck="name",
	):
		frappe.db.set_value(
			"Student Device", old, {"status": "Revoked", "revoked_by": frappe.session.user, "revoked_at": now}
		)
	frappe.db.set_value(
		"Student Device",
		match.name,
		{"status": "Active", "approved_by": frappe.session.user, "approved_at": now},
	)
	return {"status": "Active"}


@frappe.whitelist(methods=["POST"])
def device_revoke(device: str) -> dict:
	"""Reject a pending phone, or revoke an approved one (lost, or not the student's)."""
	_device_for_instructor(device)
	frappe.db.set_value(
		"Student Device",
		device,
		{"status": "Revoked", "revoked_by": frappe.session.user, "revoked_at": now_datetime()},
	)
	return {"status": "Revoked"}


# --- student ---------------------------------------------------------------------


def _confirmation(row: frappe._dict, student: str) -> dict:
	at = frappe.db.get_value("Minute Paper Response", response_name(row.name, student), "submitted_at")
	if not at:
		at = frappe.db.get_value(
			"LMS Live Class Participant", {"live_class": row.name, "member": student}, "creation"
		)
	return {"marked": True, "live_class": row.name, "title": row.title, "date": row.date, "at": at}


def _present(live_class: str, student: str) -> bool:
	return bool(frappe.db.exists("LMS Live Class Participant", {"live_class": live_class, "member": student}))


def _unticked(live_class: str, student: str) -> bool:
	last = frappe.get_all(
		"Attendance Log",
		{"live_class": live_class, "student": student},
		pluck="action",
		order_by="creation desc",
		limit=1,
	)
	return bool(last) and last[0] == "Absent"


@allow_learners
@frappe.whitelist(methods=["POST"])
def attendance_my_open() -> list[dict]:
	"""The caller's classes whose attendance is open."""
	batches = frappe.get_all("LMS Batch Enrollment", {"member": frappe.session.user}, pluck="batch")
	rows = frappe.get_all(
		"LMS Live Class",
		{
			"batch_name": ["in", batches],
			"batch_name.frozen": 0,
			"conferencing_provider": "Offline",
			"class_status": "Attendance open",
		},
		list(ROW_FIELDS),
	)
	result = []
	for row in rows:
		finalise(row)
		if is_open(row):
			present = _present(row.name, frappe.session.user)
			result.append(
				{
					"live_class": row.name,
					"title": row.title,
					# Seconds, not a time: the phone's clock and time zone may differ.
					"closes_in": (get_datetime(row.attendance_closes_at) - now_datetime()).total_seconds(),
					"minute_paper": bool(row.minute_paper),
					"present": present,
					"confirmation": _confirmation(row, frappe.session.user) if present else None,
				}
			)
	return result


def _active_device(key_id: str) -> frappe._dict:
	device = frappe.db.get_value(
		"Student Device",
		{"key_id": key_id, "student": frappe.session.user},
		["name", "status", "key_id", "ecdsa_public_key", "mldsa_public_key"],
		as_dict=True,
	)
	if not device:
		if frappe.db.exists("Student Device", {"key_id": key_id}):
			frappe.throw(_("This phone is registered to another student."), frappe.PermissionError)
		frappe.throw(_("Register this phone first."))
	if device.status == "Pending":
		frappe.throw(
			_("This phone is waiting for your instructor's approval. Show them this code: {0}").format(
				approval_code(device.key_id)
			)
		)
	if device.status != "Active":
		frappe.throw(_("This phone is no longer registered. Register it again or use your approved phone."))
	return device


@allow_learners
@frappe.whitelist(methods=["POST"])
def paper_begin(code: str, key_id: str) -> dict:
	"""A scan: check the projected code and the phone, and hand out the nonce the paper is signed with."""
	student = frappe.session.user
	try:
		live_class, window, mac = (code or "").rsplit(".", 2)
		window = int(window)
	except ValueError:
		frappe.throw(_("That isn't an attendance code. Scan the code on the projector."))
	row = offline_class_row(live_class)
	_require_enrolled(row.batch_name)
	if _present(live_class, student):
		return _confirmation(row, student)
	if not is_open(row):
		frappe.throw(_("Attendance isn't open for this class."))
	now_window = int(now_datetime().timestamp()) // ROTATION
	secret = get_decrypted_password("LMS Live Class", live_class, "qr_secret")
	if window not in (now_window, now_window - 1) or not hmac.compare_digest(
		mac, _mac(secret, live_class, window)
	):
		frappe.throw(_("This code has expired. Scan the code on the projector again."))
	if _unticked(live_class, student):
		frappe.throw(_("Your instructor changed your attendance for this class. Talk to them."))
	_check_network()
	_active_device(key_id)
	nonce = secrets.token_urlsafe(24)
	frappe.cache.set_value(
		_redis_key("nonce", nonce),
		{
			"student": student,
			"live_class": live_class,
			"minute_paper": cint(row.minute_paper),
			"scanned_at": now_datetime(),
		},
		expires_in_sec=SUBMIT_SECONDS,
	)
	return {
		"nonce": nonce,
		"live_class": live_class,
		"title": row.title,
		"minute_paper": bool(row.minute_paper),
	}


def _check_fields(minute_paper: int, clearest: str, muddiest: str, feedback: str) -> None:
	if not minute_paper:
		if clearest or muddiest or feedback:
			frappe.throw(_("This class isn't asking for a minute paper."))
		return
	for text, label in (
		(clearest, _("The clearest point")),
		(muddiest, _("The muddiest point")),
		(feedback, _("Feedback")),
	):
		if len(text) > MAX_CHARS or len(text.split()) > MAX_WORDS:
			frappe.throw(
				_("{0} is longer than {1} words or {2} characters.").format(label, MAX_WORDS, MAX_CHARS)
			)
	if len(clearest.strip()) < MIN_CHARS or len(muddiest.strip()) < MIN_CHARS:
		frappe.throw(_("Write the clearest and the muddiest point."))


@allow_learners
@frappe.whitelist(methods=["POST"])
def paper_submit(
	message: str, key_id: str, ecdsa_signature: str, mldsa_signature: str, feedback: str | None = None
) -> dict:
	"""Mark the caller present with their signed paper. Sending the same one again is safe."""
	student = frappe.session.user
	feedback = (feedback or "").strip()
	device = _active_device(key_id)
	_verify(
		message,
		_b64d(device.ecdsa_public_key),
		_b64d(device.mldsa_public_key),
		ecdsa_signature,
		mldsa_signature,
	)
	_tag, live_class, signed_student, nonce, clearest, muddiest = _parse(message, PAPER_TAG, 6)
	if signed_student != student:
		frappe.throw(_("You can mark only your own attendance."), frappe.PermissionError)
	row = offline_class_row(live_class)
	if frappe.db.exists("Minute Paper Response", {"nonce": nonce, "student": student}):
		return _confirmation(row, student)  # a retry of a submission that went through
	pending = frappe.cache.get_value(_redis_key("nonce", nonce))
	if (
		not pending
		or pending["student"] != student
		or pending["live_class"] != live_class
		or (now_datetime() - pending["scanned_at"]).total_seconds() > SUBMIT_SECONDS
	):
		frappe.throw(_("More than 5 minutes have passed since the scan. Scan the code again."))
	_require_enrolled(row.batch_name)
	_check_network()
	_check_fields(pending["minute_paper"], clearest, muddiest, feedback)

	frappe.db.savepoint("minute_paper")
	try:
		# nosemgrep: lms-unjustified-ignore-permissions - the signed message, nonce and enrollment were checked above; the doctype grants System Manager only
		frappe.get_doc(
			{
				"doctype": "Minute Paper Response",
				"live_class": live_class,
				"student": student,
				"device": device.name,
				"nonce": nonce,
				"clearest": clearest,
				"muddiest": muddiest,
				"signed_message": message,
				"ecdsa_signature": ecdsa_signature,
				"mldsa_signature": mldsa_signature,
				"submitted_at": now_datetime(),
				**request_meta(),
			}
		).insert(ignore_permissions=True)
	except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
		frappe.db.rollback(save_point="minute_paper")
		frappe.local.message_log = []
		if frappe.db.exists("Minute Paper Response", response_name(live_class, student)):
			return _confirmation(row, student)  # already marked: show it again
		frappe.throw(_("This phone has already marked attendance in this class."))

	if not _present(live_class, student):
		add_participant(row, student)
	log_attendance(live_class, student, "QR")
	if feedback:
		_save_feedback(live_class, student, feedback)
	return _confirmation(row, student)


def _save_feedback(live_class: str, student: str, feedback: str) -> None:
	"""The paper's feedback, saved with the student's name, roll number and email. The
	report shows it without them (`report`)."""
	user = frappe.db.get_value("User", student, ["full_name", "roll_number", "email"], as_dict=True)
	# nosemgrep: lms-unjustified-ignore-permissions - saved with the student's own signed paper; the doctype grants System Manager only
	frappe.get_doc(
		{
			"doctype": "Minute Paper Feedback",
			"live_class": live_class,
			"student_name": user.full_name,
			"roll_number": user.roll_number,
			"email": user.email,
			"feedback": feedback,
		}
	).insert(ignore_permissions=True)
