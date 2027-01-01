import json

import frappe

from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import grade_quiz_submission
from lms.lms.quizzes.marks import format_marks
from lms.tests.test_helpers import submit_quiz_attempt
from lms.tests.test_quiz import QuizTestCase


class TestQuizMarks(QuizTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		question = {"doctype": "LMS Question", "question": "Which are prime?", "type": "Choices"}
		for index, (option, is_correct) in enumerate((("2", 1), ("3", 1), ("4", 0), ("5", 1)), 1):
			question |= {f"option_{index}": option, f"is_correct_{index}": is_correct}
		cls.primes = frappe.get_doc(question).insert().name

	def quiz_worth(self, marks, question=None, **values):
		quiz = frappe.get_doc("LMS Quiz", self.new_quiz([question or self.primes], **values))
		quiz.questions[0].marks = marks
		quiz.save()
		return quiz

	def score(self, quiz, *answer):
		frappe.set_user(self.student)
		results = json.dumps([{"question_name": self.primes, "answer": list(answer)}])
		return submit_quiz_attempt(quiz.name, results)["score"]

	def test_only_right_options_earn_their_share_and_a_wrong_one_earns_nothing(self):
		quiz = self.quiz_worth(5, enable_negative_marking=1, marks_to_cut=0.5)
		self.assertEqual(self.score(quiz, "2", "3", "5"), 5)
		self.assertEqual(self.score(quiz, "2", "3"), 3.33)
		self.assertEqual(self.score(quiz, "2", "3", "4"), 0)
		frappe.set_user("Administrator")
		marks = frappe.get_all("LMS Quiz Result", {"question_name": self.primes}, pluck="marks")
		self.assertIn(-0.5, marks)

	def test_marks_keep_two_decimals_through_grading(self):
		question = frappe.get_doc(
			{"doctype": "LMS Question", "question": "Explain", "type": "Open Ended"}
		).insert()
		quiz = self.quiz_worth(2.5, question.name)
		self.assertEqual(quiz.total_marks, 2.5)
		frappe.set_user(self.student)
		results = json.dumps([{"question_name": question.name, "answer": ["Because"]}])
		submission = submit_quiz_attempt(quiz.name, results)["submission"]
		frappe.set_user(self.instructor)
		row = frappe.db.get_value("LMS Quiz Result", {"parent": submission})
		self.assertFalse(frappe.db.get_value("LMS Quiz Submission", submission, "evaluator"))
		graded = grade_quiz_submission(submission, {row: 0})
		self.assertEqual(graded["evaluator_name"], frappe.utils.get_fullname(self.instructor))
		self.assertTrue(graded["evaluated_on"])
		self.assertEqual(grade_quiz_submission(submission, {row: 1.25})["score"], 1.25)
		with self.assertRaises(frappe.ValidationError):
			grade_quiz_submission(submission, {row: 2.51})
		self.assertEqual([format_marks(n) for n in (3.0, 2.5, 0.67, 10)], ["3", "2.5", "0.67", "10"])

	def test_a_shuffled_quiz_shuffles_the_options_once_per_attempt(self):
		def order():
			return start_quiz_attempt(quiz)["questions_by_name"][self.primes].get("option_order")

		quiz = self.new_quiz([self.primes], shuffle_questions=1)
		frappe.set_user(self.student)
		first = order()
		self.assertEqual(sorted(first), list(range(1, 11)))
		self.assertEqual(order(), first)
		frappe.db.set_value("LMS Quiz", quiz, "shuffle_questions", 0)
		frappe.clear_document_cache("LMS Quiz", quiz)
		self.assertIsNone(order())
