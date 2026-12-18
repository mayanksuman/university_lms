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

The newest submit.py run wins. Each commit starts a run (its id is in the ticket) and
becomes the run of record for (assignment, batch, learner). A run stopped or cut off
can leave requests still working on the server; a newer run makes their remaining
steps stop: its upload is not stored, its attach is refused, and an archive it
uploaded but never attached is deleted. The older run's submit.py, if still alive,
says so and exits.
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
# How long a run stays the run of record with no newer one; any run ends well before.
RUN_EXPIRY = 24 * 60 * 60
ASSIGNMENT = "LMS Assignment"
SUBMISSION = "LMS Assignment Submission"


class ReplacedRunError(frappe.ValidationError):
	"""A step of a submit.py run that a newer run of the learner's has replaced."""


def check_archive_assignment(assignment: str, batch: str | None) -> None:
	"""An Assignment Kit the session user may open: its authors, its course's and
	batches' staff, its learners. A site role alone reaches none. Sent for the `batch`
	they take it in, which submit.py reads from its kit: work is never filed in another."""
	from lms.lms.submission_batch import current_batch

	if frappe.db.get_value(ASSIGNMENT, assignment, "type") != "Assignment Kit":
		frappe.throw(_("This assignment does not take a compressed file."))
	if not can_access_assessment(ASSIGNMENT, assignment):
		frappe.throw(_("You do not have access to this assignment."), frappe.PermissionError)
	if (batch or None) != current_batch(ASSIGNMENT, assignment, frappe.session.user, hint=batch):
		frappe.throw(
			_("This kit was not downloaded for your batch. Download the kit again from your batch."),
			frappe.PermissionError,
		)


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
	"""The SHA-256 of the session user's current submission's archive, if any: their
	current batch's, never an earlier batch's (submission_batch.py)."""
	from lms.lms.submission_batch import mine

	url = frappe.db.get_value(
		SUBMISSION, mine("LMS Assignment", assignment, frappe.session.user), "assignment_attachment"
	)
	name = url and frappe.db.get_value("File", {"file_url": url, "owner": frappe.session.user})
	return stored_sha256(name) if name else None


def _sign(payload: bytes) -> str:
	return hmac.new(get_encryption_key().encode(), payload, hashlib.sha256).hexdigest()


@frappe.whitelist(methods=["POST"])
def commit_archive(assignment: str, digest: str, batch: str | None = None) -> dict:
	"""Commit, while the assignment is open, to the archive (its SHA-256) about to
	be sent: {ticket, unchanged}. The ticket lets that archive arrive up to GRACE
	later; `unchanged` says it is already the submission, so nothing need be sent."""
	if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
		frappe.throw(_("Invalid checksum."))
	check_archive_assignment(assignment, batch)
	if _attached_sha256(assignment) == digest:  # nothing to send, so no window to check
		_start_run(assignment)  # still the newest run: an older one must not replace this archive
		return {"ticket": None, "unchanged": True}
	# Refused after the close starts no run: a rerun then sends the archive committed
	# before it with its saved ticket, which must stay the run of record.
	assert_open(assignment)
	payload = json.dumps(
		{
			"user": frappe.session.user,
			"assignment": assignment,
			"batch": batch or None,
			"sha256": digest,
			"at": str(now_datetime()),
			"run": _start_run(assignment),
		},
		separators=(",", ":"),
	).encode()
	return {"ticket": f"{base64.urlsafe_b64encode(payload).decode()}.{_sign(payload)}", "unchanged": False}


def _ticket(ticket: str | None, assignment: str) -> dict | None:
	"""A ticket's contents, if it is genuine and the session user's for `assignment` in this batch."""
	from lms.lms.submission_batch import current_batch

	if not isinstance(ticket, str):
		return None
	try:
		body, signature = ticket.rsplit(".", 1)
		payload = base64.urlsafe_b64decode(body.encode())
		data = json.loads(payload)
		data["at"] = get_datetime(data["at"])
	except (ValueError, KeyError, TypeError):
		return None
	if not hmac.compare_digest(signature, _sign(payload)):
		return None
	user = frappe.session.user
	batch = current_batch(ASSIGNMENT, assignment, user)
	if (data.get("user"), data.get("assignment"), data.get("batch")) != (user, assignment, batch):
		return None
	return data


def ticket_time(ticket: str | None, assignment: str, digest: str | None):
	"""When a valid ticket for this user, assignment and archive (its SHA-256) was
	issued, if that is at most GRACE ago; else None."""
	data = _ticket(ticket, assignment) if digest else None
	if not data or data.get("sha256") != digest:
		return None
	return data["at"] if now_datetime() - data["at"] <= GRACE else None


