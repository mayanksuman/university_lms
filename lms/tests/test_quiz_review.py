import base64
import json
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms.batch_assessment import save_batch_assessment_setting
from lms.lms.doctype.course_lesson import course_lesson
from lms.lms.doctype.lms_question.lms_question import serve_question_resource
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import check_answer, start_quiz_attempt
from lms.tests.test_batch_assessment import BatchAssessmentCase
from lms.tests.test_helpers import submit_quiz_attempt

QUIZ, SUBMISSION = "LMS Quiz", "LMS Quiz Submission"
EXPLANATION = "Two and two make four."
PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


class TestQuizReview(BatchAssessmentCase):
	"""lms/lms/quizzes/review.py. `quiz` is graded: the batch lists it. `practice` is only in a lesson."""

	def setUp(self):
		super().setUp()
		self.question = self._question(
			"What is 2+2?",
			type="Choices",
			option_1="Three",
			option_2="Four",
			is_correct_2=1,
			explanation_2=EXPLANATION,
		)
		self.quiz = self._quiz(self.question)
		self.practice = self._quiz(self.question)
		self._create_enrollment(self.student, self.course)
		self._place_in_lesson(self.course, QUIZ, self.practice)
		self.batch = self.batch_of(self.student, doctype=QUIZ, name=self.quiz)

	def _question(self, text, **values):
		question = frappe.get_doc({"doctype": "LMS Question", "question": text, **values}).insert()
		question.set("authors", [{"author": self.instructor}])
		return question.save().name

	def _quiz(self, *questions, **values):
		settings = {"passing_percentage": 50, "show_answers": 1, "max_attempts": 2, **values}
		title = f"Quiz {frappe.generate_hash(length=6)}"
		rows = [{"question": question, "marks": 5} for question in questions]
		return frappe.get_doc({"doctype": QUIZ, "title": title, "questions": rows, **settings}).insert().name

	def submit(self, *answer, quiz=None, question=None):
		frappe.set_user(self.student)
		results = [{"question_name": question or self.question, "answer": answer or ["Three"]}]
		try:
			return submit_quiz_attempt(quiz or self.quiz, json.dumps(results))
		finally:
			frappe.set_user("Administrator")

	def check(self, quiz):
		frappe.set_user(self.student)
		try:
			start_quiz_attempt(quiz)
			return check_answer(quiz, self.question, ["Four"])
		finally:
			frappe.set_user("Administrator")

	def shows_answers(self, user, quiz):
		frappe.set_user(user)
		try:
			return bool(get_quiz_with_questions(quiz)["quiz"]["show_answers"])
		finally:
			frappe.set_user("Administrator")

	def test_marks_only_while_attempts_remain(self):
		result = self.submit("Three")
		self.assertIsNone(result["review"])
		self.assertEqual(result["answers"], [])
		self.assertEqual((result["correct"], result["wrong"]), (0, 1))

	def test_the_last_attempt_returns_its_review(self):
		self.submit("Four")
		result = self.submit("Three")
		self.assertEqual(result["answers"], [])
		(row,) = result["review"]
		self.assertEqual((row["answer"], row["is_correct"], row["marks"]), ("Three", False, 0))
		three, four = row["options"]
		self.assertEqual((three["chosen"], three["correct"]), (True, False))
		self.assertEqual((four["chosen"], four["correct"]), (False, True))
		self.assertEqual(four["explanation"], EXPLANATION)

	def test_an_earlier_batchs_attempts_do_not_open_the_review(self):
		self.submit()
		self.submit()
		later = self.batch_of(self.student, doctype=QUIZ, name=self.quiz)
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_to_date(None, days=-1))
		frappe.db.set_value("LMS Batch", later, "start_date", add_to_date(None, days=0))
		with patch("lms.lms.submission_batch._named_in_request", lambda: later):
			self.assertIsNone(self.submit()["review"])
			self.assertTrue(self.submit()["review"])

	def test_several_picks_and_options_that_hold_commas(self):
		question = self._question(
			"Which sum to four?",
			type="Choices",
			multiple=1,
			option_1="1, 3",
			is_correct_1=1,
			option_2="2, 2",
			is_correct_2=1,
			option_3="5",
		)
		quiz = self._quiz(question, max_attempts=1)
		self.batch_of(self.student, doctype=QUIZ, name=quiz)
		(row,) = self.submit("1, 3", "2, 2", quiz=quiz, question=question)["review"]
		self.assertEqual([option["chosen"] for option in row["options"]], [True, True, False])

	def test_a_typed_answer_shows_the_accepted_ones(self):
		question = self._question("Capital of France?", type="User Input", possibility_1="Paris")
		quiz = self._quiz(question, max_attempts=1)
		self.batch_of(self.student, doctype=QUIZ, name=quiz)
		(row,) = self.submit("", quiz=quiz, question=question)["review"]
		self.assertEqual((row["is_correct"], row["accepted"]), (None, ["Paris"]))

	def test_no_review_without_show_answers_or_an_attempt_limit(self):
		for values in ({"show_answers": 0}, {"max_attempts": 0}):
			quiz = self._quiz(self.question, **{"max_attempts": 1, **values})
			self.batch_of(self.student, doctype=QUIZ, name=quiz)
			self.assertIsNone(self.submit(quiz=quiz)["review"])

	def test_an_open_ended_quizs_review_has_no_marks(self):
		essay = self._question("Explain addition.", type="Open Ended")
		quiz = self._quiz(essay, max_attempts=1)
		self.assertEqual(frappe.db.get_value(QUIZ, quiz, "show_answers"), 1)  # kept on save
		self.batch_of(self.student, doctype=QUIZ, name=quiz)
		self.assertFalse(self.shows_answers(self.instructor, quiz))  # nothing to check live
		(row,) = self.submit("<p>Counting on.</p>", quiz=quiz, question=essay)["review"]
		self.assertEqual((row["is_correct"], row["marks"]), (None, None))
		self.assertIn("Counting on.", row["answer"])

	def test_a_learner_checks_nothing_live_and_staff_see_the_setting(self):
		self.assertFalse(self.shows_answers(self.student, self.quiz))
		self.assertTrue(self.shows_answers("Administrator", self.quiz))
		self.assertRaises(frappe.PermissionError, self.check, self.quiz)

	def test_a_practice_quiz_acts_as_upstreams(self):
		self.assertTrue(self.shows_answers(self.student, self.practice))
		self.assertTrue(self.check(self.practice)["result"])
		for _ in range(2):
			result = self.submit("Four", quiz=self.practice)
			self.assertTrue(result["answers"])
			self.assertIsNone(result["review"])

	def test_an_explanations_image_loads_only_with_the_review(self):
		frappe.db.set_value(QUIZ, self.practice, "show_answers", 0)
		frappe.clear_document_cache(QUIZ, self.practice)
		frappe.set_user(self.instructor)
		image = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"worked_{frappe.generate_hash(length=6)}.png",
				"is_private": 1,
				"content": PNG + frappe.generate_hash().encode(),
			}
		).insert()
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Question", self.question, "explanation_2", f'<img src="{image.file_url}">')

		def served():
			frappe.set_user(self.student)
			try:
				with patch.object(course_lesson, "_serve_private_file", return_value="bytes"):
					serve_question_resource(image.file_url)
				return True
			except frappe.PermissionError:
				return False
			finally:
				frappe.set_user("Administrator")

		self.assertFalse(served())
		self.submit("Four")
		self.assertFalse(served())
		review = self.submit("Three")["review"]
		self.assertIn("serve_question_resource", review[0]["options"][1]["explanation"])
		self.assertTrue(served())
		# A timed attempt may end with the schedule: its review still shows.
		save_batch_assessment_setting(
			self.batch, QUIZ, self.quiz, schedule_end=add_to_date(now_datetime(), minutes=-1)
		)
		self.assertTrue(served())
		two_hours_ago = add_to_date(now_datetime(), hours=-2)
		frappe.db.set_value(SUBMISSION, {"quiz": self.quiz}, "creation", two_hours_ago)
		self.assertFalse(served())
