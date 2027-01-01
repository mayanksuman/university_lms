"""Fork: marks on assignments and programming exercises. With max_marks above 0, Pass or
Fail follows the marks and passing_percentage; at 0 they are graded as upstream grades them."""

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.assignment_kit import mixed
from lms.lms.group_work.marks import settle as settle_group
from lms.lms.quizzes.marks import format_marks, round_marks
from lms.lms.rubric import active_rubric, score_rubric, validate_rubric

# What an assignment's grade is made of: any of them changed is a new grade.
MARK_FIELDS = ("status", "obtained_marks", "rubric_scores", "manual_marks", "manual_graded", "auto_score")


def validate_marking(doc: Document) -> None:
	"""For LMS Assignment and LMS Programming Exercise."""
	doc.max_marks = round_marks(doc.max_marks)
	if (doc.passing_percentage or 0) > 100:
		frappe.throw(_("Passing percentage must be between 0 and 100."))
	if doc.doctype == "LMS Assignment":
		validate_rubric(doc)


def get_marking(doctype: str, name: str) -> tuple[float, int]:
	max_marks, passing_percentage = frappe.db.get_value(doctype, name, ["max_marks", "passing_percentage"])
	return round_marks(max_marks), passing_percentage or 0


def grade_assignment_by_marks(doc: Document) -> None:
	"""A graded submission's status, from the marks its grader set."""
	if settle_group(doc) or mixed.settle(doc):  # an Assignment Kit graded by a person and by its tests
		return
	max_marks, passing_percentage = get_marking("LMS Assignment", doc.assignment)
	picked = pick_levels(doc, graded=doc.status != "Not Graded")
	if picked is not None:
		doc.obtained_marks = picked
	# A later change of the assignment's max marks changes no grade given.
	doc.max_marks = max_marks
	if not max_marks or doc.status == "Not Graded":
		doc.obtained_marks = 0
		return
	doc.obtained_marks = round_marks(doc.obtained_marks)
	if not 0 <= doc.obtained_marks <= max_marks:
		frappe.throw(_("Give marks from 0 to {0}.").format(format_marks(max_marks)))
	doc.status = "Pass" if passes(doc.obtained_marks, max_marks, passing_percentage) else "Fail"


def pick_levels(doc: Document, *, graded: bool) -> float | None:
	"""Keep a copy of the rubric levels the grader picked, and add up their marks. None without
	a rubric in use."""
	rubric = active_rubric(doc.assignment) if graded else None
	picks = score_rubric(rubric, doc.rubric_scores) if rubric else []
	doc.rubric_scores = frappe.as_json(picks) if picks else None
	return sum(pick["marks"] for pick in picks) if picks else None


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
