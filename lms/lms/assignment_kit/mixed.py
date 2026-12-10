"""Manual + Automatic: an Assignment Kit graded in two parts that don't overlap
(ASSIGNMENT_KIT_SPEC.md §6.5). The tests give the automatic part, `test_marks` on the
assignment; graders give the manual part, the rest of max_marks, by marks or with an
optional rubric that adds up to it. The submission is graded (Pass or Fail, from the
total) only once both are done, in either order.

On the submission: `auto_score` is the automatic part, `manual_marks` the manual one,
and the grader record (`evaluator`) says the manual part is graded. Both grading paths,
a grader's Grade (lms/lms/grading.py) and the tests' finish (grading.py apply_result,
with the `tests_part` flag), save with the GRADE flag, so `settle` runs from one call in
apply_assignment_marks; `record_grader` keeps the grader record from grading_lock.py.
"""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from lms.lms.assessment_marks import CLEAR, GRADE, status_from_marks
from lms.lms.quiz_marks import format_marks, round_marks

ASSIGNMENT = "LMS Assignment"
MIXED = "Manual + Automatic"


def is_mixed(assignment: str) -> bool:
	values = frappe.db.get_value(ASSIGNMENT, assignment, ["type", "grading_method"], as_dict=True)
	return bool(values and values.type == "Assignment Kit" and values.grading_method == MIXED)


def tests_max(assignment: str) -> float:
	"""The tests' marks: the automatic part, or all of max_marks on an Automatic kit."""
	from lms.lms.group_work import graded_max

	values = frappe.db.get_value(
		ASSIGNMENT, assignment, ["max_marks", "test_marks", "group_work", "max_group_marks"], as_dict=True
	)
	return round_marks(values.test_marks) if is_mixed(assignment) else graded_max(values)


def settle(doc, max_marks, passing_percentage) -> None:
	"""On a GRADE: the marks are the two parts', and the grade waits for both."""
	if not is_mixed(doc.assignment):
		return
	if not doc.flags.tests_part:  # a grader's Grade: what they gave is the manual part
		manual_max = round_marks(
			max_marks - flt(frappe.db.get_value(ASSIGNMENT, doc.assignment, "test_marks"))
		)
		if round_marks(doc.obtained_marks) > manual_max:
			frappe.throw(
				_("Marks for the manual part ({0}) cannot exceed its max marks ({1}).").format(
					format_marks(doc.obtained_marks), format_marks(manual_max)
				)
			)
		doc.manual_marks = round_marks(doc.obtained_marks)
	manual_done = not doc.flags.tests_part or bool(doc.evaluator)
	tests_done = doc.auto_status == "Done"
	doc.obtained_marks = round_marks(
		(flt(doc.manual_marks) if manual_done else 0) + (flt(doc.auto_score) if tests_done else 0)
	)
	both = manual_done and tests_done
	doc.status = (
		status_from_marks(max_marks, doc.obtained_marks, passing_percentage) if both else "Not Graded"
	)


def record_grader(doc, stored, user: str, before: tuple, after: tuple) -> bool:
	"""grading_lock.py: who graded the manual part, kept while the grade waits for the
	tests and after. False when the assignment isn't Manual + Automatic."""
	if not is_mixed(doc.assignment):
		return False
	action = doc.flags.grading_action
	if action == CLEAR:
		doc.evaluator = doc.evaluator_name = doc.evaluated_on = doc.graded_by = None
	elif action == GRADE and not doc.flags.tests_part:  # the first grader stays, as on any grade
		doc.evaluator = (stored and stored.get("evaluator")) or user
		doc.evaluator_name = frappe.db.get_value("User", doc.evaluator, "full_name") or doc.evaluator
		doc.graded_by, doc.evaluated_on = "Person", now_datetime()
	else:  # the tests' finish, or any other save
		for field in ("evaluator", "evaluator_name", "graded_by", "evaluated_on"):
			doc.set(field, stored.get(field) if stored else None)
		if doc.evaluator and before[:5] != after[:5]:
			doc.evaluated_on = now_datetime()
	return True


def waiting_for(doc) -> str:
	"""What a Manual + Automatic submission's grade still waits for: "tests", "manual" or ""."""
	if doc.status in ("Pass", "Fail"):
		return ""
	if doc.auto_status != "Done":
		return "tests" if doc.evaluator else ""
	return "manual"
