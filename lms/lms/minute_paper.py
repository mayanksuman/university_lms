"""QR attendance for offline classes, with an optional one-minute paper
(spec-minute-paper-attendance.md). The instructor starts attendance; the dialog
projects a code that changes every 30 s; an enrolled student scans it in the
installed app with a registered phone and is marked present, through the same
LMS Live Class Participant rows hand ticks write (lms/lms/offline_class.py).

Students act only on themselves: no student endpoint takes a student argument.
Every submission and registration is a JSON array signed by the phone's two keys,
ECDSA P-256 (not extractable, so it can't leave the phone) and ML-DSA-65
(quantum-resistant); both must verify.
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

from lms.lms.doctype.minute_paper_response.minute_paper_response import response_name
from lms.lms.offline_class import (
	FINALISE_AFTER,
	_offline_class,
	_offline_class_to_change,
	add_participant,
	attendance_rows,
	log_attendance,
	offline_class_row,
	user_agent,
)
from lms.lms.permissions import can_instruct_batch

ROTATION = 30  # seconds a QR code window lasts
OPEN_MINUTES = 10  # attendance window
SUBMIT_SECONDS = 5 * 60  # from scan to submission
MIN_FEEDBACK = 5
MAX_WORDS, MAX_CHARS, MIN_CHARS = 128, 1500, 3
MAX_MESSAGE = 16 * 1024
REGISTER_TAG, PAPER_TAG = "lms-attendance/register/v1", "lms-attendance/paper/v1"


# --- shared checks -----------------------------------------------------------


def _enrolled(batch: str | None = None) -> bool:
	filters = {"member": frappe.session.user}
	if batch:
		filters["batch"] = batch
	return bool(frappe.db.exists("LMS Batch Enrollment", filters))


def _require_enrolled(batch: str | None = None):
	if frappe.session.user == "Guest" or not _enrolled(batch):
		frappe.throw(_("Only a batch's students can mark attendance."), frappe.PermissionError)


def _check_network():
	"""Institute ranges minus the VPN's (site_config). With no minute_paper_ip_ranges
	set, every address is inside; the excluded ranges still apply."""
	ip = ipaddress.ip_address(frappe.local.request_ip or "0.0.0.0")
	allowed = frappe.conf.get("minute_paper_ip_ranges") or []
	excluded = frappe.conf.get("minute_paper_excluded_ranges") or []
	inside = not allowed or any(ip in ipaddress.ip_network(r, strict=False) for r in allowed)
	if not inside or any(ip in ipaddress.ip_network(r, strict=False) for r in excluded):
		frappe.throw(_("Connect to the institute Wi-Fi, without VPN, to mark attendance."))


def is_open(row) -> bool:
	return row.class_status == "Attendance open" and now_datetime() < get_datetime(row.attendance_closes_at)


def _request_meta() -> dict:
	return {
		"ip_address": frappe.local.request_ip,
		"user_agent": user_agent(),
	}


def _b64d(value: str) -> bytes:
	return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _redis_key(kind: str, value: str) -> str:
	return f"{frappe.local.site}:minute_paper:{kind}:{value}"


# --- states and finalise -----------------------------------------------------


def finalise(row):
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
def attendance_start(live_class: str, minute_paper: int | str = 1) -> dict:
	row = _offline_class_to_change(live_class)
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
	row = _offline_class_to_change(live_class)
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

	row = _offline_class(live_class)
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
		"enrolled": frappe.db.count("LMS Batch Enrollment", {"batch": row.batch_name}),
	}


@frappe.whitelist(methods=["POST"])
def attendance_spot_check(live_class: str, n: int | str = 5) -> list:
	"""N random present students, to call out; the missing ones are unticked by hand."""
	_offline_class(live_class)
	present = frappe.get_all(
		"LMS Live Class Participant", {"live_class": live_class}, ["member", "member_name"]
	)
	return random.SystemRandom().sample(present, min(cint(n), len(present)))


@frappe.whitelist(methods=["POST"])
def report(live_class: str) -> dict:
	"""Attendance by roll number with the named papers, and the feedback without names,
	once at least MIN_FEEDBACK students gave it, sorted by its text so its order can't be
	matched to the papers' submission times. (It is saved with names: `_save_feedback`.)"""
	row = _offline_class(live_class)
	papers = {
		p.student: p
		for p in frappe.get_all(
			"Minute Paper Response", {"live_class": live_class}, ["student", "clearest", "muddiest"]
		)
	}
	students = attendance_rows(row)
	for s in students:
		paper = papers.get(s["member"])
		s["clearest"] = paper.clearest if paper else None
		s["muddiest"] = paper.muddiest if paper else None
	feedback = frappe.get_all(
		"Minute Paper Feedback", {"live_class": live_class}, pluck="feedback", order_by="feedback asc"
	)
	return {
		"title": frappe.db.get_value("LMS Live Class", live_class, "title"),
		"date": row.date,
		"students": students,
		"feedback": feedback if len(feedback) >= MIN_FEEDBACK else [],
	}


# --- devices -------------------------------------------------------------------


def _key_id(ecdsa_spki: bytes, mldsa_public: bytes) -> str:
	return hashlib.sha256(ecdsa_spki + mldsa_public).digest()[:8].hex()


def approval_code(key_id: str) -> str:
	code = base64.b32encode(bytes.fromhex(key_id)[:5]).decode()
	return f"{code[:4]}-{code[4:]}"


