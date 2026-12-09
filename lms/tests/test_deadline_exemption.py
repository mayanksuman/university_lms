from datetime import timedelta

import frappe
from frappe.utils import add_days, get_datetime, now_datetime

from lms.lms import deadline_exemption as de
from lms.lms.batch_assessment import window_for
from lms.tests.batch_assessment_helpers import set_batch_assessment
from lms.tests.test_gradebook import GradebookTestCase

QUIZ, ASSIGNMENT = "LMS Quiz", "LMS Assignment"


class TestDeadlineExemption(GradebookTestCase):
	def setUp(self):
		super().setUp()
		ended = now_datetime() - timedelta(hours=1)
		for doctype, name in ((ASSIGNMENT, self.assignment.name), (QUIZ, self.quiz.name)):
			set_batch_assessment(
				self.batch, name, doctype=doctype, schedule_start=add_days(ended, -7), schedule_end=ended
			)

	def tearDown(self):
		frappe.flags.schedule_now = None
		frappe.set_user("Administrator")
		super().tearDown()

	def grant(self, user, doctype=ASSIGNMENT, name=None, member=None):
		frappe.set_user(user)
		try:
			return de.grant_deadline_exemption(
				self.batch, member or self.student, doctype, name or self.assignment.name
			)
		finally:
			frappe.set_user("Administrator")

	def submit(self, member):
		frappe.set_user(member)
		try:
			doc = frappe.new_doc("LMS Assignment Submission")
			doc.update({"assignment": self.assignment.name, "member": member, "answer": "late"})
			return doc.insert()
		finally:
			frappe.set_user("Administrator")

	def test_a_reopened_assignment_takes_one_submission(self):
		with self.assertRaises(frappe.ValidationError):
			self.submit(self.student)
		state = self.grant(self.instructor)[f"assignment:{self.assignment.name}"]
		self.assertTrue(state["open_until"])
		self.assertFalse(state["can_grant"])
		doc = self.submit(self.student)
		# Its first submission closes it again: no more changes.
		self.assertIsNotNone(window_for(ASSIGNMENT, self.assignment.name, self.student))
		frappe.set_user(self.student)
		doc.answer = "changed"
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_it_is_only_for_the_student_it_was_given_to(self):
		self.grant(self.instructor)
		with self.assertRaises(frappe.ValidationError):
			self.submit(self.student2)

	def test_it_closes_after_thirty_minutes(self):
		self.grant(self.instructor)
		frappe.flags.schedule_now = now_datetime() + timedelta(minutes=31)
		self.assertIsNotNone(window_for(ASSIGNMENT, self.assignment.name, self.student))

	def test_who_may_give_it_and_when(self):
		with self.assertRaises(frappe.PermissionError):
			self.grant(self.ta)
		with self.assertRaises(frappe.PermissionError):
			self.grant(self.student)
		with self.assertRaisesRegex(frappe.ValidationError, "not in this batch"):
			self.grant(self.instructor, member=self.outsider)
		self.submit_assignment(self.student2)
		with self.assertRaisesRegex(frappe.ValidationError, "already submitted"):
			self.grant(self.instructor, member=self.student2)
		set_batch_assessment(self.batch, self.assignment.name, schedule_end=add_days(now_datetime(), 1))
		with self.assertRaisesRegex(frappe.ValidationError, "hasn't passed"):
			self.grant(self.instructor)

	def test_a_quiz_opened_in_time_runs_its_full_duration(self):
		frappe.db.set_value(QUIZ, self.quiz.name, "duration", "60")
		self.grant(self.instructor, QUIZ, self.quiz.name)
		granted = get_datetime(frappe.db.get_value(de.EXEMPTION, {"member": self.student}, "expires_on"))
		# Opened 25 minutes in, by the student: it may be submitted until 30 + 60 + 2 minutes.
		frappe.flags.schedule_now = granted - timedelta(minutes=5)
		frappe.set_user(self.student)
		self.assertIsNone(window_for(QUIZ, self.quiz.name, self.student))
		frappe.flags.schedule_now = granted + timedelta(minutes=61)
		self.assertIsNone(window_for(QUIZ, self.quiz.name, self.student))
		frappe.flags.schedule_now = granted + timedelta(minutes=63)
		self.assertIsNotNone(window_for(QUIZ, self.quiz.name, self.student))

	def test_a_quiz_not_opened_in_time_stays_closed(self):
		frappe.db.set_value(QUIZ, self.quiz.name, "duration", "60")
		self.grant(self.instructor, QUIZ, self.quiz.name)
		frappe.flags.schedule_now = now_datetime() + timedelta(minutes=31)
		frappe.set_user(self.student)
		self.assertIsNotNone(window_for(QUIZ, self.quiz.name, self.student))

	def test_staff_looking_do_not_start_the_quiz(self):
		self.grant(self.instructor, QUIZ, self.quiz.name)
		frappe.set_user(self.instructor)
		de.get_deadline_exemptions(self.batch, self.student)
		self.assertIsNone(frappe.db.get_value(de.EXEMPTION, {"member": self.student}, "started_on"))
