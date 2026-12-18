from datetime import datetime, timedelta
from unittest.mock import patch

import frappe

from lms.lms.batch_assessment import QUIZ, ROW
from lms.lms.doctype.lms_quiz.lms_quiz import submit_quiz
from lms.lms.evaluation_reminders import send_evaluation_reminders
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.batch_assessment_helpers import batch_with, set_batch_assessment

T = datetime(2026, 1, 10, 9, 0)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def names(email) -> list[str]:
	"""The assessments an email reminds about: one, or a digest's."""
	args = email["args"]
	return args.get("assignment_names") or [args["assignment_name"]]


def item(email, name) -> dict:
	"""The email's part about assessment `name`: a one-reminder email's args, or the digest's item."""
	args = email["args"]
	return next(i for i in args["items"] if i["assignment_name"] == name) if "items" in args else args


class TestEvaluationReminders(BaseTestUtils):
	"""spec-evaluation-reminders.md: reminder 1 at T + 6 h fixes D a week later,
	reminder 2 at D - 1 day, then from D + 3 days every 3 days, to the batch's
	instructors too. Each batch using the assignment has its own (LMS Batch Assessment Setting)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.ta = user("er.ta@example.com", "Tara", "Assistant", ["Batch Evaluator"])
		cls.other_ta = user("er.other.ta@example.com", "Omar", "Assistant", ["Batch Evaluator"])
		cls.instructor = user("er.instructor@example.com", "Ines", "Instructor", ["Course Creator"])
		cls.students = [
			user(f"er.student{i}@example.com", "Student", str(i), ["LMS Student"]) for i in (1, 2, 3)
		]
		cls.assignment = cls._create_assignment(title="Reminder Assignment")
		members = [student.name for student in cls.students[:2]]
		cls.batch = batch_with(cls.assignment.name, members, "Reminder Batch", cls.instructor.name)
		# The same assignment in another batch, with a learner of its own.
		cls.other_batch = batch_with(
			cls.assignment.name, [cls.students[2].name], "Reminder Other Batch", cls.instructor.name
		)
		# Reminders go to active batches only: both run through the whole schedule around T.
		for batch in (cls.batch, cls.other_batch):
			frappe.db.set_value("LMS Batch", batch, {"start_date": (T - 60 * DAY).date(), "end_date": (T + 120 * DAY).date()})

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self._set(schedule_start=T - 10 * DAY, schedule_end=T, assigned_evaluator=self.ta.name)
		self.submissions = []
		for student in self.students[:2]:
			doc = frappe.new_doc("LMS Assignment Submission")
			doc.update({"assignment": self.assignment.name, "member": student.name, "answer": "answer"})
			self.submissions.append(doc.insert().name)

	def _set(self, **values):
		set_batch_assessment(self.batch, self.assignment.name, **values)

	def _run(self, at) -> list[dict]:
		"""Run the job at `at`; the emails it sent for this assignment."""
		with patch.object(frappe, "sendmail") as sendmail:
			send_evaluation_reminders(now=at)
		return [call.kwargs for call in sendmail.call_args_list if self.assignment.name in names(call.kwargs)]

	def _recipients(self, emails) -> list[str]:
		return sorted(email["recipients"] for email in emails)

	def _row(self):
		return frappe.db.get_value(
			ROW, {"batch": self.batch, "assessment_name": self.assignment.name}, "*", as_dict=True
		)

	def _first(self):
		"""Send reminder 1 at T + 6 h; return the deadline it fixed."""
		self.assertEqual(self._recipients(self._run(T + 6 * HOUR)), [self.ta.name])
		return self._row().deadline

	def test_a_batch_not_running_is_not_reminded(self):
		for start, end in ((T + DAY, T + 120 * DAY), (T - 60 * DAY, T - DAY)):  # not started; ended
			frappe.db.set_value("LMS Batch", self.batch, {"start_date": start.date(), "end_date": end.date()})
			self.assertEqual(self._recipients(self._run(T + 7 * HOUR)), [])
		frappe.db.set_value("LMS Batch", self.batch, {"start_date": (T - 60 * DAY).date(), "end_date": (T + 120 * DAY).date()})
		self.assertEqual(self._recipients(self._run(T + 7 * HOUR)), [self.ta.name])

	def test_a_frozen_batch_is_not_reminded(self):
		if not frappe.db.exists("LMS Batch Grading", self.batch):
			frappe.get_doc({"doctype": "LMS Batch Grading", "batch": self.batch}).insert(ignore_permissions=True)
		frappe.db.set_value("LMS Batch Grading", self.batch, "frozen", 1)
		try:
			self.assertEqual(self._recipients(self._run(T + 7 * HOUR)), [])
		finally:
			frappe.db.set_value("LMS Batch Grading", self.batch, "frozen", 0)

	def test_every_evaluator_of_a_team_is_reminded(self):
		self._set(evaluators=[self.ta.name, self.other_ta.name])
		emails = self._run(T + 6 * HOUR)
		self.assertEqual(self._recipients(emails), sorted([self.ta.email, self.other_ta.email]))
		# Each gets the whole list: how they share it is theirs.
		self.assertEqual({len(email["args"]["ungraded"]) for email in emails}, {2})

	def test_replies_go_to_the_batchs_editors(self):
		emails = self._run(T + 6 * HOUR)
		self.assertEqual({email["reply_to"] for email in emails}, {self.instructor.email})

	def test_reminder_one_comes_six_hours_after_close(self):
		self.assertEqual(self._run(T + 5 * HOUR), [])
		[email] = self._run(T + 6 * HOUR + timedelta(minutes=20))
		self.assertEqual(email["recipients"], self.ta.name)
		self.assertIn("reminder 1", email["subject"])
		self.assertIn("Reminder Assignment in Reminder Batch", email["subject"])
		self.assertEqual(len(email["args"]["ungraded"]), 2)
		self.assertIn(f"assignment-submission/{self.assignment.name}/", email["args"]["ungraded"][0]["url"])
		self.assertEqual(email["args"]["earlier"], "")
		row = self._row()
		self.assertEqual(row.deadline, T + 6 * HOUR + timedelta(minutes=20) + 7 * DAY)
		self.assertEqual(row.reminders_sent, 1)
		notifications = frappe.get_all(
			"Notification Log",
			filters={"document_name": self.assignment.name, "for_user": self.ta.name},
			fields=["subject", "link"],
		)
		self.assertEqual(len(notifications), 1)
		self.assertIn("reminder 1", notifications[0].subject)
		self.assertIn(f"assignments/submissions?assignment={self.assignment.name}", notifications[0].link)

	def test_the_full_schedule(self):
		deadline = self._first()
		everyone = sorted([self.ta.name, self.instructor.name])
		self.assertEqual(self._run(deadline - DAY - HOUR), [])
		[second] = self._run(deadline - DAY)
		self.assertEqual(second["recipients"], self.ta.name)
		self.assertIn("1 reminders were sent earlier", second["args"]["earlier"])
		self.assertEqual(self._run(deadline + 3 * DAY - HOUR), [])
		third = self._run(deadline + 3 * DAY)
		self.assertEqual(self._recipients(third), everyone)
		self.assertIn("reminder 3", third[0]["subject"])
		self.assertEqual(self._run(deadline + 6 * DAY - HOUR), [])
		fourth = self._run(deadline + 6 * DAY)
		self.assertEqual(self._recipients(fourth), everyone)
		self.assertIn("This is reminder 4; 3 reminders were sent earlier", fourth[0]["args"]["earlier"])
		self.assertEqual(self._row().reminders_sent, 4)

	def test_a_daily_run_moments_before_a_due_time_still_sends(self):
		# The deadline keeps the first run's exact time; the next day's run starts a little earlier.
		deadline = self._first()
		self.assertEqual(self._run(deadline - DAY - 31 * timedelta(minutes=1)), [])
		[second] = self._run(deadline - DAY - timedelta(seconds=1))
		self.assertIn("reminder 2", second["subject"])
		third = self._run(deadline + 3 * DAY - timedelta(microseconds=500))
		self.assertEqual(self._recipients(third), sorted([self.ta.name, self.instructor.name]))
		self.assertIn("reminder 3", third[0]["subject"])

	def test_reminders_stop_once_all_are_graded_and_a_clear_doesnt_restart_them(self):
		deadline = self._first()
		for name in self.submissions:
			frappe.db.set_value("LMS Assignment Submission", name, "status", "Pass")
		self.assertEqual(self._run(T + 2 * DAY), [])
		self.assertEqual(self._row().finished, 1)
		frappe.db.set_value("LMS Assignment Submission", self.submissions[0], "status", "Not Graded")
		self.assertEqual(self._run(deadline - DAY), [])
		self.assertEqual(self._run(deadline + 3 * DAY), [])

	def test_nothing_ungraded_at_the_first_check_sends_nothing(self):
		for name in self.submissions:
			frappe.db.set_value("LMS Assignment Submission", name, "status", "Fail")
		self.assertEqual(self._run(T + 6 * HOUR), [])
		self.assertEqual(self._row().finished, 1)

	def test_no_reminders_without_an_assigned_evaluator_or_a_close(self):
		self._set(assigned_evaluator=None)
		self.assertEqual(self._run(T + 6 * HOUR), [])
		self._set(assigned_evaluator=self.ta.name, schedule_end=None)
		self.assertEqual(self._run(T + 6 * HOUR), [])
		self.assertEqual((self._row().reminders_sent, self._row().finished), (0, 0))

	def test_reassigning_moves_the_reminders_and_clearing_stops_them(self):
		deadline = self._first()
		self._set(assigned_evaluator=self.other_ta.name)
		[second] = self._run(deadline - DAY)
		self.assertEqual(second["recipients"], self.other_ta.name)
		self.assertIn("reminder 2", second["subject"])
		self._set(assigned_evaluator=None)
		self.assertEqual(self._run(deadline + 3 * DAY), [])

	def test_moving_the_close_after_reminder_one_keeps_the_deadline(self):
		deadline = self._first()
		self._set(schedule_end=T + 3 * DAY)
		self.assertEqual(self._row().deadline, deadline)
		[second] = self._run(deadline - DAY)
		self.assertIn("reminder 2", second["subject"])

	def test_moving_the_close_before_reminder_one_moves_it(self):
		self._set(schedule_end=T + DAY)
		self.assertEqual(self._run(T + 6 * HOUR), [])
		self.assertEqual(len(self._run(T + DAY + 6 * HOUR)), 1)

	def test_nobody_is_reminded_twice(self):
		# The evaluator also teaches the batch.
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.append("instructors", {"instructor": self.ta.name})
		batch.save()
		deadline = self._first()
		self._run(deadline - DAY)
		third = self._recipients(self._run(deadline + 3 * DAY))
		self.assertEqual(third, sorted([self.ta.name, self.instructor.name]))
		notified = frappe.get_all(
			"Notification Log",
			filters={"document_name": self.assignment.name, "subject": ["like", "%reminder 3"]},
			pluck="for_user",
		)
		self.assertEqual(sorted(notified), third)

	def test_the_email_renders_the_list_and_the_deadline(self):
		deadline = self._first()
		[email] = self._run(deadline - DAY)
		html = frappe.render_template(f"templates/emails/{email['template']}.html", email["args"])
		self.assertIn("Student 1", html)
		self.assertIn(f"/assignment-submission/{self.assignment.name}/{self.submissions[0]}", html)
		self.assertIn(f"assignments/submissions?assignment={self.assignment.name}", html)
		self.assertIn(email["args"]["deadline"], html)
		self.assertIn("This is reminder 2", html)

	def test_each_batch_reminds_its_own_evaluator_of_its_own_learners(self):
		other = frappe.new_doc("LMS Assignment Submission")
		other.update(
			{"assignment": self.assignment.name, "member": self.students[2].name, "answer": "answer"}
		)
		other.insert()
		set_batch_assessment(
			self.other_batch,
			self.assignment.name,
			schedule_end=T + DAY,
			assigned_evaluator=self.other_ta.name,
		)
		[mine] = self._run(T + 6 * HOUR)
		self.assertEqual((mine["recipients"], len(mine["args"]["ungraded"])), (self.ta.name, 2))
		[theirs] = self._run(T + DAY + 6 * HOUR)
		self.assertEqual(theirs["recipients"], self.other_ta.name)
		self.assertEqual([row["name"] for row in theirs["args"]["ungraded"]], [other.name])
		self.assertIn("in Reminder Other Batch", theirs["subject"])

	def test_one_digest_per_evaluator_and_overdue_ones_go_to_every_batchs_instructors(self):
		other = frappe.new_doc("LMS Assignment Submission")
		other.update({"assignment": self.assignment.name, "member": self.students[2].name, "answer": "answer"})
		other.insert()
		set_batch_assessment(self.other_batch, self.assignment.name, schedule_end=T, assigned_evaluator=self.ta.name)
		second = self._create_user("er.instructor2@example.com", "Ivo", "Instructor", ["Course Creator"]).name
		batch = frappe.get_doc("LMS Batch", self.other_batch)
		batch.instructors = []
		batch.append("instructors", {"instructor": second})
		batch.save()
		[first] = self._run(T + 6 * HOUR)  # both batches' reminder 1, for the same TA
		self.assertEqual(first["recipients"], self.ta.name)
		self.assertEqual(first["template"], "evaluation_reminder_digest")
		self.assertEqual(first["subject"], "3 submissions of 2 assessments still to grade")
		self.assertEqual([len(i["ungraded"]) for i in first["args"]["items"]], [2, 1])
		html = frappe.render_template(f"templates/emails/{first['template']}.html", first["args"])
		self.assertIn("in Reminder Other Batch", html)
		deadline = self._row().deadline
		[second_reminder] = self._run(deadline - DAY)
		self.assertEqual(second_reminder["recipients"], self.ta.name)
		third = self._run(deadline + 3 * DAY)  # reminder 3 of both: their instructors get the same email
		self.assertEqual(self._recipients(third), sorted([self.ta.name, self.instructor.name, second]))
		self.assertEqual({email["subject"] for email in third}, {"3 submissions of 2 assessments still to grade"})
		self.assertEqual({tuple(names(email)) for email in third}, {(self.assignment.name, self.assignment.name)})

	def test_a_batch_that_drops_the_assignment_is_not_reminded(self):
		frappe.db.delete("LMS Assessment", {"parent": self.batch, "assessment_name": self.assignment.name})
		self.assertEqual(self._run(T + 6 * HOUR), [])

	def test_a_batch_without_times_counts_from_the_assignments_close(self):
		self._set(schedule_start=None, schedule_end=None)
		self.assertEqual(self._run(T + 6 * HOUR), [])
		frappe.db.set_value(
			"LMS Assignment",
			self.assignment.name,
			{"enable_scheduling": 1, "schedule_start": T - 3 * DAY, "schedule_end": T + DAY},
		)
		self.assertEqual(self._run(T + 6 * HOUR), [])
		self.assertEqual(len(self._run(T + DAY + 6 * HOUR)), 1)

	def test_an_open_ended_quiz_is_reminded_until_marked(self):
		question = frappe.new_doc("LMS Question")
		question.update({"question": "Explain it.", "type": "Open Ended"})
		question.save()
		quiz = frappe.new_doc("LMS Quiz")
		quiz.update({"title": "Reminder Open Quiz", "passing_percentage": 50})
		quiz.append("questions", {"question": question.name, "marks": 5})
		quiz.save()
		batch_with(quiz.name, [], "Reminder Batch", self.instructor.name, doctype=QUIZ)
		frappe.set_user(self.students[0].name)
		results = [{"question_name": question.name, "answer": ["Thus."], "marks": 0, "marks_out_of": 5}]
		submission = submit_quiz(quiz.name, frappe.as_json(results))["submission"]
		frappe.set_user("Administrator")
		set_batch_assessment(
			self.batch, quiz.name, doctype=QUIZ, schedule_end=T, assigned_evaluator=self.ta.name
		)
		with patch.object(frappe, "sendmail") as sendmail:
			send_evaluation_reminders(now=T + 6 * HOUR)
		# The quiz and the assignment are due for the same TA in the same run: one digest.
		[email] = [c.kwargs for c in sendmail.call_args_list if quiz.name in names(c.kwargs)]
		self.assertEqual(email["recipients"], self.ta.name)
		self.assertEqual(sorted(names(email)), sorted([quiz.name, self.assignment.name]))
		self.assertIn(f"/quiz-submission/{submission}", item(email, quiz.name)["ungraded"][0]["url"])
		self.assertIn(f"quiz-submissions/{quiz.name}", item(email, quiz.name)["list_url"])
		# Marked: the next check finds nothing pending and stops.
		frappe.db.set_value("LMS Quiz Submission", submission, "evaluator", self.ta.name)
		send_evaluation_reminders(now=T + DAY)
		row = frappe.db.get_value(ROW, {"batch": self.batch, "assessment_name": quiz.name}, "finished")
		self.assertEqual(row, 1)
