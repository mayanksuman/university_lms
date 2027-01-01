import frappe
from frappe.utils import get_fullname, now_datetime

from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_submission,
	grade_submission,
	save_own_submission,
)
from lms.lms.grading_lock import get_grading_lock
from lms.lms.people import GRADER, add_missing_rows
from lms.lms.roles import Role
from lms.tests.test_batch_assessment import HOUR, BatchAssessmentCase


class TestGradingLock(BatchAssessmentCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# An instructor grades only as an LMS Evaluator too.
		frappe.get_doc("User", cls.instructor).add_roles(Role.EVALUATOR)

	def setUp(self):
		super().setUp()
		add_missing_rows("LMS Batch", self.batch, [(self.other_ta, GRADER)])
		frappe.set_user(self.student)
		self.submission = save_own_submission(self.assignment, "Mine")

	def grade(self, user, status="Pass", comments=None):
		frappe.set_user(user)
		grade_submission(self.submission, status, comments)
		frappe.set_user("Administrator")

	def evaluator(self):
		return frappe.db.get_value("LMS Assignment Submission", self.submission, "evaluator")

	def test_only_the_grader_or_an_instructor_changes_a_grade(self):
		self.grade(self.ta)
		frappe.set_user(self.student)
		shown = get_submission(self.submission)
		self.assertEqual(shown["evaluator_name"], get_fullname(self.ta))
		self.assertTrue(shown["evaluated_on"])
		for status, comments in (("Fail", None), ("Not Graded", None), ("Pass", "Nice")):
			with self.subTest(status=status), self.assertRaisesRegex(frappe.PermissionError, "graded by"):
				self.grade(self.other_ta, status, comments)
		lock = get_grading_lock(self.submission)
		self.assertEqual((lock["locked"], lock["graded_by"]), (True, get_fullname(self.ta)))
		self.grade(self.ta, "Fail")
		self.grade(self.instructor, "Pass", "Better than that")
		self.assertEqual(self.evaluator(), self.ta)
		self.grade(self.instructor, "Not Graded")
		self.grade(self.other_ta)
		self.assertEqual(self.evaluator(), self.other_ta)

	def test_an_instructors_grade_is_open_while_the_batch_has_evaluators(self):
		self.grade(self.instructor)
		with self.assertRaises(frappe.PermissionError):
			self.grade(self.ta, "Fail")
		frappe.set_user("Administrator")
		self.set(evaluators=[self.other_ta])
		self.grade(self.ta, "Fail")
		self.grade(self.instructor, "Not Graded")
		self.grade(self.ta)
		with self.assertRaises(frappe.PermissionError):
			self.grade(self.other_ta, "Fail")

	def test_no_grade_before_submissions_close_but_comments_are_fine(self):
		frappe.set_user("Administrator")
		self.set(schedule_end=now_datetime() + HOUR)
		for user in (self.ta, self.instructor, "Administrator"):
			with self.subTest(user=user), self.assertRaisesRegex(frappe.ValidationError, "Grading opens"):
				self.grade(user)
		self.grade(self.ta, "Not Graded", "Mind the second part.")
		frappe.set_user(self.student)
		save_own_submission(self.assignment, "Mine, with the second part")
		frappe.set_user("Administrator")
		self.set(schedule_end=now_datetime() - HOUR)
		self.grade(self.other_ta)
		self.assertEqual(self.evaluator(), self.other_ta)

	def test_a_grade_from_before_the_lock_is_open(self):
		frappe.db.set_value(
			"LMS Assignment Submission", self.submission, {"status": "Pass", "evaluator": None}
		)
		self.grade(self.other_ta, "Fail")
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", self.submission, "status"), "Fail")
