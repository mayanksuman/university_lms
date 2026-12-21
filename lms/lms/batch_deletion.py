"""What goes when a batch, a class or a submission is deleted.

The fork's own records point at batches, classes and submissions with Link fields
(FORK_GUIDELINES.md), which would block deleting what they name; so they go first,
from the deleted record's on_trash.

Deleting a batch takes its settings, gradebook (with the frozen batch's archive),
closing notices and external marks. Deleting a frozen batch takes everything that
belongs to it: its learners' submissions and their files, groups, reopened windows,
classes and their attendance, as well as its enrollments, feedback and discussion,
which LMSBatch.on_trash removes for any batch. A running batch with learners' work
can't be deleted: freeze it first. Certificates and course enrollments outlive it,
unlinked (LMSBatch._unlink_learner_records).

Reaches here through LMSBatch.on_trash (first line, before it deletes the classes)
and the "*" on_trash doc_event.
"""

import os

import frappe

from lms.lms.submission_batch import GRADING, SUBMISSIONS, is_frozen

ASSESSMENT_SETTING = "LMS Batch Assessment Setting"
GROUP = "LMS Assignment Group"
EXEMPTION = "LMS Deadline Exemption"
LIVE_CLASS = "LMS Live Class"
HELD = "LMS Held Notification"
# A class's attendance as the fork keeps it, by its class.
CLASS_RECORDS = ("Attendance Log", "Minute Paper Response", "Minute Paper Feedback")


def _drop(doctype: str, filters: dict) -> None:
	"""Delete the rows with their child rows and attached files, past every check: the
	delete of what they belong to was authorised."""
	for name in frappe.get_all(doctype, filters, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - goes with the batch whose delete was authorised
		frappe.delete_doc(doctype, name, ignore_permissions=True, force=True, delete_permanently=True)


def frozen_delete(batch: str, user: str, roles: list) -> bool:
	"""Who deletes a frozen batch: its instructors, Moderators and admins (lms_batch.has_permission;
	a Moderator and Administrator are let through before it asks). Instructors hold the
	delete right on LMS Batch for this alone: a running batch stays upstream's."""
	from lms.lms.permissions import _is_unrestricted, can_instruct_batch

	return _is_unrestricted(user) or can_instruct_batch(batch, user=user)


def on_batch_trash(batch: str) -> None:
	"""LMSBatch.on_trash, first: the fork's rows for the batch, and for a frozen batch
	everything of it."""
	frappe.flags.deleting_batch = batch  # frozen_view.guard lets these deletes through
	if is_frozen(batch):
		classes = frappe.get_all(LIVE_CLASS, {"batch_name": batch}, pluck="name")
		frappe.db.delete("LMS Live Class Participant", {"live_class": ["in", classes or [""]]})
		_drop(GROUP, {"batch": batch})
		for doctype in SUBMISSIONS:
			_drop(doctype, {"batch": batch})
		_drop(EXEMPTION, {"batch": batch})
	_drop(ASSESSMENT_SETTING, {"batch": batch})
	_drop("LMS External Assessment", {"batch": batch})
	_drop("LMS Closing Notice", {"batch": batch})
	archive = frappe.db.get_value(GRADING, {"batch": batch}, "archive")
	if archive:
		from lms.lms.gradebook import archive_path

		path = archive_path(archive)
		# Like a File's: gone from disk once the delete is committed, kept if it rolls back.
		frappe.db.after_commit.add(lambda: os.path.exists(path) and os.remove(path))
	_drop(GRADING, {"batch": batch})


def on_trash(doc, method: str | None = None) -> None:
	"""doc_events "*" on_trash: a class's attendance records, and a submission's queued
	notice, go with it."""
	if doc.doctype == LIVE_CLASS:
		for doctype in CLASS_RECORDS:
			frappe.db.delete(doctype, {"live_class": doc.name})
	elif doc.doctype in SUBMISSIONS:
		_drop(HELD, {"reference_doctype": doc.doctype, "reference_name": doc.name})
