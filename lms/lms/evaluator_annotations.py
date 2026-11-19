"""LMS Assignment Submission.evaluator_annotations: the evaluator's PDF markup.

Written by the PDF viewer on the grading page (AssignmentPdfReview.vue). Kept in
its own module so the submission controller gains a single call.
"""

import frappe

from lms.lms.people import ADMIN_SITE_ROLES, can_grade


def guard_evaluator_annotations(doc) -> None:
	"""Called from the submission's validate().

	The field is a grading field: a write by anyone who may not grade (a learner,
	or a Course Creator who isn't also an evaluator) through insert, update or
	frappe.client.set_value is reverted to the stored value, like the status and
	comments enforce_grading_permission guards, by the same rule. Annotations are also dropped
	when the PDF itself is replaced: they would sit over the wrong content.
	"""
	previous = None if doc.is_new() else doc.get_doc_before_save()

	if not (can_grade() or ADMIN_SITE_ROLES & set(frappe.get_roles())):
		doc.evaluator_annotations = previous.get("evaluator_annotations") if previous else None

	if previous and previous.assignment_attachment != doc.assignment_attachment:
		doc.evaluator_annotations = None
