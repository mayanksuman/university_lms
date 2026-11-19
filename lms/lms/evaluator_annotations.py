"""LMS Assignment Submission.evaluator_annotations: the evaluator's marks on a submitted PDF."""

import frappe

from lms.lms.access.submission import require_grader


@frappe.whitelist(methods=["POST"])
def save_annotations(submission: str, annotations: str) -> None:
	"""Store the PDF viewer's annotations on `submission`. For those who may grade it."""
	# Locked: a grade saved at the same moment would fail as changed meanwhile.
	doc = frappe.get_doc("LMS Assignment Submission", submission, for_update=True)
	require_grader(doc)
	doc.evaluator_annotations = annotations
	# nosemgrep: lms-unjustified-ignore-permissions - require_grader allows only a grader of this submission
	doc.save(ignore_permissions=True)
