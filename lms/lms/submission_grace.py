"""A 30-minute grace for an Assignment Kit submission sent by assignment_kit/submit.py.

A slow line shouldn't make work late that was finished in time. So submit.py
first commits the archive's SHA-256 (`commit_archive`), which the server takes
only while the learner's window is open. It answers with a ticket: the learner,
the assignment, the batch, the SHA-256 and the server's time, signed with the site's key.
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
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime
from frappe.utils.password import get_encryption_key

from lms.lms.access.assessment import can_access_assessment, can_read_as_staff
from lms.lms.assignment_kit import GRACE
from lms.lms.batch_assessment import apply_batch_window, own_window
from lms.lms.group_work import is_group_work
from lms.lms.group_work.contributions import hand_in_archive
from lms.lms.learner_methods import allow_learners
from lms.lms.schedule_utils import assert_within_schedule
from lms.lms.submission_batch import current_batch, mine

# How long a run stays the run of record with no newer one; any run ends well before.
RUN_EXPIRY = 24 * 60 * 60
ASSIGNMENT = "LMS Assignment"
SUBMISSION = "LMS Assignment Submission"


class ReplacedRunError(frappe.ValidationError):
	"""A step of a submit.py run that a newer run of the learner's has replaced."""


def check_archive_assignment(assignment: str, batch: str | None) -> None:
	"""An Assignment Kit the session user may open (its authors, its course's and batches'
	staff, its learners), sent for the `batch` they take it in. submit.py reports the batch
	its kit was downloaded for, so work is never filed in another one."""
	if frappe.db.get_value(ASSIGNMENT, assignment, "type") != "Assignment Kit":
		frappe.throw(_("This assignment does not take a compressed file."))
	if not can_access_assessment(ASSIGNMENT, assignment):
		frappe.throw(_("You do not have access to this assignment."), frappe.PermissionError)
	if (batch or None) != current_batch(ASSIGNMENT, assignment, frappe.session.user):
		frappe.throw(
			_("This kit was not downloaded for your batch. Download the kit again from your batch."),
			frappe.PermissionError,
		)


@contextmanager
def judged_at(when: datetime | None) -> Iterator[None]:
	"""Schedule checks inside judge `when` (a ticket's time), not now; None: now."""
	previous = frappe.flags.schedule_now
	frappe.flags.schedule_now = when or previous
	try:
		yield
	finally:
		frappe.flags.schedule_now = previous


def assert_open(assignment: str, at: datetime | None = None) -> None:
	"""Throw unless the session user's window for `assignment` is open, at `at` or now."""
	if can_read_as_staff(ASSIGNMENT, assignment):
		return
	window = apply_batch_window(own_window(ASSIGNMENT, assignment), ASSIGNMENT, assignment)
	with judged_at(at):
		assert_within_schedule(
			window.get("enable_scheduling", 0),
			window.get("schedule_start"),
			window.get("schedule_end"),
			label=frappe.db.get_value(ASSIGNMENT, assignment, "title") or assignment,
		)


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
	"""The SHA-256 of the session user's submitted archive, if any."""
	user = frappe.session.user
	url = frappe.db.get_value(SUBMISSION, mine(ASSIGNMENT, "assignment", assignment), "assignment_attachment")
	name = url and frappe.db.get_value("File", {"file_url": url, "owner": user})
	return stored_sha256(name) if name else None


def _sign(payload: bytes) -> str:
	return hmac.new(get_encryption_key().encode(), payload, hashlib.sha256).hexdigest()


@allow_learners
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


def ticket_time(ticket: str | None, assignment: str, digest: str | None) -> datetime | None:
	"""When a valid ticket for this user, assignment and archive (its SHA-256) was
	issued, if that is at most GRACE ago; else None."""
	data = _ticket(ticket, assignment) if digest else None
	if not data or data.get("sha256") != digest:
		return None
	return data["at"] if now_datetime() - data["at"] <= GRACE else None


def _run_key(assignment: str) -> str:
	user = frappe.session.user
	return f"lms:submit_py_run:{assignment}:{current_batch(ASSIGNMENT, assignment, user)}:{user}"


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


@allow_learners
@frappe.whitelist(methods=["POST"])
def attach_archive(
	assignment: str, file_url: str, ticket: str | None = None, batch: str | None = None
) -> str:
	"""Make the session user's uploaded archive their submission (creating it if
	need be), judged at the ticket's time when it is valid for this archive."""
	try:
		return _attach_archive(assignment, file_url, ticket, batch)
	except ReplacedRunError:
		# The request's rollback would keep the archive: drop it for good, then refuse.
		frappe.db.rollback()
		_drop_unattached(file_url)
		frappe.db.commit()  # nosemgrep: the refusal below rolls the request back
		raise


def _attach_archive(assignment: str, file_url: str, ticket: str | None, batch: str | None) -> str:
	check_archive_assignment(assignment, batch)
	user = frappe.session.user
	# Runs at once queue here, so the later one finds the submission the earlier one made.
	frappe.db.get_value("User", user, "name", for_update=True)
	stop_if_replaced(ticket, assignment)
	file = frappe.db.get_value("File", {"file_url": file_url, "owner": user})
	if not file:
		frappe.throw(_("Upload the archive first."), frappe.PermissionError)
	digest = stored_sha256(file) if ticket else None
	save = hand_in_archive if is_group_work(assignment) else _save_archive
	with judged_at(ticket_time(ticket, assignment, digest)):
		name = save(assignment, file_url)
	stop_if_replaced(ticket, assignment)  # again before the commit: a run may have started meanwhile
	return name


def _save_archive(assignment: str, file_url: str) -> str:
	user = frappe.session.user
	name = frappe.db.get_value(SUBMISSION, mine(ASSIGNMENT, "assignment", assignment), for_update=True)
	doc = frappe.get_doc(SUBMISSION, name) if name else frappe.new_doc(SUBMISSION)
	doc.update({"assignment": assignment, "member": user, "assignment_attachment": file_url})
	# The only way to set a kit's file (assignment_attachment.py).
	doc.flags.attached_by_submit_py = True
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own submission; validate checks it
	doc.save(ignore_permissions=True)
	return doc.name
