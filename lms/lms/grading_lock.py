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
from lms.lms.assignment_kit import GRACE
from lms.lms.batch_assessment import ASSIGNMENT, apply_batch_window, evaluators_in, own_window
from lms.lms.submission_batch import batch_filter

GRADED = ("Pass", "Fail")


def settle_grader(doc: Document) -> None:
	"""From the submission's validate, once its grade fields changed and a grader changed them."""
	stored = doc.get_doc_before_save()
	if doc.flags.graded_by_tests:
		_settle_tests(doc)
		return
	if doc.changed(MARK_FIELDS) and (opens_on := grading_opens_on(doc)):
		frappe.throw(_("Grading opens when submissions close on {0}.").format(opens_on))
	if stored and (grader := locked_by(stored)):
		frappe.throw(
			_("This submission was graded by {0}.").format(get_fullname(grader)), frappe.PermissionError
		)
	keeps_grader = stored and _is_graded(stored) and _is_graded(doc) and stored.evaluator
	doc.evaluator = stored.evaluator if keeps_grader else frappe.session.user
	# Not fetched: links are read before validate.
	doc.evaluator_name = get_fullname(doc.evaluator)
	doc.evaluated_on = now_datetime()
	doc.graded_by = "Person" if _is_graded(doc) else None


def _settle_tests(doc: Document) -> None:
	"""An Assignment Kit's tests finished (assignment_kit/grading.py): no person graded an
	Automatic one; the grader of a Manual + Automatic one's manual part stays."""
	if not doc.manual_graded:
		doc.evaluator = doc.evaluator_name = None
		doc.graded_by = "Automatic" if doc.status in GRADED else None
	doc.evaluated_on = now_datetime() if doc.status in GRADED else doc.evaluated_on


def _is_graded(doc: Document) -> bool:
	"""Also when only its manual part is, and the grade waits for the tests."""
	return doc.status in GRADED or bool(doc.manual_graded)


def grading_opens_on(doc: Document) -> str | None:
	window = apply_batch_window(own_window(ASSIGNMENT, doc.assignment), ASSIGNMENT, doc.assignment, doc.batch)
	end = window.get("schedule_end") and get_datetime(window.get("schedule_end"))
	if end and frappe.db.get_value(ASSIGNMENT, doc.assignment, "type") == "Assignment Kit":
		end += GRACE  # a finished archive may still be on its way
	return format_datetime(end) if end and now_datetime() <= end else None


def locked_by(doc: Document) -> str | None:
	"""The grader whose grade the session user may not change."""
	grader, user = doc.evaluator, frappe.session.user
	if not _is_graded(doc) or not grader or grader == user or _instructs(doc, user):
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
	graded_by_another = _is_graded(doc) and doc.evaluator and doc.evaluator != frappe.session.user
	return {
		"locked": bool(locked_by(doc)),
		"opens_on": grading_opens_on(doc),
		"graded_by": get_fullname(doc.evaluator) if graded_by_another else None,
		"evaluators": [get_fullname(user) for user in evaluators_in(doc.batch, ASSIGNMENT, doc.assignment)],
	}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def next_ungraded_submission(submission: str) -> str | None:
	"""The submission to grade after this one: the same assignment and batch, next by
	submission time and wrapping round, among those the caller reviews."""
	doc = frappe.get_doc("LMS Assignment Submission", submission)
	require_grader(doc)
	waiting = {
		"assignment": doc.assignment,
		"status": "Not Graded",
		"manual_graded": 0,  # one that only waits for its tests
		"name": ["!=", doc.name],
		**batch_filter(doc.batch),
	}
	if doc.assignment_group:  # fork: graded whole, so on to another group
		waiting["assignment_group"] = ["!=", doc.assignment_group]
	queue = frappe.get_list(
		"LMS Assignment Submission", waiting, ["name", "creation"], order_by="creation asc, name asc"
	)
	later = [row.name for row in queue if (row.creation, row.name) > (doc.creation, doc.name)]
	return (later or [row.name for row in queue] or [None])[0]
