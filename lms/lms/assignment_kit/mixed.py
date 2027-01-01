"""Manual + Automatic: an Assignment Kit graded in two parts that don't overlap. The tests give
the automatic part, `test_marks` on the assignment; graders give the manual part, the rest of
max_marks, by marks or with a rubric that adds up to it. The submission is graded (Pass or
Fail, from the total) only once both are done, in either order.

On the submission `auto_score` is the automatic part, `manual_marks` the manual one, and
`manual_graded` says a grader has given it. Until both are in, it has no marks."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from lms.lms.group_work import group_max
from lms.lms.quizzes.marks import format_marks, round_marks

ASSIGNMENT = "LMS Assignment"
MIXED = "Manual + Automatic"


def is_mixed(assignment: str) -> bool:
	return frappe.db.get_value(ASSIGNMENT, assignment, ["type", "grading_method"]) == (
		"Assignment Kit",
		MIXED,
	)


def tests_max(assignment: str) -> float:
	"""The tests' marks: the automatic part, or all that is graded on an Automatic kit."""
	doc = frappe.get_cached_doc(ASSIGNMENT, assignment)
	return round_marks(doc.test_marks) if is_mixed(assignment) else group_max(doc)


def manual_max(doc: Document) -> float:
	"""What a grader gives on LMS Assignment `doc`, so what its rubric adds up to."""
	mixed = doc.type == "Assignment Kit" and doc.grading_method == MIXED
	return round_marks(group_max(doc) - (flt(doc.test_marks) if mixed else 0))


def take_manual_part(doc: Document) -> None:
	"""From the submission's grade(): what the grader gave is the manual part."""
	if is_mixed(doc.assignment):
		doc.manual_graded = doc.status != "Not Graded"
		doc.manual_marks = doc.obtained_marks if doc.manual_graded else 0


def manual_part(submission: dict, member: str) -> dict | None:
	"""For the page of whoever reviews it: the manual part's maximum, and its marks once given."""
	from lms.lms.submission_access import is_learner_view

	shown = frappe._dict(assignment=submission["assignment"], member=member)
	if submission["assignment_group"] or not is_mixed(shown.assignment) or is_learner_view(shown):
		return None
	graded, marks = frappe.db.get_value(
		"LMS Assignment Submission", submission["name"], ["manual_graded", "manual_marks"]
	)
	return {
		"max": manual_max(frappe.get_cached_doc(ASSIGNMENT, shown.assignment)),
		"marks": marks if graded else None,
	}


def settle(doc: Document) -> bool:
	"""From grade_assignment_by_marks: a Manual + Automatic submission's marks and status, from
	its two parts. False for any other, which is graded as usual."""
	if not is_mixed(doc.assignment):
		return False
	from lms.lms.assessment_marks import passes, pick_levels

	assignment = frappe.get_cached_doc(ASSIGNMENT, doc.assignment)
	if not doc.flags.graded_by_tests:
		picked = pick_levels(doc, graded=doc.manual_graded)
		doc.manual_marks = round_marks(doc.manual_marks if picked is None else picked)
		if not 0 <= doc.manual_marks <= manual_max(assignment):
			frappe.throw(
				_("Give marks from 0 to {0} for the manual part.").format(
					format_marks(manual_max(assignment))
				)
			)
	doc.max_marks = round_marks(assignment.max_marks)
	both = doc.manual_graded and doc.auto_status == "Done"
	doc.obtained_marks = round_marks(flt(doc.manual_marks) + flt(doc.auto_score)) if both else 0
	passed = passes(doc.obtained_marks, doc.max_marks, assignment.passing_percentage or 0)
	doc.status = ("Pass" if passed else "Fail") if both else "Not Graded"
	return True


def waiting_for(doc: Document) -> str:
	"""What a Manual + Automatic submission's grade still waits for: "tests", "manual" or ""."""
	if doc.status in ("Pass", "Fail"):
		return ""
	if doc.auto_status != "Done":
		return "tests" if doc.manual_graded else ""
	return "manual"
