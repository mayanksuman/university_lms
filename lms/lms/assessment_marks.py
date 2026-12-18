"""Marks on assignments and programming exercises.

`max_marks` on LMS Assignment and LMS Programming Exercise, and `obtained_marks`
(plus the parent's `max_marks`, fetched) on their submissions. All are Float with
two decimal places, stored and shown, the same as quiz marks (lms/lms/quiz_marks.py).
A `max_marks` of 0 means marks are not tracked and the pass/fail status alone
counts, decided as before (by hand on assignments, by all test cases passing on
exercises). With `max_marks` > 0 the status follows the marks: Pass when
obtained_marks is at least the parent's `passing_percentage` % of max_marks
(spec-passing-percentage.md). Not Applicable is no longer a grade.

Kept out of the controllers and lms/lms/api.py, which are busy upstream files,
so they only gain one-line calls into this module.
"""

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms.gradebook import ensure_not_frozen
from lms.lms.quiz_marks import format_marks, round_marks
from lms.lms.utils import PRIVILEGED_ROLES

# The two grading actions (lms/lms/grading.py) mark the save with this flag. A
# client can't set it, so on an assignment that tracks marks nothing else can
# change the grade.
GRADE, CLEAR = "grade", "clear"
DEFAULT_PASSING_PERCENTAGE = 30


def round_max_marks(doc) -> None:
	"""LMS Assignment / LMS Programming Exercise validate: store max_marks with two
	decimal places, and keep passing_percentage within 0-100."""
	doc.max_marks = round_marks(doc.max_marks)
	percentage = doc.get("passing_percentage")
	if percentage is not None and not 0 <= cint(percentage) <= 100:
		frappe.throw(_("Passing percentage must be between 0 and 100."))


def status_from_marks(max_marks, obtained_marks, passing_percentage, passed="Pass", failed="Fail") -> str:
	"""Pass when obtained_marks is at least passing_percentage % of max_marks
	(inclusive). Only meaningful when max_marks > 0."""
	max_marks, obtained_marks = round_marks(max_marks), round_marks(obtained_marks)
	if max_marks <= 0:
		return passed
	return passed if obtained_marks * 100 >= cint(passing_percentage) * max_marks else failed


# What a grader sets on an assignment submission, and its value before grading.
GRADING_FIELDS = {
	"status": "Not Graded",
	"obtained_marks": 0,
	"comments": None,
	"evaluator": None,
	"rubric_scores": None,
	"evaluator_annotations": None,
}


def refuse_learner_grading(doc) -> None:
	"""LMS Assignment Submission validate, first, before anything changes the row: a
	save by someone who doesn't grade (a learner on their own submission) that changes a
	grading field is refused, where later steps would put it back quietly; a refused
	call reads as one. A grader, an instructor or an administrator goes on to the checks
	of their own; the server's grading steps run inside validate, after this."""
	from frappe.utils import flt

	from lms.lms.people import can_grade
	from lms.lms.permissions import _is_unrestricted

	if doc.flags.ignore_permissions or doc.flags.grading_action or doc.flags.automatic_grade:
		return
	user = frappe.session.user
	if can_grade(user) or _is_unrestricted(user) or PRIVILEGED_ROLES & set(frappe.get_roles(user)):
		return
	previous = None if doc.is_new() else doc.get_doc_before_save()

	def same(field, value, before):
		if field == "obtained_marks":
			return flt(value) == flt(before)
		return (value or None) == (before or None) or (field == "status" and not value and doc.is_new())

	for field, default in GRADING_FIELDS.items():
		if not doc.meta.has_field(field):
			continue
		before = previous.get(field) if previous else default
		if not same(field, doc.get(field), before):
			frappe.throw(_("Only evaluators can grade submissions."), frappe.PermissionError)