def _verify(message: str, ecdsa_spki: bytes, mldsa_public: bytes, ecdsa_sig: str, mldsa_sig: str):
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


def _parse(message: str, tag: str, length: int) -> list:
	if not isinstance(message, str) or len(message) > MAX_MESSAGE:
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


def _device_state(device) -> dict:
	if not device:
		return {"status": None}
	return {
		"status": device.status,
		"code": approval_code(device.key_id) if device.status == "Pending" else None,
	}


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


@frappe.whitelist(methods=["POST"])
def device_challenge() -> str:
	_require_enrolled()
	_check_network()
	challenge = secrets.token_urlsafe(24)
	frappe.cache.set_value(
		_redis_key("challenge", frappe.session.user), challenge, expires_in_sec=SUBMIT_SECONDS
	)
	return challenge


@frappe.whitelist(methods=["POST"])
def device_register(message: str, ecdsa_signature: str, mldsa_signature: str) -> dict:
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
			**_request_meta(),
		}
	).insert(ignore_permissions=True)
	return {
		"key_id": key_id,
		"status": status,
		"code": approval_code(key_id) if status == "Pending" else None,
	}


def _device_for_instructor(device: str):
	row = frappe.db.get_value("Student Device", device, ["name", "student", "status", "key_id"], as_dict=True)
	batches = frappe.get_all("LMS Batch Enrollment", {"member": row.student}, pluck="batch") if row else []
	if not row or not any(can_instruct_batch(b) for b in batches):
		frappe.throw(
			_("Only an instructor of this student's batch can change their phones."), frappe.PermissionError
		)
	return row


def phone_counts(batch: str) -> dict:
	"""How many of the batch's students have an approved phone, and how many wait for one."""
	members = frappe.get_all("LMS Batch Enrollment", {"batch": batch}, pluck="member")
	rows = frappe.get_all(
		"Student Device",
		{"student": ["in", members or [""]], "status": ["in", ["Active", "Pending"]]},
		["status", "student"],
		distinct=True,
	)
	return {
		"approved": sum(r.status == "Active" for r in rows),
		"pending": sum(r.status == "Pending" for r in rows),
	}


def phone_filter(batch: str, phone: str, member):
	"""The batch dashboard's "Phones waiting" filter: the condition on `member` (a query
	column) for students with a phone waiting for approval. The batch's instructors only."""
	if phone != "waiting":
		frappe.throw(_("Unknown phone filter."))
	if not can_instruct_batch(batch):
		frappe.throw(_("Only this batch's instructors can see students' phones."), frappe.PermissionError)
	Device = frappe.qb.DocType("Student Device")
	return member.isin(frappe.qb.from_(Device).select(Device.student).where(Device.status == "Pending"))


def add_phone_status(batch: str, rows: list) -> list:
	"""The batch dashboard's student rows, each with its student's phone, for the batch's
	instructors (who approve and revoke phones there): the phone waiting for approval and
	the approved one. A phone is the account's, so this holds in all their batches."""
	if not can_instruct_batch(batch):
		return rows
	devices = frappe.get_all(
		"Student Device",
		{"student": ["in", [row["member"] for row in rows] or [""]]},
		["name", "student", "status", "creation"],
		order_by="creation desc",
	)
	for row in rows:
		mine = [d for d in devices if d.student == row["member"]]
		pending = next((d for d in mine if d.status == "Pending"), None)
		active = next((d for d in mine if d.status == "Active"), None)
		row["phone"] = {
			"status": "Pending" if pending else "Active" if active else "Revoked" if mine else None,
			"pending": pending.name if pending else None,
			"pending_since": pending.creation if pending else None,
			"active": active.name if active else None,
		}
	return rows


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


def _confirmation(row, student: str) -> dict:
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


@frappe.whitelist(methods=["POST"])
def attendance_my_open() -> list:
	"""Offline classes whose attendance is open in the student's batches. Staff who
	aren't enrolled get none."""
	if frappe.session.user == "Guest":
		return []
	batches = frappe.get_all("LMS Batch Enrollment", {"member": frappe.session.user}, pluck="batch")
	rows = frappe.get_all(
		"LMS Live Class",
		{
			"batch_name": ["in", batches or [""]],
			"conferencing_provider": "Offline",
			"class_status": "Attendance open",
		},
		["name", "title", "date", "batch_name", "class_status", "attendance_closes_at", "minute_paper"],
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


def _active_device(key_id: str):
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


@frappe.whitelist(methods=["POST"])
def paper_begin(code: str, key_id: str) -> dict:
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


def _check_fields(minute_paper: int, clearest: str, muddiest: str, feedback: str):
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


@frappe.whitelist(methods=["POST"])
def paper_submit(
	message: str, key_id: str, ecdsa_signature: str, mldsa_signature: str, feedback: str | None = None
) -> dict:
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
				**_request_meta(),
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


def _save_feedback(live_class: str, student: str, feedback: str):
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


def lock_attended_class(doc):
	"""LMSLiveClass.validate: once a class has attendance, its time and place in the
	batch are fixed, so the dashboard's and the report's count can't drift (MP-14)."""
	if doc.is_new() or not frappe.db.exists("LMS Live Class Participant", {"live_class": doc.name}):
		return
	for field in ("date", "time", "duration", "timezone", "batch_name", "conferencing_provider"):
		if doc.has_value_changed(field):
			frappe.throw(_("This class has attendance, so its date, time and duration can't be changed."))
