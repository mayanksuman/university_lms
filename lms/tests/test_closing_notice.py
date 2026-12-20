from datetime import datetime, timedelta
from unittest.mock import patch

import frappe

from lms.lms.batch_assessment import ASSIGNMENT, EXERCISE
from lms.lms.closing_notice import NOTICE, send_closing_notices
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.batch_assessment_helpers import batch_with, set_batch_assessment

CLOSE = datetime(2026, 3, 20, 23, 59)
DAY = timedelta(days=1)


class TestClosingNotice(BaseTestUtils):
	"""Learners hear, once, that a graded assessment closes within two days."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("cn.instructor@example.com", "Cleo", "Teach", ["Course Creator"]).name
		cls.students = [
			user(f"cn.student{i}@example.com", "Cora", f"Learner{i}", ["LMS Student"]).name for i in (1, 2)
		]
		cls.assignment = cls._create_assignment(title="Closing Notice Assignment").name
		cls.exercise = cls._create_programming_exercise(title="Closing Notice Exercise").name
		cls.batch = batch_with(cls.assignment, cls.students, "Closing Notice Batch", cls.instructor)
		batch = frappe.get_doc("LMS Batch", cls.batch)
		batch.append("assessment", {"assessment_type": EXERCISE, "assessment_name": cls.exercise})
		batch.save()
		# Active through the whole test.
		frappe.db.set_value(
			"LMS Batch", cls.batch, {"start_date": (CLOSE - 30 * DAY).date(), "end_date": (CLOSE + 30 * DAY).date()}
		)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		frappe.db.set_value(ASSIGNMENT, self.assignment, "max_marks", 10)
		self._window(ASSIGNMENT, self.assignment, CLOSE - 7 * DAY, CLOSE)
		self._window(EXERCISE, self.exercise, None, None)  # no deadline unless a test gives one

	def _window(self, doctype, name, start, end):
		set_batch_assessment(self.batch, name, doctype=doctype, schedule_start=start, schedule_end=end)

	def _run(self, at):
		"""Run the job at `at`; (emails sent, this batch's new notifications)."""
		before = set(frappe.get_all("Notification Log", pluck="name"))
		with patch.object(frappe, "sendmail") as sendmail:
			send_closing_notices(now=at)
		notes = frappe.get_all(
			"Notification Log",
			{"name": ["not in", list(before) or [""]], "for_user": ["in", self.students]},
			["for_user", "subject", "link"],
		)
		return [call.kwargs for call in sendmail.call_args_list], notes

	def test_learners_who_havent_submitted_are_told_once(self):
		doc = frappe.new_doc("LMS Assignment Submission")
		doc.update({"assignment": self.assignment, "member": self.students[0], "answer": "done"})
		doc.insert()
		self.assertEqual(self._run(CLOSE - 3 * DAY), ([], []))  # more than two days away
		emails, notes = self._run(CLOSE - DAY)
		self.assertEqual([n.for_user for n in notes], [self.students[1]])  # not the one who submitted
		self.assertIn("Closing Notice Assignment in Closing Notice Batch closes on", notes[0].subject)
		self.assertIn(f"batches/{self.batch}#dashboard", notes[0].link)
		[email] = emails
		self.assertEqual(email["recipients"], "cn.student2@example.com")
		self.assertEqual(email["template"], "closing_notice")
		html = frappe.render_template("templates/emails/closing_notice.html", email["args"])
		self.assertIn("Closing Notice Assignment", html)
		self.assertIn("Open from", html)
		self.assertIn("Open from", frappe.db.get_value("Notification Log", {"for_user": self.students[1]}, "email_content"))
		self.assertEqual(self._run(CLOSE - DAY / 2), ([], []))  # the same close: not again
		self.assertEqual(frappe.db.count(NOTICE, {"batch": self.batch, "assessment_name": self.assignment}), 1)

	def test_a_close_moved_later_is_announced_again(self):
		self._run(CLOSE - DAY)
		self._window(ASSIGNMENT, self.assignment, CLOSE - 7 * DAY, CLOSE + 3 * DAY)
		self.assertEqual(self._run(CLOSE + DAY - timedelta(hours=1)), ([], []))  # 2 days and an hour away
		emails, notes = self._run(CLOSE + 2 * DAY)
		self.assertEqual(len(notes), 2)
		self.assertEqual(len(emails), 2)

	def test_one_email_per_learner_lists_everything_closing(self):
		self._window(EXERCISE, self.exercise, None, CLOSE + DAY / 2)  # a deadline and no opening time
		emails, notes = self._run(CLOSE - DAY)
		self.assertEqual(len(notes), 4)  # one per assessment and learner
		self.assertEqual(len(emails), 2)  # one per learner
		self.assertEqual({e["subject"] for e in emails}, {"2 assessments close in the next two days"})
		self.assertEqual(len(emails[0]["args"]["items"]), 2)
		html = frappe.render_template("templates/emails/closing_notice.html", emails[0]["args"])
		self.assertIn("Open from", html)  # the assignment
		self.assertIn("Open until", html)  # the exercise

	def test_ungraded_work_with_a_deadline_is_announced_too(self):
		frappe.db.set_value(ASSIGNMENT, self.assignment, "max_marks", 0)
		emails, notes = self._run(CLOSE - DAY)
		self.assertEqual(len(notes), 2)
		self.assertEqual(len(emails), 2)

	def test_a_short_window_is_announced_even_before_it_opens(self):
		# Opens at 10:00 and closes at 23:59 the same day: no midnight run finds it open.
		self._window(ASSIGNMENT, self.assignment, CLOSE - timedelta(hours=13, minutes=59), CLOSE)
		emails, notes = self._run(CLOSE - timedelta(hours=23, minutes=59))
		self.assertEqual(len(notes), 2)
		self.assertIn("Open from", frappe.render_template("templates/emails/closing_notice.html", emails[0]["args"]))

	def test_no_deadline_and_closed_windows_get_no_notice(self):
		self._window(ASSIGNMENT, self.assignment, CLOSE - 7 * DAY, None)
		self.assertEqual(self._run(CLOSE - DAY), ([], []))  # no deadline
		self.assertEqual(self._run(CLOSE + timedelta(minutes=1)), ([], []))  # already closed

	def test_a_batch_not_running_or_frozen_gets_no_notice(self):
		frappe.db.set_value("LMS Batch", self.batch, "end_date", (CLOSE - 2 * DAY).date())
		self.assertEqual(self._run(CLOSE - DAY), ([], []))
		frappe.db.set_value("LMS Batch", self.batch, "end_date", (CLOSE + 30 * DAY).date())
		if not frappe.db.exists("LMS Batch Grading", self.batch):
			frappe.get_doc({"doctype": "LMS Batch Grading", "batch": self.batch}).insert(ignore_permissions=True)
		frappe.db.set_value("LMS Batch Grading", self.batch, "frozen", 1)
		try:
			self.assertEqual(self._run(CLOSE - DAY), ([], []))
		finally:
			frappe.db.set_value("LMS Batch Grading", self.batch, "frozen", 0)
