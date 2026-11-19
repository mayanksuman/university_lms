"""Who last marked a quiz submission, and when (spec-quiz-evaluation.md)."""

import json

import frappe

from lms.lms.doctype.lms_quiz.lms_quiz import submit_quiz
from lms.lms.quiz_evaluation import mark_quiz_submission
from lms.lms.test_helpers import BaseTestUtils

SUBMISSION = "LMS Quiz Submission"


class TestQuizEvaluation(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.learner = user("qe.learner@example.com", "Qe", "Learner", ["LMS Student"]).name
		cls.ta = user("qe.ta@example.com", "Tara", "Assistant", ["Batch Evaluator"]).name
		cls.instructor = user("qe.instructor@example.com", "Ines", "Instructor", ["Course Creator"]).name
		cls.outsider = user("qe.outsider@example.com", "Otto", "Outsider", ["Batch Evaluator"]).name
		course = cls._create_course(title="Quiz Evaluation Course", instructor=cls.instructor).name

		question = frappe.new_doc("LMS Question")
		question.update({"question": "Explain marking.", "type": "Open Ended"})
		question.save()
		cls.question = question.name

		quiz = frappe.new_doc("LMS Quiz")
		quiz.update({"title": "Quiz Evaluation Quiz", "passing_percentage": 50, "total_marks": 5})
		quiz.append("questions", {"question": question.name, "marks": 5})
		# Authors may review its submissions.
		for author in (cls.ta, cls.instructor):
			quiz.append("authors", {"author": author})
		quiz.save()
		cls.quiz = quiz.name
		cls._place_in_lesson(course, "LMS Quiz", cls.quiz)
		cls._create_enrollment(cls.learner, course)

	def setUp(self):
		super().setUp()
		frappe.set_user(self.learner)
		results = [{"question_name": self.question, "answer": ["Because."], "marks": 0, "marks_out_of": 5}]
		self.name = submit_quiz(self.quiz, json.dumps(results))["submission"]

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _row(self):
		return frappe.get_doc(SUBMISSION, self.name).result[0].name

	def _mark(self, user, marks):
		row = self._row()
		frappe.set_user(user)
		return mark_quiz_submission(self.name, {row: marks})

	def _stored(self):
		return frappe.db.get_value(
			SUBMISSION, self.name, ["evaluator", "evaluator_name", "evaluated_on"], as_dict=True
		)

	def test_a_learners_submit_records_no_evaluator(self):
		stored = self._stored()
		self.assertIsNone(stored.evaluator)
		self.assertIsNone(stored.evaluated_on)

	def test_the_latest_marker_is_recorded(self):
		self._mark(self.ta, 3)
		stored = self._stored()
		self.assertEqual((stored.evaluator, stored.evaluator_name), (self.ta, "Tara Assistant"))
		self.assertIsNotNone(stored.evaluated_on)
		self._mark(self.instructor, 4)
		self.assertEqual(self._stored().evaluator, self.instructor)

	def test_a_first_marking_of_zero_is_recorded(self):
		# Every mark starts at 0: marking an answer worth nothing still marks the submission.
		self._mark(self.ta, 0)
		stored = self._stored()
		self.assertEqual(stored.evaluator, self.ta)
		self.assertIsNotNone(stored.evaluated_on)
		before = stored
		self._mark(self.instructor, 0)  # marking it 0 again changes nothing
		self.assertEqual(self._stored(), before)

	def test_a_save_with_no_new_marks_changes_nothing(self):
		self._mark(self.ta, 3)
		before = self._stored()
		self._mark(self.instructor, 3)
		self._mark(self.instructor, 3.001)  # rounds to the stored 3.00
		self.assertEqual(self._stored(), before)

	def test_a_clients_values_are_ignored(self):
		self._mark(self.ta, 3)
		before = self._stored()
		frappe.set_user("Administrator")  # only a System Manager may write the document directly
		doc = frappe.get_doc(SUBMISSION, self.name)
		doc.update({"evaluator": self.learner, "evaluator_name": "Someone", "evaluated_on": "2020-01-01"})
		doc.save()
		self.assertEqual(self._stored(), before)

	def test_marking_sets_the_score(self):
		self.assertEqual(self._mark(self.ta, 4)["score"], 4)

	def test_only_reviewers_mark_and_only_open_ended_marks_change(self):
		for user in (self.learner, self.outsider):
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				self._mark(user, 3)
		with self.assertRaises(frappe.ValidationError):
			self._mark(self.ta, -1)
		frappe.set_user(self.ta)
		with self.assertRaises(frappe.ValidationError):
			mark_quiz_submission(self.name, {"no-such-row": 3})
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Quiz Result", self._row(), "question_type", "Choices")
		with self.assertRaises(frappe.ValidationError):
			self._mark(self.ta, 3)
