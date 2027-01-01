"""Fork: quiz marks with two decimals, and partial credit for multiple-answer questions."""

from frappe.utils import flt

from lms.lms.quizzes.question_media import QUESTION_CORRECTNESS_FIELDS, QUESTION_OPTION_FIELDS


def round_marks(value: float | str | None) -> float:
	return flt(value, 2)


def format_marks(value: float | str | None) -> str:
	"""Marks for a message: 3, 2.5, 0.67."""
	return f"{round_marks(value):.2f}".rstrip("0").rstrip(".")


def partial_marks(question: dict, answer: list, marks_out_of: float) -> float:
	"""The share of marks for picking only right options but not all of them, or 0."""
	if not question["multiple"]:
		return 0.0
	options = [
		(question[option] in answer, question[is_correct])
		for option, is_correct in zip(QUESTION_OPTION_FIELDS, QUESTION_CORRECTNESS_FIELDS, strict=True)
		if question[option]
	]
	if any(picked and not is_correct for picked, is_correct in options):
		return 0.0
	right = [picked for picked, is_correct in options if is_correct]
	return round_marks(marks_out_of * sum(right) / len(right)) if right else 0.0
