import frappe
from frappe.utils import now_datetime

from lms.lms import result_release
from lms.tests.test_gradebook import GradebookTestCase


class TestResultRelease(GradebookTestCase):
	def held(self, user, doctype, name):
		frappe.set_user(user)
		try:
			return result_release.get_result_hold(assessment_type=doctype, assessment_name=name)["held"]
		finally:
			frappe.set_user("Administrator")

	def my_held(self, user, doctype):
		mine = self.call(user, "get_my_marks")
		return next(a for a in mine["assessments"] if a["type"] == doctype)["held"]

	def test_one_ungraded_assignment_holds_the_whole_batch(self):
		self.submit_assignment(self.student, "Pass", 8)
		other = self.submit_assignment(self.student2, "Not Graded")
		for user in (self.student, self.student2):
			self.assertTrue(self.held(user, "LMS Assignment", self.assignment.name))
			self.assertTrue(self.my_held(user, "LMS Assignment"))
		frappe.db.set_value(other.doctype, other.name, {"status": "Fail", "obtained_marks": 2})
		for user in (self.student, self.student2):
			self.assertFalse(self.held(user, "LMS Assignment", self.assignment.name))
			self.assertFalse(self.my_held(user, "LMS Assignment"))

	def test_students_who_did_not_submit_hold_nothing(self):
		self.submit_assignment(self.student, "Pass", 8)
		self.assertFalse(self.held(self.student, "LMS Assignment", self.assignment.name))

	def test_an_ungraded_assignment_is_never_held(self):
		frappe.db.set_value("LMS Assignment", self.assignment.name, "grade_assignment", 0)
		self.submit_assignment(self.student, "Not Graded")
		self.assertFalse(self.held(self.student, "LMS Assignment", self.assignment.name))

	def test_an_unmarked_open_ended_attempt_holds_the_quiz(self):
		self.submit_quiz(self.student2)
		name = self.submit_quiz(self.student).name
		row = frappe.get_all("LMS Quiz Result", {"parent": name}, pluck="name", limit=1)[0]
		frappe.db.set_value("LMS Quiz Result", row, "question_type", "Open Ended")
		self.assertTrue(self.held(self.student2, "LMS Quiz", self.quiz.name))
		frappe.db.set_value("LMS Quiz Submission", name, "evaluated_on", now_datetime())
		self.assertFalse(self.held(self.student2, "LMS Quiz", self.quiz.name))

	def test_an_exercise_without_a_result_holds_it(self):
		doc = self._create_programming_exercise_submission(self.student)
		frappe.db.set_value(doc.doctype, doc.name, "status", "")
		self.assertTrue(self.held(self.student2, "LMS Programming Exercise", self.exercise.name))

	def test_only_the_students_own_batch_counts(self):
		# An ungraded submission from someone outside the batch holds nothing in it.
		self.submit_assignment(self.student, "Pass", 8)
		self.submit_assignment(self.outsider, "Not Graded")
		self.assertFalse(self.held(self.student, "LMS Assignment", self.assignment.name))
		# The outsider is in no batch using it, so nothing holds theirs either.
		self.assertFalse(self.held(self.outsider, "LMS Assignment", self.assignment.name))

	def test_guests_are_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self.held("Guest", "LMS Assignment", self.assignment.name)


class TestHeldNotifications(GradebookTestCase):
	def grade(self, doc, marks=8):
		"""Grade as the instructor would, or withdraw the grade (marks=None)."""
		from lms.lms.grading import clear_evaluation, grade_submission

		frappe.set_user(self.instructor)
		try:
			if marks is None:
				clear_evaluation(doc.name)
			else:
				grade_submission(doc.name, marks)
		finally:
			frappe.set_user("Administrator")

	def told(self, member):
		return frappe.get_all(
			"Notification Log",
			{"for_user": member, "document_type": "LMS Assignment Submission"},
			pluck="subject",
		)

	def test_grades_are_announced_together_once_the_batch_is_graded(self):
		first = self.submit_assignment(self.student, "Not Graded")
		second = self.submit_assignment(self.student2, "Not Graded")
		self.grade(first)
		self.assertEqual(self.told(self.student), [])
		self.assertEqual(frappe.db.count(result_release.HELD), 1)
		self.grade(second, 2)
		self.assertEqual(len(self.told(self.student)), 1)
		self.assertEqual(len(self.told(self.student2)), 1)
		self.assertIn("has been graded", self.told(self.student)[0])
		self.assertEqual(frappe.db.count(result_release.HELD), 0)

	def test_students_who_did_not_submit_delay_nothing(self):
		self.grade(self.submit_assignment(self.student, "Not Graded"))
		self.assertEqual(len(self.told(self.student)), 1)

	def test_a_grade_withdrawn_before_it_was_announced_says_nothing(self):
		first = self.submit_assignment(self.student, "Not Graded")
		second = self.submit_assignment(self.student2, "Not Graded")
		self.grade(first)
		self.grade(first, None)
		self.assertEqual(frappe.db.count(result_release.HELD), 0)
		self.grade(second)
		self.assertEqual(self.told(self.student), [])
		# Graded again, it waits for nobody now and goes out.
		self.grade(first)
		self.assertEqual(len(self.told(self.student)), 1)

	def test_the_daily_sweep_releases_a_batch_freed_by_a_deletion(self):
		first = self.submit_assignment(self.student, "Not Graded")
		second = self.submit_assignment(self.student2, "Not Graded")
		self.grade(first)
		frappe.delete_doc(second.doctype, second.name, force=True)
		result_release.release_waiting()
		self.assertEqual(len(self.told(self.student)), 1)


class TestBatchHolds(GradebookTestCase):
	def holds(self, user):
		frappe.set_user(user)
		try:
			return result_release.get_my_result_holds(batch=self.batch)
		finally:
			frappe.set_user("Administrator")

	def test_a_learner_sees_which_of_their_batch_assessments_are_held(self):
		self.submit_assignment(self.student, "Pass", 8)
		self.submit_assignment(self.student2, "Not Graded")
		self.assertEqual(self.holds(self.student), [f"LMS Assignment::{self.assignment.name}"])

	def test_anyone_outside_the_batch_gets_nothing(self):
		self.submit_assignment(self.student2, "Not Graded")
		self.assertEqual(self.holds(self.outsider), [])
		self.assertEqual(self.holds(self.instructor), [])
