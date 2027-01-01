"""Fork: a graded quiz shows its answers once, after the learner's last attempt.

A quiz is graded when a batch lists it among its assessments. With "Show Answers" on and an
attempt limit, the submit that uses the last attempt returns a review: each question, the
learner's answer, whether it was right, the correct answers and the explanations. Nothing serves
it again. Before that the learner gets their marks, never which answers were right, and checks
nothing live. Any other quiz acts as upstream's, and staff always see the stored setting."""

import frappe
from frappe.model.document import Document
from frappe.utils import add_to_date, now_datetime

from lms.lms.access.assessment import can_administer_assessment
from lms.lms.access.assessment_placements import running_batches
from lms.lms.submission_batch import batch_filter

QUIZ, SUBMISSION, OPEN_ENDED = "LMS Quiz", "LMS Quiz Submission", "Open Ended"
# How long the images of a review's explanations load after the attempt that opened it.
MEDIA_HOURS = 1


def hide_answers(details: dict, quiz: str) -> None:
	"""Turn "Show Answers" off in what a learner's page, submit and media read of the quiz. An
	open-ended quiz has nothing to check live, so there it is off for everyone."""
	if details.get("show_answers") and not checks_live(quiz):
		details["show_answers"] = 0


def checks_live(quiz: str) -> bool:
	"""Whether the caller may check answers during an attempt."""
	doc = frappe.get_cached_doc(QUIZ, quiz)
	if not doc.show_answers or any(row.type == OPEN_ENDED for row in doc.questions):
		return False
	return not running_batches(QUIZ, quiz) or can_administer_assessment(QUIZ, quiz)


def has_review(quiz: str, member: str, batch: str | None) -> bool:
	"""Whether the member has used their last attempt in `batch` at a graded quiz that shows answers."""
	setting = frappe.get_cached_value(QUIZ, quiz, ["show_answers", "max_attempts"], as_dict=True)
	if not (setting and setting.show_answers and setting.max_attempts and running_batches(QUIZ, quiz)):
		return False
	used = frappe.db.count(SUBMISSION, {"quiz": quiz, "member": member, **batch_filter(batch)})
	return used >= setting.max_attempts


def is_review_open(quiz: str) -> bool:
	"""Whether the caller's review may still be on screen, so its explanations' images load."""
	member = frappe.session.user
	last = frappe.db.get_value(
		SUBMISSION,
		{"quiz": quiz, "member": member, "creation": [">", add_to_date(now_datetime(), hours=-MEDIA_HOURS)]},
		["name", "batch"],
		as_dict=True,
		order_by="creation desc",
	)
	return bool(last) and has_review(quiz, member, last.batch)


def review_of(submission: Document, results: list[dict]) -> list[dict] | None:
	"""The review submit_quiz returns with the last attempt, from its scored `results`."""
	from lms.lms.private_media import _rewrite_question_private_media
	from lms.lms.quizzes.grading import ANSWER_KEY_FIELDS
	from lms.lms.quizzes.question_media import QUESTION_EXPLANATION_FIELDS

	if not has_review(submission.quiz, submission.member, submission.batch):
		return None
	names = [row["question_name"] for row in results]
	fields = [*ANSWER_KEY_FIELDS, "question", *QUESTION_EXPLANATION_FIELDS]
	questions = {
		row.name: _rewrite_question_private_media(row)
		for row in frappe.get_all("LMS Question", {"name": ("in", names)}, fields)
	}
	return [_reviewed(row, questions[row["question_name"]]) for row in results]


def _reviewed(row: dict, question: frappe._dict) -> dict:
	kind, answer = row["question_type"], row["answer"]
	marked = kind != OPEN_ENDED  # an instructor marks those later
	return {
		"question": question.question,
		"type": kind,
		"answer": answer,
		"is_correct": bool(row["is_correct"]) if marked and answer.strip() else None,
		"marks": row["marks"] if marked else None,
		"marks_out_of": row["marks_out_of"],
		"options": _options(question, answer) if kind == "Choices" else [],
		"accepted": _filled(question, "possibility") if kind == "User Input" else [],
	}


def _filled(question: frappe._dict, field: str) -> list[str]:
	return [question[f"{field}_{i}"] for i in range(1, 11) if question[f"{field}_{i}"]]


def _options(question: frappe._dict, answer: str) -> list[dict]:
	# An attempt keeps several picks joined by ", ", which an option may hold itself.
	whole = answer in _filled(question, "option")
	return [
		{
			"text": text,
			"correct": bool(question[f"is_correct_{i}"]),
			"chosen": text == answer if whole else f", {text}, " in f", {answer}, ",
			"explanation": question[f"explanation_{i}"],
		}
		for i in range(1, 11)
		if (text := question[f"option_{i}"])
	]