def apply_assignment_marks(doc) -> None:
	"""LMS Assignment Submission validate, after enforce_grading_permission.

	An assignment with max_marks > 0 grades from the marks: its submission's
	status and obtained_marks change only through the grading actions (the
	`grading_action` flag), and the status follows the marks. Any other save, by
	anyone, keeps them as stored. With max_marks = 0 (marks not tracked) grading
	works as before: a grader sets Pass / Fail by hand, and only graders may set
	obtained_marks. Not Applicable can't be set any more.
	"""
	ensure_not_frozen("LMS Assignment", doc.assignment, doc.member, doc.batch)
	if doc.get("assignment_group"):
		from lms.lms.group_work import apply_group_marks

		return apply_group_marks(doc)  # group marks plus individual marks
	assignment = (
		frappe.db.get_value(
			"LMS Assignment", doc.assignment, ["max_marks", "passing_percentage"], as_dict=True
		)
		or frappe._dict()
	)
	max_marks = round_marks(assignment.max_marks)
	previous = None if doc.is_new() else doc.get_doc_before_save()
	action = doc.flags.grading_action

	if action == CLEAR:
		doc.status, doc.obtained_marks = "Not Graded", 0
	elif max_marks > 0:
		if action == GRADE:
			_check_obtained_marks(
				doc, max_marks, _("Obtained marks ({0}) cannot exceed the assignment's max marks ({1}).")
			)
			doc.status = status_from_marks(max_marks, doc.obtained_marks, assignment.passing_percentage)
			from lms.lms.assignment_kit.mixed import settle  # imports this module

			settle(doc, max_marks, assignment.passing_percentage)  # Manual + Automatic: both parts
		else:
			doc.status = previous.get("status") if previous else "Not Graded"
			doc.obtained_marks = previous.get("obtained_marks") if previous else 0
	else:
		if not PRIVILEGED_ROLES & set(frappe.get_roles()):
			doc.obtained_marks = previous.get("obtained_marks") if previous else 0
		_check_obtained_marks(doc, 0, "")

	if doc.status == "Not Applicable" and (not previous or previous.get("status") != "Not Applicable"):
		frappe.throw(_("Not Applicable is no longer a grade. Use Pass or Fail."))


def apply_exercise_marks(doc) -> None:
	"""LMS Programming Exercise Submission validate. Who may save the row at all is
	validate_grading_source's job: the server's own run, or a reviewer. With
	max_marks > 0 the status follows the marks, as on every server run."""
	ensure_not_frozen("LMS Programming Exercise", doc.exercise, doc.member, doc.batch)
	exercise = (
		frappe.db.get_value(
			"LMS Programming Exercise", doc.exercise, ["max_marks", "passing_percentage"], as_dict=True
		)
		or frappe._dict()
	)
	_check_obtained_marks(
		doc,
		exercise.max_marks,
		_("Obtained marks ({0}) cannot exceed the exercise's max marks ({1})."),
	)
	if round_marks(exercise.max_marks) > 0:
		doc.status = status_from_marks(
			exercise.max_marks, doc.obtained_marks, exercise.passing_percentage, "Passed", "Failed"
		)


def _check_obtained_marks(doc, ceiling, too_high: str) -> None:
	doc.obtained_marks = round_marks(doc.obtained_marks)
	if doc.obtained_marks < 0:
		frappe.throw(_("Obtained marks cannot be negative."))
	ceiling = round_marks(ceiling)
	if ceiling and doc.obtained_marks > ceiling:
		frappe.throw(too_high.format(format_marks(doc.obtained_marks), format_marks(ceiling)))


def compute_exercise_marks(exercise: str, test_cases: list) -> float:
	"""Auto-grade a programming exercise run: max_marks * passed / total, rounded to
	two decimal places. Every case passed gives full marks, none gives 0. An
	exercise with max_marks = 0 keeps pass/fail-only grading (marks stay 0)."""
	max_marks = round_marks(frappe.db.get_value("LMS Programming Exercise", exercise, "max_marks"))
	if max_marks <= 0 or not test_cases:
		return 0.0
	passed = sum(1.0 for row in test_cases if row.get("status") == "Passed")
	return round_marks(max_marks * passed / len(test_cases))


def exercise_status(exercise: str, test_cases: list) -> str:
	"""The status of a programming exercise run. With max_marks > 0 it follows the
	auto-graded marks and the exercise's passing_percentage; with max_marks = 0 it
	is as before: Passed only when every test case passed."""
	values = (
		frappe.db.get_value(
			"LMS Programming Exercise", exercise, ["max_marks", "passing_percentage"], as_dict=True
		)
		or frappe._dict()
	)
	if round_marks(values.max_marks) > 0:
		return status_from_marks(
			values.max_marks,
			compute_exercise_marks(exercise, test_cases),
			values.passing_percentage,
			"Passed",
			"Failed",
		)
	if test_cases and all(row.get("status", "Failed") == "Passed" for row in test_cases):
		return "Passed"
	return "Failed"
