"""Fork: a learner's file on a submission closes to them once the batch it was made in has
ended. Outside a batch there is no end date. Staff are limited only by a frozen batch, whose
files are its editors' alone.

Frappe lets a File's owner download it before any has_permission hook runs, so the rule sits in
File.is_downloadable, which every route serving a private file asks."""

import frappe
from frappe.model.document import Document
from frappe.utils import getdate

from lms.lms.access.assessment import can_read_as_staff
from lms.lms.frozen_batch import hides, is_frozen
from lms.lms.group_work import shares_work
from lms.lms.learner_access import can_read
from lms.lms.learner_methods import allow_learners

ASSIGNMENT, SUBMISSION = "LMS Assignment", "LMS Assignment Submission"


def files_closed_to(doc: Document | dict, user: str | None = None) -> bool:
	user = user or frappe.session.user
	if is_frozen(doc.batch):
		return hides(doc.batch, user)
	if not is_learner_view(doc, user):
		return False
	end = frappe.db.get_value("LMS Batch", doc.batch, "end_date") if doc.batch else None
	return bool(end) and getdate(end) < getdate()


def is_learner_view(doc: Document | dict, user: str | None = None) -> bool:
	"""The member reading their own submission or their group's work, rather than staff reviewing it."""
	user = user or frappe.session.user
	reads = doc.member == user or shares_work(doc, user)
	return reads and not can_read_as_staff(ASSIGNMENT, doc.assignment, user=user)


class SubmissionFile:
	"""Extends File, over lms.lms.access.files.RestrictedFile."""

	def is_downloadable(self) -> bool:
		return super().is_downloadable() and not self._closed() and not self._is_test_kit()

	def _closed(self) -> bool:
		"""Judged by the address: an unattached upload of the same bytes shares it."""
		docs = [
			doc
			for doc in frappe.get_all(
				SUBMISSION,
				{"assignment_attachment": self.file_url},
				["name", "assignment", "member", "batch", "assignment_attachment"],
			)
			if doc.assignment_attachment == self.file_url  # the collation ignores case
		]
		return bool(docs) and all(files_closed_to(doc) for doc in docs)

	def _is_test_kit(self) -> bool:
		"""Only the assignment's staff download its tests."""
		kits = frappe.get_all(ASSIGNMENT, {"test_kit": self.file_url}, pluck="name") if self.file_url else []
		return bool(kits) and not any(can_read_as_staff(ASSIGNMENT, name) for name in kits)


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_file_access(submission: str) -> dict:
	"""For the submission page: whether the caller's submitted file is closed to them."""
	if not frappe.db.exists(SUBMISSION, submission) or not can_read(SUBMISSION, submission):
		frappe.throw(frappe._("You cannot read this submission."), frappe.PermissionError)
	doc = frappe.db.get_value(SUBMISSION, submission, ["assignment", "member", "batch"], as_dict=True)
	return {"closed": files_closed_to(doc)}
