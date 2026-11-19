"""Quiz marks: fractional storage and partial credit for multi-select questions.

Kept out of lms_quiz.py so the fork touches that busy upstream file only with
one-line calls into this module.

Marks are Float across the quiz domain (LMS Question / LMS Quiz Question marks,
LMS Quiz total_marks and marks_to_cut, LMS Quiz Submission score and
score_out_of, LMS Quiz Result marks and marks_out_of). Every value is stored,
and shown, with MARKS_PRECISION decimal places at most: the fields' precision
is 2, which also makes their columns decimal(21,2).
"""

from frappe.utils import flt

# Decimal places marks are stored and shown with (frontend/src/utils/marks.ts
# rounds the same way). Matches the "precision" of the marks fields.
MARKS_PRECISION = 2


def round_marks(value) -> float:
	return flt(value, MARKS_PRECISION)


def format_marks(value) -> str:
	"""Marks for a message: at most two decimal places, no trailing zeros (3, not 3.0)."""
	return f"{round_marks(value):.{MARKS_PRECISION}f}".rstrip("0").rstrip(".")


def round_quiz_marks(quiz) -> None:
	"""Round an LMS Quiz's own marks fields before its totals are computed."""
	quiz.marks_to_cut = round_marks(quiz.marks_to_cut)
	for row in quiz.questions:
		row.marks = round_marks(row.marks)


def score_choice_answer(question: str, answer: list, marks_out_of: float) -> tuple[int, float]:
	"""Score a Choices question with partial credit for MSQs.

	Returns ``(verdict, marks)``:

	- ``(1, marks_out_of)``: every correct option is picked and nothing else.
	- ``(2, share)``: a non-empty subset of the correct options is picked and
	  nothing else, ``share = marks_out_of * picked_correct / total_correct``
	  rounded to MARKS_PRECISION. Single-correct questions never land here (the
	  only "subset" is the empty one), so partial credit is specific to MSQs.
	- ``(0, 0)``: any wrong option is picked, or nothing is.

	Negative marking is the caller's: partial is already the "some credit" path
	and must not be dragged negative.
	"""
	# Imported here: lms_question and lms_quiz both import this module.
	from lms.lms.doctype.lms_question.lms_question import (
		QUESTION_CORRECTNESS_FIELDS,
		QUESTION_OPTION_FIELDS,
	)
	from lms.lms.doctype.lms_quiz.lms_quiz import get_question_details

	question_details = get_question_details(question)
	correct_options = []
	wrong_options = []
	for option_field, correctness_field in zip(
		QUESTION_OPTION_FIELDS, QUESTION_CORRECTNESS_FIELDS, strict=True
	):
		option = question_details[option_field]
		if not option:
			continue
		if question_details[correctness_field]:
			correct_options.append(option)
		else:
			wrong_options.append(option)

	if any(opt in answer for opt in wrong_options):
		return 0, 0.0
	picked_correct = sum(1 for opt in correct_options if opt in answer)
	if picked_correct == 0:
		return 0, 0.0
	if picked_correct == len(correct_options):
		return 1, round_marks(marks_out_of)
	return 2, round_marks(flt(marks_out_of) * picked_correct / len(correct_options))


def partial_choice_marks(question_details, answer: list) -> float:
	"""The partial credit an answer that is not fully correct earns, or 0.

	``question_details`` is the LMS Quiz Question row process_results reads
	(question, marks, type). Only Choices questions earn partial credit.
	"""
	if question_details.type != "Choices":
		return 0.0
	verdict, marks = score_choice_answer(question_details.question, answer, flt(question_details.marks))
	return marks if verdict == 2 else 0.0
