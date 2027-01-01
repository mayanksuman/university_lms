from unittest.mock import patch

import frappe
from frappe.utils import add_days, get_email_address, now_datetime

from lms.lms import batch_watch
from lms.lms.dashboard.batch import get_batch_students
from lms.lms.dashboard.batch_context import batch_dashboard_context
from lms.lms.dashboard.batch_student import get_batch_student_detail
from lms.tests import test_batch_assessment as batches
from lms.tests.test_offline_class import OfflineClassCase


class TestBatchWatch(OfflineClassCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("LMS Batch", self.batch, "start_date", add_days(now_datetime(), -1).date())

	def submit(self, user):
		frappe.set_user(user)
		name = batches.save_own_submission(self.assignment, "Mine")
		frappe.set_user("Administrator")
		return name

	def close(self):
		frappe.set_user("Administrator")
		self.set(schedule_end=now_datetime() - batches.HOUR)

	def signs(self, user):
		frappe.set_user("Administrator")
		found = batch_watch.risk_signs(batch_dashboard_context(self.batch)).get(user, [])
		return [sign["kind"] for sign in found]

	def test_missed_work_counts_once_the_window_closes(self):
		self.submit(self.student)
		self.assertEqual(self.signs(self.other_student), [])
		self.close()
		self.assertEqual(self.signs(self.other_student), ["missed"])
		self.assertEqual(self.signs(self.student), [])
		# The dashboard goes by the same rule.
		rows = get_batch_students(self.batch, stage="at_risk")["rows"]
		self.assertEqual([row["enrollment"] for row in rows], [self.enrollment[self.other_student]])
		detail = get_batch_student_detail(self.batch, self.enrollment[self.other_student])
		self.assertIn("Missed 1", detail["risk_signs"][0])

	def test_the_batch_sets_its_minimum_attendance(self):
		first, _second = self.offline("One"), self.offline("Two")
		self.tick(first, self.student)
		self.assertEqual(self.signs(self.student), [])  # 1 of 2, and the default is 50
		self.assertEqual(self.signs(self.other_student), ["attendance"])
		for minimum, expected in ((60, ["attendance"]), (0, [])):
			frappe.db.set_value("LMS Batch", self.batch, "minimum_attendance", minimum)
			self.assertEqual(self.signs(self.student), expected)

	def test_falling_scores(self):
		self.assertEqual(batch_watch.falling([95, 90, 75, 60]), [90, 75, 60])
		for scores in ([90, 75, 80], [80, 75, 70], [90, 60]):  # a recovery, a small slide, too few
			self.assertIsNone(batch_watch.falling(scores))

	def test_falling_scores_go_by_when_each_was_submitted(self):
		signs = {}
		marks = [(3, 60), (1, 90), (2, 75)]
		work = [
			(
				frappe._dict(type="LMS Quiz", name=str(day)),
				batch_watch.Marks(100, {"u": {"state": "graded", "obtained": percent, "maximum": 100}}),
			)
			for day, percent in marks
		]
		with patch.object(frappe, "get_all", side_effect=[[("u", day)] for day, _percent in marks]):
			batch_watch._add_falling(signs, self.batch, work)
		self.assertEqual(signs["u"], [{"kind": "falling", "scores": [90, 75, 60]}])

	def test_each_instructor_gets_one_report_and_a_nudge_needs_two_signs(self):
		self.submit(self.student)
		second = self.batch_of(self.other_student)
		frappe.db.set_value("LMS Batch", second, "start_date", add_days(now_datetime(), -1).date())
		self.close()
		self.set(evaluators=[self.ta], schedule_end=now_datetime() - batches.HOUR)
		self.offline()
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Batch", self.batch, "nudge_students_at_risk", 1)
		with patch("frappe.sendmail") as mail:
			batch_watch.send_weekly_reports()
		sent = {}
		for call in mail.call_args_list:
			sent.setdefault(call.kwargs["recipients"], []).append(call.kwargs)
		[report] = sent[get_email_address(self.instructor)]
		own = {batch["name"]: batch for batch in report["args"]["batches"]}
		self.assertLessEqual({self.batch, second}, set(own))
		self.assertEqual([row["waiting"] for row in own[self.batch]["to_grade"]], [1])
		html = frappe.render_template(f"lms/templates/emails/{report['template']}.html", report["args"])
		self.assertIn(frappe.utils.get_fullname(self.ta), html)
		# The other student missed the work and the class; the student only the class.
		[nudge] = sent[get_email_address(self.other_student)]
		self.assertEqual(len(nudge["args"]["signs"]), 2)
		self.assertNotIn(get_email_address(self.student), sent)

	def test_a_batch_can_turn_the_report_off(self):
		frappe.db.set_value("LMS Batch", self.batch, "weekly_report", 0)
		with patch.object(batch_watch, "batch_report", return_value={}) as report, patch("frappe.sendmail"):
			batch_watch.send_weekly_reports()
		self.assertNotIn(self.batch, [call.args[0] for call in report.call_args_list])
