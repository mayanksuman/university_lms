from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime

from lms.lms.deadline_exemption import get_exemptions, reopen_assessment
from lms.lms.doctype.lms_assignment.lms_assignment import get_assignment
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.submission_batch import current_batch
from lms.tests.batch_assessment_helpers import set_batch_assessment
from lms.tests.test_batch_assessment import ASSIGNMENT, HOUR, QUIZ, BatchAssessmentCase
from lms.tests.test_group_work import SUBMISSION, GroupWorkCase
from lms.tests.test_helpers import submit_quiz_attempt

MINUTE = timedelta(minutes=1)


class TestDeadlineExemption(BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {self.batch}").name
		frappe.db.set_value(QUIZ, self.quiz, "duration", "60")
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.append("assessment", {"assessment_type": QUIZ, "assessment_name": self.quiz})
		batch.save()
		self._create_batch_enrollment(self.other_student, self.batch)
		for doctype, name in ((ASSIGNMENT, self.assignment), (QUIZ, self.quiz)):
			self.set(doctype=doctype, name=name, schedule_end=now_datetime() - HOUR)

	def enrollment(self, member):
		return frappe.db.get_value("LMS Batch Enrollment", {"batch": self.batch, "member": member})

	def key(self, kind="assignment"):
		return f"{kind}:{self.quiz if kind == 'quiz' else self.assignment}"

	def reopen(self, kind="assignment", member=None, user=None):
		frappe.set_user(user or self.instructor)
		reopen_assessment(self.batch, self.enrollment(member or self.student), self.key(kind))
		frappe.set_user(self.student)

	def later(self, minutes):
		"""Everything reads the clock through now_datetime or the schedule's own flag."""
		frappe.db.set_value(
			"LMS Batch Assessment Exemption",
			{"member": self.student},
			"open_until",
			now_datetime() + timedelta(minutes=30 - minutes),
		)

	def state(self, kind="assignment"):
		return get_exemptions(self.batch, self.enrollment(self.student))[self.key(kind)]

	def test_a_reopened_assignment_takes_one_submission(self):
		frappe.set_user(self.instructor)
		self.assertTrue(self.state()["can_reopen"])
		self.reopen()
		self.assertIsNone(get_assignment(self.assignment)["schedule_block_reason"])
		save_own_submission(self.assignment, "Late")
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			save_own_submission(self.assignment, "Later")
		frappe.set_user(self.instructor)
		self.assertEqual(self.state(), {"open_until": None, "can_reopen": False})

	def test_it_is_for_one_student_and_thirty_minutes(self):
		self.reopen()
		frappe.set_user(self.instructor)
		until = get_datetime(self.state()["open_until"])
		self.assertTrue(29 * MINUTE < until - now_datetime() <= 30 * MINUTE)
		frappe.set_user(self.other_student)
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			save_own_submission(self.assignment, "Late")
		self.later(31)
		frappe.set_user(self.student)
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			save_own_submission(self.assignment, "Late")
		self.reopen()  # and again, in the same row
		self.assertEqual(frappe.db.count("LMS Batch Assessment Exemption", {"member": self.student}), 1)
		save_own_submission(self.assignment, "Late")

	def test_who_may_give_it_and_when(self):
		for user in (self.ta, self.student):
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				self.reopen(user=user)
			frappe.set_user(user)
			self.assertEqual(get_exemptions(self.batch, self.enrollment(self.student)), {})
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.DoesNotExistError):
			reopen_assessment(self.batch, "someone-else", self.key())
		self.set(schedule_end=now_datetime() + HOUR)
		with self.assertRaisesRegex(frappe.ValidationError, "Only a closed assessment"):
			self.reopen()

	def test_a_quiz_started_in_time_runs_its_full_duration(self):
		self.reopen("quiz")
		self.assertGreater(start_quiz_attempt(self.quiz)["seconds_left"], 59 * 60)
		self.later(31)
		self.assertFalse(get_quiz_with_questions(self.quiz).get("schedule_block_reason"))
		self.assertTrue(start_quiz_attempt(self.quiz)["resumed"])
		submit_quiz_attempt(self.quiz, "[]")
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			start_quiz_attempt(self.quiz)

	def test_a_quiz_not_started_in_time_stays_closed(self):
		self.reopen("quiz")
		self.later(31)
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			start_quiz_attempt(self.quiz)

	def test_an_attempt_that_ran_out_before_gives_way_to_a_new_one(self):
		self.set(doctype=QUIZ, name=self.quiz, schedule_end=now_datetime() + HOUR)
		frappe.set_user(self.student)
		start_quiz_attempt(self.quiz)
		frappe.set_user("Administrator")
		ended = now_datetime() - HOUR
		frappe.db.set_value("LMS Quiz Attempt", {"quiz": self.quiz}, "deadline", ended)
		self.set(doctype=QUIZ, name=self.quiz, schedule_end=ended)
		self.reopen("quiz")
		self.assertFalse(start_quiz_attempt(self.quiz)["resumed"])

	def test_the_batch_it_is_reopened_in_is_the_one_they_take_it_in(self):
		later = self.batch_of(self.student)
		self.set(later, schedule_end=now_datetime() - HOUR)
		self.assertEqual(current_batch(ASSIGNMENT, self.assignment, self.student), later)
		self.reopen()
		self.assertEqual(current_batch(ASSIGNMENT, self.assignment, self.student), self.batch)


class TestGroupExemption(GroupWorkCase):
	def test_the_captains_reopens_the_groups_work(self):
		self.save_groups()
		set_batch_assessment(self.batch, self.assignment, schedule_end=now_datetime() - HOUR)
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			self.submit()
		enrollment = frappe.db.get_value("LMS Batch Enrollment", {"batch": self.batch, "member": self.sam})
		self.as_user(
			self.instructor, reopen_assessment, self.batch, enrollment, f"assignment:{self.assignment}"
		)
		self.submit()
		self.assertEqual(
			set(frappe.get_all(SUBMISSION, {"assignment": self.assignment}, pluck="member")),
			{self.sam, self.sia},
		)
