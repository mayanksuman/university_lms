"""A quiz's review, shown once, after the learner's last attempt.

"Show answers" is the author's switch for it. While a learner has attempts left they get
their marks only: upstream's summary of score, pass or fail, and how many answers were
right, wrong or unanswered, never which ones. Nothing during an attempt says whether an
answer was right either: upstream's live checking (check_answer and the explanations
shipped with each question) is off for learners, whatever the switch says.

The submit that uses the learner's last attempt returns, with its marks, the review of
that attempt: each question, the learner's answer, whether it was right, the correct
options and the explanations. Only that response carries it, and nothing serves it
again; the per-question right/wrong and marks of a stored submission are out of a
learner's reach by permlevel (LMS Quiz Result). A quiz with no attempt limit has no last
attempt, so it has no review. An attempt with an open-ended answer has no final marks
until it is graded (and, in a batch, until the batch is: result_release.py), so its
review gives no marks.

The review's explanations may hold private images, which the browser fetches through
serve_question_resource. That serves an explanation-only image to a learner while their
review is on screen: from the submit that used their last attempt for REVIEW_MEDIA_HOURS
(review_media_open), never before and not after.

All this is for a graded quiz: one a batch lists among its assessments (a frozen
batch too). A quiz no batch lists, such as a practice quiz in a lesson, acts as
upstream's: "Show answers" turns on live checking and the explanations, a spent
attempt opens the explanations, and there is no review (graded_in_a_batch).

Upstream reads the switch from the quiz payload, which batch_assessment.apply_batch_window
already rewrites for the session user: there it is off for a learner. Staff
(PRIVILEGED_ROLES) see the stored setting.
"""

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from lms.lms.utils import PRIVILEGED_ROLES

QUIZ = "LMS Quiz"
SUBMISSION = "LMS Quiz Submission"
OPEN_ENDED = "Open Ended"
REVIEW_MEDIA_HOURS = 1


def is_staff() -> bool:
	return bool(PRIVILEGED_ROLES & set(frappe.get_roles()))


def graded_in_a_batch(quiz: str | None) -> bool:
	"""Whether a batch lists the quiz among its assessments; else it acts as upstream's."""
	return bool(quiz) and bool(
		frappe.db.exists(
			"LMS Assessment",
			{"parenttype": "LMS Batch", "assessment_type": QUIZ, "assessment_name": quiz},
		)
	)


def apply(data: dict, name: str | None = None) -> None:
	"""apply_batch_window's hook for a quiz: a learner's payload says "Show answers" off,
	so their page checks nothing live and gets no explanations. Staff keep the setting.
	A quiz no batch lists keeps it too, as upstream, save on an open-ended quiz, whose
	"Show answers" upstream turns off when it is saved."""
	if "show_answers" not in data or is_staff():
		return
	if graded_in_a_batch(name):
		data["show_answers"] = 0
	elif data["show_answers"]:
		from lms.lms.submission_batch import needs_grading

		data["show_answers"] = 0 if needs_grading(SUBMISSION, name) else data["show_answers"]


def checks_live(quiz: str) -> bool:
	"""check_answer's gate: staff, and as upstream anyone on a "Show answers" quiz no batch
	lists."""
	if is_staff():
		return True
	data = {"show_answers": frappe.db.get_value(QUIZ, quiz, "show_answers")}
	apply(data, quiz)
	return bool(data["show_answers"])


def attempt_opens_answers(quiz: str, user: str | None = None) -> bool:
	"""can_view_quiz_answers's spent-attempt rule: as upstream for a quiz no batch lists
	(an attempt of the user's opens its explanations); never for a graded quiz."""
	if graded_in_a_batch(quiz):
		return False
	return bool(frappe.db.exists(SUBMISSION, {"quiz": quiz, "member": user or frappe.session.user}))


