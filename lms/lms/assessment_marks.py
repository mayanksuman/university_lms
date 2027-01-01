"""Fork: marks on assignments and programming exercises. With max_marks above 0, Pass or
Fail follows the marks and passing_percentage; at 0 they are graded as upstream grades them."""

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.quizzes.marks import format_marks, round_marks


def validate_marking(doc: Document) -> None:
	"""For LMS Assignment and LMS Programming Exercise."""
	doc.max_marks = round_marks(doc.max_marks)
	if (doc.passing_percentage or 0) > 100:
		frappe.throw(_("Passing percentage must be between 0 and 100."))


def get_marking(doctype: str, name: str) -> tuple[float, int]:
	max_marks, passing_percentage = frappe.db.get_value(doctype, name, ["max_marks", "passing_percentage"])
	return round_marks(max_marks), passing_percentage or 0


def grade_assignment_by_marks(doc: Document) -> None:
	"""A graded submission's status, from the marks its grader set."""
	max_marks, passing_percentage = get_marking("LMS Assignment", doc.assignment)
	if not max_marks or doc.status == "Not Graded":
		doc.obtained_marks = 0
		return
	doc.obtained_marks = round_marks(doc.obtained_marks)
	if not 0 <= doc.obtained_marks <= max_marks:
		frappe.throw(_("Give marks from 0 to {0}.").format(format_marks(max_marks)))
	doc.status = "Pass" if passes(doc.obtained_marks, max_marks, passing_percentage) else "Fail"


def grade_exercise_by_marks(doc: Document) -> None:
	"""A run earns the share of the marks that its passed test cases are of all."""
	max_marks, passing_percentage = get_marking("LMS Programming Exercise", doc.exercise)
	if not max_marks or not doc.test_cases:
		doc.obtained_marks = 0
		return
	passed = sum(row.status == "Passed" for row in doc.test_cases)
	doc.obtained_marks = round_marks(max_marks * passed / len(doc.test_cases))
	doc.status = "Passed" if passes(doc.obtained_marks, max_marks, passing_percentage) else "Failed"


def passes(obtained_marks: float, max_marks: float, passing_percentage: int) -> bool:
	return obtained_marks * 100 >= passing_percentage * max_marks
