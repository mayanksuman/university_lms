from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms.batch_assessment import (
	QUIZ,
	SETTING,
	get_batch_assessment_settings,
	save_batch_assessment_setting,
)
from lms.lms.doctype.lms_assignment.lms_assignment import get_assignment
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import grade_quiz_submission
from lms.lms.evaluation_reminders import send_evaluation_reminders
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils, submit_quiz_attempt

ASSIGNMENT = "LMS Assignment"
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


class BatchAssessmentCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.ta = cls._user("Ta", Role.EVALUATOR)
		cls.other_ta = cls._user("Other Ta", Role.EVALUATOR)
		cls.student = cls._user("Student")
		cls.other_student = cls._user("Other Student")
		cls.course = cls._course_with_lessons(cls.instructor).name

	def setUp(self):
		super().setUp()
		self.assignment = self._create_assignment(f"Essay {frappe.generate_hash(length=6)}").name
		self.batch = self.batch_of(self.student)

	def batch_of(self, *students, doctype=ASSIGNMENT, name=None):
		batch = frappe.get_doc(
			"LMS Batch",
			self._create_batch(
				self.course, self.instructor, f"B {frappe.generate_hash(length=6)}", self.ta
			).name,
		)
		batch.append("assessment", {"assessment_type": doctype, "assessment_name": name or self.assignment})
		batch.end_date = add_to_date(None, days=60)
		batch.save()
		for student in students:
			self._create_batch_enrollment(student, batch.name)
		return batch.name

	def set(self, batch=None, doctype=ASSIGNMENT, name=None, **values):
		save_batch_assessment_setting(batch or self.batch, doctype, name or self.assignment, **values)

	def setting(self, batch=None):
		return frappe.get_doc(SETTING, {"batch": batch or self.batch})


class TestBatchAssessment(BatchAssessmentCase):
	def test_a_batch_window_replaces_the_assignments_own_for_its_learners_only(self):
		other = self.batch_of(self.other_student)
		self.set(schedule_end=now_datetime() - HOUR)
		frappe.set_user(self.student)
		self.assertEqual(get_assignment(self.assignment)["schedule_block_reason"], "ended")
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			save_own_submission(self.assignment, "Late")
		frappe.set_user(self.other_student)
		self.assertIsNone(get_assignment(self.assignment)["schedule_block_reason"])
		name = save_own_submission(self.assignment, "In time")
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", name, "batch"), other)
		frappe.set_user("Administrator")
		# Open in the batch, though the assignment's own schedule has ended.
		frappe.db.set_value(
			ASSIGNMENT,
			self.assignment,
			{
				"enable_scheduling": 1,
				"schedule_start": now_datetime() - DAY,
				"schedule_end": now_datetime() - HOUR,
			},
		)
		self.set(schedule_end=now_datetime() + HOUR)
		frappe.set_user(self.student)
		save_own_submission(self.assignment, "In time")
		frappe.set_user(self.other_student)
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			save_own_submission(self.assignment, "Changed late")

	def test_a_batch_window_holds_on_every_quiz_read_and_write(self):
		question = frappe.get_doc(
			{"doctype": "LMS Question", "question": "Explain", "type": "Open Ended"}
		).insert()
		quiz = frappe.get_doc(
			{
				"doctype": QUIZ,
				"title": f"Quiz {frappe.generate_hash(length=6)}",
				"passing_percentage": 50,
				"duration": "60",
				"questions": [{"question": question.name, "marks": 5}],
			}
		).insert()
		batch = self.batch_of(self.student, doctype=QUIZ, name=quiz.name)
		end = (now_datetime() + timedelta(minutes=10)).replace(microsecond=0)
		self.set(batch, QUIZ, quiz.name, schedule_end=end)
		frappe.set_user(self.student)
		self.assertLessEqual(start_quiz_attempt(quiz.name)["seconds_left"], 600)
		frappe.set_user("Administrator")
		self.set(batch, QUIZ, quiz.name, schedule_start=end)
		frappe.db.delete("LMS Quiz Attempt", {"quiz": quiz.name})
		frappe.set_user(self.student)
		self.assertEqual(get_quiz_with_questions(quiz.name)["quiz"]["questions"], [])
		with self.assertRaisesRegex(frappe.ValidationError, "opens on"):
			start_quiz_attempt(quiz.name)

	def test_instructors_set_everything_and_a_ta_moves_an_open_close(self):
		start, end = now_datetime() - DAY, now_datetime() + DAY
		frappe.set_user(self.instructor)
		with self.assertRaisesRegex(frappe.ValidationError, "people who can grade"):
			self.set(evaluators=[self.other_ta])
		with self.assertRaisesRegex(frappe.ValidationError, "close after"):
			self.set(schedule_start=end, schedule_end=start)
		with self.assertRaisesRegex(frappe.ValidationError, "not part of this batch"):
			self.set(name=self._create_assignment(f"Other {self.batch}").name)
		self.set(evaluators=[self.ta], schedule_start=start, schedule_end=end)
		frappe.set_user(self.ta)
		with self.assertRaisesRegex(frappe.ValidationError, "Choose when"):
			self.set()
		self.set(evaluators=[], schedule_start=end, schedule_end=end + DAY)
		setting = self.setting()
		self.assertEqual([row.evaluator for row in setting.evaluators], [self.ta])
		self.assertEqual((setting.schedule_start, setting.schedule_end), (start, end + DAY))
		[shown] = get_batch_assessment_settings(self.batch)["assessments"]
		self.assertEqual((shown["can_edit"], shown["can_edit_all"]), (True, False))
		frappe.db.set_value(SETTING, setting.name, "schedule_end", now_datetime() - HOUR)
		with self.assertRaisesRegex(frappe.PermissionError, "open assessment"):
			self.set(schedule_end=end)
		for user in (self.student, self.other_ta):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				self.set(schedule_end=end)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				get_batch_assessment_settings(self.batch)

	def test_a_quiz_marked_by_itself_takes_no_evaluator(self):
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {self.batch}").name
		batch = self.batch_of(self.student, doctype=QUIZ, name=quiz)
		with self.assertRaisesRegex(frappe.ValidationError, "marked automatically"):
			self.set(batch, QUIZ, quiz, evaluators=[self.ta])

	def test_deleting_the_batch_deletes_its_settings(self):
		self.set(evaluators=[self.ta])
		name = self.setting().name
		frappe.delete_doc("LMS Batch", self.batch)
		self.assertFalse(frappe.db.exists(SETTING, name))
		self.assertFalse(frappe.db.exists("LMS Batch Assessment Evaluator", {"parent": name}))


