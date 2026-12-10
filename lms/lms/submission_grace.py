"""A 30-minute grace for an Assignment Kit submission sent by assignment_kit/submit.py.

A slow line shouldn't make work late that was finished in time. So submit.py
first commits the archive's SHA-256 (`commit_archive`), which the server takes
only while the learner's window is open. It answers with a ticket: the learner,
the assignment, the SHA-256 and the server's time, signed with the site's key.
Up to GRACE after that time, an upload and an attach of the very same archive
(`upload_compressed_file`, `attach_archive`) are judged as if made when the
ticket was issued. A changed archive has another SHA-256, so the ticket can't
carry work done after the close. No ticket, or a stale one: judged now, as ever.

Grading of an Assignment Kit opens GRACE after the close (grading_lock.py),
so no grade lands before a late delivery.
"""

import base64
import hashlib
import hmac
import json
import re
from contextlib import contextmanager
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime
from frappe.utils.password import get_encryption_key

from lms.lms.batch_assessment import window_for
from lms.lms.permissions import can_access_assessment
from lms.lms.schedule_utils import assert_within_schedule
from lms.lms.utils import PRIVILEGED_ROLES

GRACE = timedelta(minutes=30)
ASSIGNMENT = "LMS Assignment"
SUBMISSION = "LMS Assignment Submission"


def check_archive_assignment(assignment: str) -> None:
	"""An Assignment Kit the session user may open: its authors, its course's and
	batches' staff, its learners. A site role alone reaches none."""
	if frappe.db.get_value(ASSIGNMENT, assignment, "type") != "Assignment Kit":
		frappe.throw(_("This assignment does not take a compressed file."))
	if not can_access_assessment(ASSIGNMENT, assignment):
		frappe.throw(_("You do not have access to this assignment."), frappe.PermissionError)


@contextmanager
def judged_at(when):
	"""Schedule checks inside judge `when` (a ticket's time), not now; None: now."""
	previous = frappe.flags.schedule_now
	frappe.flags.schedule_now = when or previous
	try:
		yield
	finally:
		frappe.flags.schedule_now = previous


def assert_open(assignment: str, at=None) -> None:
	"""Throw unless the session user's window for `assignment` is open, at `at` or now."""
	if PRIVILEGED_ROLES & set(frappe.get_roles()):
		return
	with judged_at(at):
		window = window_for(ASSIGNMENT, assignment, frappe.session.user)
		if window:
			title = frappe.db.get_value(ASSIGNMENT, assignment, "title")
			assert_within_schedule(1, window.schedule_start, window.schedule_end, label=title or assignment)


def sha256(content: bytes) -> str:
	return hashlib.sha256(content).hexdigest()


def stored_sha256(file_name: str) -> str:
	"""The SHA-256 of a stored File's bytes, read piece by piece, never whole."""
	digest = hashlib.sha256()
	with open(frappe.get_doc("File", file_name).get_full_path(), "rb") as stream:
		while chunk := stream.read(1024 * 1024):
			digest.update(chunk)
	return digest.hexdigest()


def _attached_sha256(assignment: str) -> str | None:
	"""The SHA-256 of the session user's current submission's archive, if any."""
	url = frappe.db.get_value(
		SUBMISSION, {"assignment": assignment, "member": frappe.session.user}, "assignment_attachment"
	)
	name = url and frappe.db.get_value("File", {"file_url": url, "owner": frappe.session.user})
	return stored_sha256(name) if name else None


def _sign(payload: bytes) -> str:
	return hmac.new(get_encryption_key().encode(), payload, hashlib.sha256).hexdigest()


@frappe.whitelist(methods=["POST"])
def commit_archive(assignment: str, digest: str) -> dict:
	"""Commit, while the assignment is open, to the archive (its SHA-256) about to
	be sent: {ticket, unchanged}. The ticket lets that archive arrive up to GRACE
	later; `unchanged` says it is already the submission, so nothing need be sent."""
	if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
		frappe.throw(_("Invalid checksum."))
	check_archive_assignment(assignment)
	if _attached_sha256(assignment) == digest:  # nothing to send, so no window to check
		return {"ticket": None, "unchanged": True}
	assert_open(assignment)
	payload = json.dumps(
		{"user": frappe.session.user, "assignment": assignment, "sha256": digest, "at": str(now_datetime())},
		separators=(",", ":"),
	).encode()
	return {"ticket": f"{base64.urlsafe_b64encode(payload).decode()}.{_sign(payload)}", "unchanged": False}


def ticket_time(ticket: str | None, assignment: str, digest: str | None):
	"""When a valid ticket for this user, assignment and archive (its SHA-256) was
	issued, if that is at most GRACE ago; else None."""
	if not isinstance(ticket, str) or not digest:
		return None
	try:
		body, signature = ticket.rsplit(".", 1)
		payload = base64.urlsafe_b64decode(body.encode())
		data = json.loads(payload)
		at = get_datetime(data["at"])
	except (ValueError, KeyError, TypeError):
		return None
	if not hmac.compare_digest(signature, _sign(payload)):
		return None
	if (data.get("user"), data.get("assignment"), data.get("sha256")) != (
		frappe.session.user,
		assignment,
		digest,
	):
		return None
	return at if now_datetime() - at <= GRACE else None


@frappe.whitelist(methods=["POST"])
def attach_archive(assignment: str, file_url: str, ticket: str | None = None) -> str:
	"""Make the session user's uploaded archive their submission (creating it if
	need be), judged at the ticket's time when it is valid for this archive."""
	check_archive_assignment(assignment)
	user = frappe.session.user
	file = frappe.db.get_value("File", {"file_url": file_url, "owner": user})
	if not file:
		frappe.throw(_("Upload the archive first."), frappe.PermissionError)
	digest = stored_sha256(file) if ticket else None
	from lms.lms.group_work import attach_group_archive

	group_work = attach_group_archive(assignment, file_url, ticket_time(ticket, assignment, digest))
	if group_work:
		return group_work
	name = frappe.db.get_value(SUBMISSION, {"assignment": assignment, "member": user})
	doc = frappe.get_doc(SUBMISSION, name) if name else frappe.new_doc(SUBMISSION)
	doc.update({"assignment": assignment, "member": user, "assignment_attachment": file_url})
	# The only way a learner sets a kit's file (assignment_attachment.py).
	doc.flags.attached_by_submit_py = True
	with judged_at(ticket_time(ticket, assignment, digest)):
		doc.save()
	return doc.name
