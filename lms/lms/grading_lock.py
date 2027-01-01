"""Fork: when an assignment submission may be graded, and who may change a grade once given.

No grade or marks until the learner can no longer change the work, that is until the window
in force closes; comments and PDF annotations are fine before. Once graded, only its grader
(`evaluator`) or an instructor of its batch or course changes it. A grade an instructor gave
is open to the other graders while the batch has evaluators for the assignment."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import format_datetime, get_datetime, get_fullname, now_datetime

from lms.lms.access.batch import can_edit_batch
from lms.lms.access.course import can_edit_course
from lms.lms.access.submission import require_grader
from lms.lms.assessment_marks import MARK_FIELDS
from lms.lms.batch_assessment import ASSIGNMENT, apply_batch_window, evaluators_in, own_window

GRADED = ("Pass", "Fail")


def settle_grader(doc: Document) -> None:
	"""From the submission's validate, once its grade fields changed and a grader changed them."""
	stored = doc.get_doc_before_save()
	if doc.changed(MARK_FIELDS) and (opens_on := grading_opens_on(doc)):
		frappe.throw(_("Grading opens when submissions close on {0}.").format(opens_on))
	if stored and (grader := locked_by(stored)):
		frappe.throw(
			_("This submission was graded by {0}.").format(get_fullname(grader)), frappe.PermissionError
		)
	keeps_grader = stored and stored.status in GRADED and doc.status in GRADED and stored.evaluator
	doc.evaluator = stored.evaluator if keeps_grader else frappe.session.user
	# Not fetched: links are read before validate.
	doc.evaluator_name = get_fullname(doc.evaluator)
	doc.evaluated_on = now_datetime()


def grading_opens_on(doc: Document) -> str | None:
	window = apply_batch_window(own_window(ASSIGNMENT, doc.assignment), ASSIGNMENT, doc.assignment, doc.batch)
	end = window.get("schedule_end")
	return format_datetime(end) if end and now_datetime() <= get_datetime(end) else None


def locked_by(doc: Document) -> str | None:
	"""The grader whose grade the session user may not change."""
	grader, user = doc.evaluator, frappe.session.user
	if doc.status not in GRADED or not grader or grader == user or _instructs(doc, user):
		return None
	if _instructs(doc, grader) and evaluators_in(doc.batch, ASSIGNMENT, doc.assignment):
		return None
	return grader


def _instructs(doc: Document, user: str) -> bool:
	return can_edit_batch(doc.batch, user=user) or can_edit_course(doc.course, user=user)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_grading_lock(submission: str) -> dict:
	"""For the grading panel: whether the caller may grade now, and who else did or should."""
	doc = frappe.get_doc("LMS Assignment Submission", submission)
	require_grader(doc)
	graded_by_another = doc.status in GRADED and doc.evaluator and doc.evaluator != frappe.session.user
	return {
		"locked": bool(locked_by(doc)),
		"opens_on": grading_opens_on(doc),
		"graded_by": get_fullname(doc.evaluator) if graded_by_another else None,
		"evaluators": [get_fullname(user) for user in evaluators_in(doc.batch, ASSIGNMENT, doc.assignment)],
	}
