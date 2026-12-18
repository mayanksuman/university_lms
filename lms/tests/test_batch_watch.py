from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime

from lms.lms import batch_watch
from lms.lms.dashboard import batch as dashboard
from lms.tests.batch_assessment_helpers import set_batch_assessment
from lms.tests.test_gradebook import GradebookTestCase


class TestBatchWatch(GradebookTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			"LMS Batch",
			self.batch,
			{
				"weekly_report": 1,
				"nudge_students_at_risk": 0,
				"minimum_attendance": 50,
				# The class fixture's batch is reused across runs: keep it running today.
				"start_date": add_days(now_datetime(), -1).date(),
				"end_date": add_days(now_datetime(), 10).date(),
			},
		)

	def close_assignment(self):
		frappe.db.set_value(
			"LMS Assignment",
			self.assignment.name,
			{
				"enable_scheduling": 1,
				"schedule_start": add_days(now_datetime(), -5),
				"schedule_end": add_days(now_datetime(), -1),
			},
		)

	def kinds(self, member):
		return {sign["kind"] for sign in batch_watch.risk_signs(self.batch).get(member, [])}

	def test_missed_work_counts_only_closed_assessments(self):
		self.submit_assignment(self.student, "Pass", 8)
		self.assertNotIn("missed", self.kinds(self.student2))
		self.close_assignment()
		self.assertIn("missed", self.kinds(self.student2))
		self.assertNotIn("missed", self.kinds(self.student))

	def test_falling_scores(self):
		def run(*percents):
			return batch_watch.falling([(i, p) for i, p in enumerate(percents)])

		self.assertEqual(run(95, 90, 75, 60), [90, 75, 60])
		self.assertIsNone(run(90, 75, 80))  # a recovery
		self.assertIsNone(run(80, 75, 70))  # a slide under FALLING_DROP points
		self.assertIsNone(run(90, 60))  # too few

	def test_falling_scores_mix_quizzes_assignments_and_exercises(self):
		self.submit_assignment(self.student, "Pass", 9)  # 90%
		frappe.db.set_value("LMS Programming Exercise", self.exercise.name, "max_marks", 10)
		exercise = self._create_programming_exercise_submission(self.student)
		frappe.db.set_value(exercise.doctype, exercise.name, {"status": "Passed", "obtained_marks": 7})
		self.submit_quiz(self.student, marks=(5, 0, 0))  # 33%
		scores = batch_watch.graded_scores(batch_watch._assessments(self.batch), [self.student])
		self.assertEqual(len(scores[self.student]), 3)

	def test_one_sign_is_at_risk_but_nudges_need_two(self):
		self.close_assignment()
		with patch.object(batch_watch, "inactive_learners", return_value=set()):
			watch = batch_watch.batch_watch(self.batch)
		row = next(s for s in watch["students"] if s["member"] == self.student2)
		self.assertEqual([sign["kind"] for sign in row["signs"]], ["missed"])
		self.assertFalse(row["nudge"])
		with patch.object(batch_watch, "inactive_learners", return_value={self.student2}):
			watch = batch_watch.batch_watch(self.batch)
		row = next(s for s in watch["students"] if s["member"] == self.student2)
		self.assertTrue(row["nudge"])
		# Most signs first.
		self.assertEqual(watch["students"][0]["member"], self.student2)

	def test_the_dashboard_uses_the_same_rule(self):
		self.submit_assignment(self.student, "Pass", 8)
		self.close_assignment()
		context = dashboard._batch_dashboard_context(self.batch, check_access=False)
		query, fields, enrollment = dashboard._batch_students_query(context, "at_risk", None)
		at_risk = {row.member for row in query.select(*fields).run(as_dict=True)}
		self.assertEqual(at_risk, set(batch_watch.risk_signs(self.batch)))
		self.assertIn(self.student2, at_risk)
		self.assertNotIn(self.student, at_risk)

	def test_backlog_names_the_grader(self):
		self.submit_assignment(self.student, "Not Graded")
		self.submit_assignment(self.student2, "Not Graded")
		set_batch_assessment(self.batch, self.assignment.name, evaluators=[self.ta, self.instructor])
		backlog = batch_watch.batch_watch(self.batch)["backlog"]
		self.assertEqual(len(backlog), 1)
		self.assertEqual(backlog[0]["ungraded"], 2)
		self.assertEqual(backlog[0]["evaluators"], [self.ta, self.instructor])
		html = batch_watch.report_html("Gradebook Batch", {"students": [], "backlog": backlog})
		# One team with one count: how they share it is theirs.
		self.assertIn("Tara Assist, Gina Teach (2)", html)

	def test_report_goes_to_instructors_and_nudges_only_when_on(self):
		self.close_assignment()
		with (
			patch.object(batch_watch, "inactive_learners", return_value={self.student2}),
			patch.object(batch_watch, "running_batches") as running,
			patch.object(frappe, "sendmail") as send,
		):
			running.return_value = [frappe._dict(name=self.batch, title="Gradebook Batch", nudge_students_at_risk=0)]
			batch_watch.send_weekly_reports()
			self.assertEqual(send.call_count, 1)
			self.assertEqual(send.call_args.kwargs["recipients"], [self.instructor])
			self.assertEqual(send.call_args.kwargs["subject"], "Weekly report: Gradebook Batch")
			self.assertIn("Waiting to be graded", send.call_args.kwargs["message"])
			send.reset_mock()
			running.return_value[0].nudge_students_at_risk = 1
			batch_watch.send_weekly_reports()
			recipients = [call.kwargs["recipients"] for call in send.call_args_list]
			self.assertIn([self.student2], recipients)
			self.assertNotIn([self.student], recipients)

	def test_one_email_per_instructor_covers_all_their_batches(self):
		watch = {"students": [], "backlog": [{"assessment": "A1", "evaluator_name": "Tara", "ungraded": 3}]}
		batches = [
			frappe._dict(name="b-alpha", title="Alpha Batch", nudge_students_at_risk=0),
			frappe._dict(name="b-beta", title="Beta Batch", nudge_students_at_risk=0),
		]
		staff = {"b-alpha": ["teach@example.com", "co@example.com"], "b-beta": ["teach@example.com"]}
		with (
			patch.object(batch_watch, "running_batches", return_value=batches),
			patch.object(batch_watch, "batch_watch", return_value=watch),
			patch.object(batch_watch, "_instructors", side_effect=staff.get),
			patch.object(frappe, "sendmail") as send,
		):
			batch_watch.send_weekly_reports()
		mails = {call.kwargs["recipients"][0]: call.kwargs for call in send.call_args_list}
		self.assertEqual(send.call_count, 2)  # not one per batch and instructor (3)
		self.assertEqual(mails["teach@example.com"]["subject"], "Weekly report: your 2 batches")
		both = mails["teach@example.com"]["message"]
		self.assertLess(both.index("<h2>Alpha Batch</h2>"), both.index("<h2>Beta Batch</h2>"))
		self.assertIn("Beta Batch: 0 at risk, 3 to grade", both)
		self.assertEqual(mails["co@example.com"]["subject"], "Weekly report: Alpha Batch")
		self.assertNotIn("Beta Batch", mails["co@example.com"]["message"])

	def test_only_running_batches_with_the_report_on(self):
		self.assertIn(self.batch, [b.name for b in batch_watch.running_batches()])
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(now_datetime(), -1).date())
		self.assertNotIn(self.batch, [b.name for b in batch_watch.running_batches()])  # ended yesterday
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(now_datetime(), 10).date())
		frappe.db.set_value("LMS Batch", self.batch, "weekly_report", 0)
		self.assertNotIn(self.batch, [b.name for b in batch_watch.running_batches()])

	def test_a_frozen_batch_gets_no_report(self):
		if not frappe.db.exists("LMS Batch Grading", self.batch):
			frappe.get_doc({"doctype": "LMS Batch Grading", "batch": self.batch}).insert(ignore_permissions=True)
		frappe.db.set_value("LMS Batch Grading", self.batch, "frozen", 1)
		try:
			self.assertNotIn(self.batch, [b.name for b in batch_watch.running_batches()])
		finally:
			frappe.db.set_value("LMS Batch Grading", self.batch, "frozen", 0)

	def test_staff_only_preview(self):
		frappe.set_user(self.student)
		try:
			with self.assertRaises(frappe.PermissionError):
				batch_watch.get_batch_watch(self.batch)
		finally:
			frappe.set_user("Administrator")