def review_media_open(quiz: str, user: str | None = None) -> bool:
	"""Whether `user`'s review of `quiz` is on screen, so its explanations' images may be
	served: their latest submission used their last attempt at a quiz with "Show answers"
	on, in a batch that isn't frozen, less than REVIEW_MEDIA_HOURS ago."""
	from lms.lms.submission_batch import batch_filter, is_frozen

	user = user or frappe.session.user
	settings = frappe.db.get_value(QUIZ, quiz, ["show_answers", "max_attempts"], as_dict=True)
	if not settings or not settings.show_answers or not settings.max_attempts or not graded_in_a_batch(quiz):
		return False
	last = frappe.get_all(
		SUBMISSION,
		filters={"quiz": quiz, "member": user},
		fields=["batch", "creation"],
		order_by="creation desc",
		limit=1,
	)
	if not last or is_frozen(last[0].batch):
		return False
	if add_to_date(get_datetime(last[0].creation), hours=REVIEW_MEDIA_HOURS) < now_datetime():
		return False
	used = frappe.db.count(SUBMISSION, {"quiz": quiz, "member": user} | batch_filter(last[0].batch))
	return used >= settings.max_attempts


def review_after(submission) -> list[dict] | None:
	"""The review submit_quiz returns with `submission`, when it used the learner's last
	attempt at a quiz with "Show answers" on; None otherwise."""
	from lms.lms.submission_batch import batch_filter

	quiz = frappe.db.get_value(QUIZ, submission.quiz, ["show_answers", "max_attempts"], as_dict=True)
	if not quiz or not quiz.show_answers or not quiz.max_attempts or not graded_in_a_batch(submission.quiz):
		return None
	used = frappe.db.count(
		SUBMISSION,
		{"quiz": submission.quiz, "member": submission.member} | batch_filter(submission.get("batch")),
	)
	if used < quiz.max_attempts:
		return None
	marked = not any(row.question_type == OPEN_ENDED for row in submission.result)
	return [_reviewed(row, marked) for row in submission.result]


def _reviewed(row, marked: bool) -> dict:
	"""One question of the attempt: what was asked, the learner's answer, whether it was
	right and its marks (when the attempt's marks are final), and the answer key with
	the explanations."""
	from lms.lms.doctype.lms_question.lms_question import (
		QUESTION_CORRECTNESS_FIELDS,
		QUESTION_EXPLANATION_FIELDS,
		QUESTION_OPTION_FIELDS,
		QUESTION_POSSIBILITY_FIELDS,
	)
	from lms.lms.utils import _rewrite_question_private_media

	question = frappe.db.get_value(
		"LMS Question",
		row.question_name,
		[
			"question",
			"type",
			*QUESTION_OPTION_FIELDS,
			*QUESTION_CORRECTNESS_FIELDS,
			*QUESTION_EXPLANATION_FIELDS,
			*QUESTION_POSSIBILITY_FIELDS,
		],
		as_dict=True,
	)
	question = _rewrite_question_private_media(question or frappe._dict())
	kind = row.question_type or question.type
	answered = bool((row.answer or "").strip())
	out = {
		"question": question.question or row.question,
		"type": kind,
		"answer": row.answer,
		"is_correct": None if kind == OPEN_ENDED or not answered else bool(row.is_correct),
		"marks": row.marks if marked else None,
		"marks_out_of": row.marks_out_of,
	}
	if kind == "Choices":
		# process_results stores the picks joined by ", "
		picks = {part.strip() for part in (row.answer or "").split(", ")}
		options = [
			(question.get(f"option_{i}"), question.get(f"is_correct_{i}"), question.get(f"explanation_{i}"))
			for i in range(1, 11)
		]
		out["options"] = [
			{
				"text": text,
				"correct": bool(correct),
				"chosen": text.strip() in picks or text == row.answer,
				"explanation": explanation,
			}
			for text, correct, explanation in options
			if text
		]
	elif kind == "User Input":
		out["accepted"] = [question.get(f) for f in QUESTION_POSSIBILITY_FIELDS if question.get(f)]
	return out
