"""The grading actions for an assignment submission whose assignment tracks marks.

On an assignment with `max_marks` > 0 a submission's status and obtained_marks
change only through these two actions (spec-passing-percentage.md): they set a
flag that `apply_assignment_marks` (lms/lms/assessment_marks.py) honours, and a
client can't set that flag, so no other save can change the grade. Grading at 0
marks is just a Grade with 0. Who graded (`evaluator`) is recorded by the grading
lock (lms/lms/grading_lock.py).
"""

import frappe
from frappe import _

from lms.lms.assessment_marks import CLEAR, GRADE
from lms.lms.quiz_marks import round_marks
from lms.lms.rubric import active_rubric, score_rubric
from lms.lms.utils import PRIVILEGED_ROLES

SUBMISSION = "LMS Assignment Submission"


def _submission_for_grading(submission: str):
	if not isinstance(submission, str) or not submission:
		frappe.throw(_("Invalid submission."))
	if not PRIVILEGED_ROLES & set(frappe.get_roles()):
		frappe.throw(_("Only evaluators and instructors can grade submissions."), frappe.PermissionError)
	doc = frappe.get_doc(SUBMISSION, submission)
	doc.check_permission("write")
	return doc


def _result(doc) -> dict:
	return {"status": doc.status, "obtained_marks": doc.obtained_marks, "max_marks": doc.max_marks}


@frappe.whitelist(methods=["POST"])
def grade_submission(
	submission: str,
	obtained_marks: float | None = None,
	rubric_scores: list | str | None = None,
	comments: str | None = None,
) -> dict:
	"""Grade (or re-grade) a submission: with the assignment's active rubric from
	`rubric_scores` ([{criterion, level, comment}]), else at `obtained_marks`. The
	server sets Pass or Fail from the marks and the assignment's passing_percentage."""
	doc = _submission_for_grading(submission)
	max_marks = round_marks(frappe.db.get_value("LMS Assignment", doc.assignment, "max_marks"))
	if max_marks <= 0:
		frappe.throw(_("This assignment doesn't track marks. Set Pass or Fail instead."))
	rubric = active_rubric(doc.assignment)
	if rubric:
		rows = score_rubric(rubric, rubric_scores)
		doc.rubric_scores = frappe.as_json(rows)
		doc.obtained_marks = round_marks(sum(row["marks"] for row in rows))
	elif obtained_marks is None:
		frappe.throw(_("Enter the obtained marks."))
	else:
		doc.rubric_scores = None
		doc.obtained_marks = obtained_marks
	if comments is not None:
		doc.comments = comments
	doc.flags.grading_action = GRADE
	doc.save()
	return _result(doc)


@frappe.whitelist(methods=["POST"])
def clear_evaluation(submission: str) -> dict:
	"""Withdraw a submission's grade: Not Graded, 0 marks."""
	doc = _submission_for_grading(submission)
	doc.flags.grading_action = CLEAR
	doc.save()
	return _result(doc)