def _run_key(assignment: str) -> str:
	from lms.lms.submission_batch import resolve

	user = frappe.session.user
	batch = resolve(ASSIGNMENT, assignment, user) or ""
	return f"lms:submit_py_run:{assignment}:{batch}:{user}"


def _start_run(assignment: str) -> str:
	"""A new submit.py run, now the run of record: its id."""
	run = frappe.generate_hash(length=16)
	frappe.cache.set_value(_run_key(assignment), run, expires_in_sec=RUN_EXPIRY)
	return run


def stop_if_replaced(ticket: str | None, assignment: str) -> None:
	"""Throw ReplacedRunError when `ticket`'s run is not the session user's run of
	record for `assignment`. No ticket, or none on record: carry on."""
	run = (_ticket(ticket, assignment) or {}).get("run")
	# Read from Redis itself: a newer run may have started while this request ran.
	current = frappe.cache.get_value(_run_key(assignment), use_local_cache=False)
	if run and current and current != run:
		frappe.throw(
			_(
				"A newer run of submit.py for this assignment has started, so this run stopped; "
				"the newer run's archive is the one that counts."
			),
			ReplacedRunError,
		)


def _drop_unattached(file_url: str) -> None:
	"""Delete the session user's archive at `file_url` unless some submission uses it."""
	name = frappe.db.get_value("File", {"file_url": file_url, "owner": frappe.session.user})
	if name and not frappe.db.exists(SUBMISSION, {"assignment_attachment": file_url}):
		# nosemgrep: lms-unjustified-ignore-permissions - the learner's own private upload, which no submission uses
		frappe.delete_doc("File", name, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def attach_archive(
	assignment: str, file_url: str, ticket: str | None = None, batch: str | None = None
) -> str:
	"""Make the session user's uploaded archive their submission (creating it if
	need be), judged at the ticket's time when it is valid for this archive."""
	check_archive_assignment(assignment, batch)
	try:
		return _attach_newest(assignment, file_url, ticket)
	except ReplacedRunError:
		# The request's rollback would keep the archive: drop it for good, then refuse.
		frappe.db.rollback()
		_drop_unattached(file_url)
		frappe.db.commit()  # nosemgrep: the refusal below rolls the request back
		raise


def _attach_newest(assignment: str, file_url: str, ticket: str | None) -> str:
	from lms.lms.submission_batch import DuplicateSubmissionError

	# fork: two runs at once (one stopped or cut off while the server finished it, then
	# run again) can both find no submission and both create one. The later save is
	# refused as a duplicate; run again it updates the earlier's submission, unless that
	# now holds an archive this user uploaded after this one: the newest upload stays.
	try:
		return _attach_archive(assignment, file_url, ticket)
	except DuplicateSubmissionError:
		frappe.db.rollback()
		return _holding_newer_upload(assignment, file_url) or _attach_archive(assignment, file_url, ticket)


def _holding_newer_upload(assignment: str, file_url: str) -> str | None:
	"""The submission to `assignment` holding an archive the session user uploaded after
	`file_url`, if any."""
	user = frappe.session.user
	uploaded = frappe.db.get_value("File", {"file_url": file_url, "owner": user}, "creation")
	later = frappe.get_all("File", {"owner": user, "creation": [">", uploaded]}, pluck="file_url")
	if not (uploaded and later):
		return None
	return frappe.db.get_value(SUBMISSION, {"assignment": assignment, "assignment_attachment": ["in", later]})


def _attach_archive(assignment: str, file_url: str, ticket: str | None) -> str:
	stop_if_replaced(ticket, assignment)
	user = frappe.session.user
	file = frappe.db.get_value("File", {"file_url": file_url, "owner": user})
	if not file:
		frappe.throw(_("Upload the archive first."), frappe.PermissionError)
	digest = stored_sha256(file) if ticket else None
	from lms.lms.group_work import attach_group_archive

	group_work = attach_group_archive(assignment, file_url, ticket_time(ticket, assignment, digest))
	if group_work:
		stop_if_replaced(ticket, assignment)  # before the commit, as below
		return group_work
	from lms.lms.submission_batch import mine

	# fork: the submission of the learner's current batch (submission_batch.py)
	name = frappe.db.get_value(SUBMISSION, mine("LMS Assignment", assignment, user))
	doc = frappe.get_doc(SUBMISSION, name) if name else frappe.new_doc(SUBMISSION)
	doc.update({"assignment": assignment, "member": user, "assignment_attachment": file_url})
	# The only way a learner sets a kit's file (assignment_attachment.py).
	doc.flags.attached_by_submit_py = True
	with judged_at(ticket_time(ticket, assignment, digest)):
		doc.save()
	stop_if_replaced(ticket, assignment)  # again before the commit: a run may have started meanwhile
	return doc.name