class TestEvaluationReminders(BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(SETTING, {"finished": 0}, "finished", 1)
		self.close = now_datetime() + HOUR
		self.set(evaluators=[self.ta], schedule_end=self.close)
		frappe.set_user(self.student)
		self.submission = save_own_submission(self.assignment, "Mine")
		frappe.set_user("Administrator")

	def run_at(self, moment):
		"""{email: its arguments} of the reminders sent at `moment`."""
		with patch.object(frappe, "sendmail") as sendmail:
			send_evaluation_reminders(moment)
		return {call.kwargs["recipients"]: call.kwargs for call in sendmail.call_args_list}

	def email(self, user):
		return frappe.db.get_value("User", user, "email")

	def test_the_full_schedule(self):
		ta, instructor = self.email(self.ta), self.email(self.instructor)
		self.assertEqual(self.run_at(self.close + 5 * HOUR), {})
		first = self.close + 6 * HOUR
		sent = self.run_at(first)
		self.assertEqual(list(sent), [ta])
		self.assertEqual(sent[ta]["reply_to"], instructor)
		html = frappe.render_template("templates/emails/evaluation_reminder.html", sent[ta]["args"])
		self.assertIn(f"assignment-submission/{self.assignment}/{self.submission}", html)
		deadline = self.setting().deadline
		self.assertEqual(deadline, first + 7 * DAY)
		# Each run a second early: the daily job drifts.
		early = timedelta(seconds=1)
		self.assertEqual(self.run_at(first + DAY), {})
		self.assertEqual(list(self.run_at(deadline - DAY - early)), [ta])
		self.assertEqual(self.run_at(deadline + 2 * DAY), {})
		for due in (deadline + 3 * DAY, deadline + 6 * DAY):
			self.assertEqual(set(self.run_at(due - early)), {ta, instructor})
		notified = {"document_name": self.assignment, "for_user": self.ta}
		self.assertEqual(frappe.db.count("Notification Log", notified), 4)

	def test_reminders_stop_for_good_once_everything_is_marked(self):
		self.run_at(self.close + 6 * HOUR)
		frappe.db.set_value("LMS Assignment Submission", self.submission, "status", "Pass")
		self.assertEqual(self.run_at(self.close + DAY), {})
		frappe.db.set_value("LMS Assignment Submission", self.submission, "status", "Not Graded")
		self.assertEqual(self.run_at(self.close + 20 * DAY), {})

	def test_one_mail_covers_every_batch_of_an_evaluator_and_only_running_ones(self):
		other = self.batch_of(self.other_student)
		self.set(other, evaluators=[self.ta], schedule_end=self.close)
		frappe.set_user(self.other_student)
		theirs = save_own_submission(self.assignment, "Theirs")
		frappe.set_user("Administrator")
		[mail] = self.run_at(self.close + 6 * HOUR).values()
		listed = [[row.name for row in reminder.submissions] for reminder in mail["args"]["reminders"]]
		self.assertCountEqual(listed, [[self.submission], [theirs]])
		frappe.db.set_value("LMS Batch", self.batch, "end_date", self.close.date())
		[mail] = self.run_at(self.close + 7 * DAY).values()
		self.assertEqual([reminder.batch for reminder in mail["args"]["reminders"]], [other])

	def test_a_quiz_marked_zero_counts_as_marked(self):
		question = frappe.get_doc(
			{"doctype": "LMS Question", "question": "Explain", "type": "Open Ended"}
		).insert()
		quiz = frappe.get_doc(
			{
				"doctype": QUIZ,
				"title": f"Quiz {frappe.generate_hash(length=6)}",
				"passing_percentage": 50,
				"questions": [{"question": question.name, "marks": 5}],
			}
		).insert()
		frappe.db.delete(SETTING)
		batch = self.batch_of(self.student, doctype=QUIZ, name=quiz.name)
		self.set(batch, QUIZ, quiz.name, evaluators=[self.ta], schedule_end=self.close)
		frappe.set_user(self.student)
		answers = frappe.as_json([{"question_name": question.name, "answer": ["Because"]}])
		submission = submit_quiz_attempt(quiz.name, answers)["submission"]
		frappe.set_user("Administrator")
		self.assertEqual(len(self.run_at(self.close + 6 * HOUR)), 1)
		frappe.set_user(self.ta)
		grade_quiz_submission(submission, {frappe.db.get_value("LMS Quiz Result", {"parent": submission}): 0})
		frappe.set_user("Administrator")
		self.run_at(self.close + DAY)
		self.assertEqual(self.setting(batch).finished, 1)
