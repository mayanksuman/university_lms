"""A learner's access to the files they submitted for an assignment.

While the batch they take the assignment in is running, a learner opens and
downloads their submitted file (an Assignment Kit's files only through the review,
lms/lms/archive_review.py). Once every such batch has ended, the file is closed
to them, whatever its type: no view, no download. Outside a batch there is no end
date. Staff are never limited here.

Frappe lets a File's owner download it before any has_permission hook runs, so the
rule sits in File.is_downloadable (hooks.py override_doctype_class), which every
route serving a private file asks: /private/files, download_file, blob URLs.
"""

import frappe
from frappe.core.doctype.file.file import File
from frappe.utils import getdate

from lms.lms.batch_assessment import batches_using
from lms.lms.utils import PRIVILEGED_ROLES

SUBMISSION = "LMS Assignment Submission"


def is_learner_view(doc, user: str | None = None) -> bool:
	"""The learner reading their own submission, or their group's work (group_work.py),
	rather than staff reviewing it."""
	from lms.lms.group_work import is_group_mate

	user = user or frappe.session.user
	return (doc.member == user or is_group_mate(doc, user)) and not PRIVILEGED_ROLES & set(
		frappe.get_roles(user)
	)


def learner_files_open(doc) -> bool:
	"""Whether any batch the learner takes this assignment in is still running."""
	batches = batches_using("LMS Assignment", doc.assignment, doc.member)
	if not batches:
		return True
	ends = frappe.get_all("LMS Batch", filters={"name": ["in", batches]}, pluck="end_date")
	return any(not end or getdate(end) >= getdate() for end in ends)


def files_closed_to(doc, user: str | None = None) -> bool:
	return is_learner_view(doc, user) and not learner_files_open(doc)


def file_permission(file, user: str) -> bool:
	"""File permission hook: a submission's file is closed to its learner once their
	batch has ended, and to everyone but the batch's instructors once the batch the
	work was made in is frozen (frozen_view.py). Every other File: no opinion (True).

	Judged by the file's address, not by the File record asked about: Frappe serves a
	private file when any record with its address lets the user download it, and
	identical uploads share one address. A learner's unattached record of the same
	bytes (an upload refused or abandoned earlier, then sent again) would otherwise keep
	a closed submission's file open to them. Open when any submission using the
	address is still open to the user."""
	from lms.lms.frozen_view import hides

	attached = file.attached_to_doctype == SUBMISSION and file.attached_to_name
	if not file.file_url or not (attached or not file.attached_to_doctype):
		return True  # attached to something else: not a submission's file
	docs = [
		doc
		for doc in frappe.get_all(
			SUBMISSION,
			filters={"assignment_attachment": file.file_url},
			fields=["name", "assignment", "member", "batch", "assignment_attachment", "assignment_group"],
		)
		if doc.assignment_attachment == file.file_url  # the collation ignores case
	]
	if not docs:
		return True
	return any(not hides(doc.batch, user) and not files_closed_to(doc, user) for doc in docs)


def is_test_kit(file, user: str) -> bool:
	"""An assignment's test kit, which only staff may download (ASSIGNMENT_KIT_SPEC.md §4)."""
	return not PRIVILEGED_ROLES & set(frappe.get_roles(user)) and bool(
		file.file_url and frappe.db.exists("LMS Assignment", {"test_kit": file.file_url})
	)


class SubmissionFile(File):
	def is_downloadable(self):
		user = frappe.session.user
		from lms.lms.group_work import can_read_group_file

		readable = super().is_downloadable() or can_read_group_file(self, user)
		return readable and file_permission(self, user) and not is_test_kit(self, user)


@frappe.whitelist()
def get_file_access(submission: str) -> dict:
	"""For the submission page: whether the current user's submitted file is closed."""
	doc = frappe.get_doc(SUBMISSION, submission)
	doc.check_permission("read")
	return {"closed": files_closed_to(doc)}
