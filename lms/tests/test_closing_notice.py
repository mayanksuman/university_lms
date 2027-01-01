from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from lms.lms.closing_notice import send_closing_notices
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.tests.test_batch_assessment import ASSIGNMENT, DAY, HOUR, QUIZ, BatchAssessmentCase


class TestClosingNotice(BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("LMS Batch", {"name": ["!=", self.batch]}, "end_date", "2020-01-01")
		self._create_batch_enrollment(self.other_student, self.batch)
		self.close = (now_datetime() + 30 * DAY).replace(microsecond=0)

	def run_at(self, now):
		"""The emails, and who was notified of what."""
		frappe.db.delete("Notification Log")
		with patch.object(frappe, "sendmail") as sendmail:
			send_closing_notices(now)
		logs = frappe.get_all("Notification Log", ["for_user", "subject", "email_content"])
		return [call.kwargs for call in sendmail.call_args_list], logs

	def told(self, now):
		return sorted(log.for_user for log in self.run_at(now)[1])

	def test_who_has_not_submitted_is_told_once(self):
		frappe.set_user(self.student)
		save_own_submission(self.assignment, "Done")
		frappe.set_user("Administrator")
		self.set(schedule_start=self.close - 7 * DAY, schedule_end=self.close)
		self.assertEqual(self.told(self.close - 3 * DAY), [])
		[email], [log] = self.run_at(self.close - DAY)
		self.assertEqual(log.for_user, self.other_student)
		self.assertIn("closes on", log.subject)
		self.assertIn("Open from", log.email_content)
		self.assertEqual(email["recipients"], frappe.db.get_value("User", self.other_student, "email"))
		html = frappe.render_template("lms/templates/emails/closing_notice.html", email["args"])
		self.assertIn(frappe.db.get_value(ASSIGNMENT, self.assignment, "title"), html)
		self.assertEqual(self.told(self.close - HOUR), [])

	def test_a_close_moved_later_is_told_again(self):
		self.set(schedule_end=self.close)
		self.assertEqual(len(self.told(self.close - DAY)), 2)
		self.set(schedule_end=self.close + 3 * DAY)
		self.assertEqual(self.told(self.close - HOUR), [])
		self.assertEqual(len(self.told(self.close + 2 * DAY)), 2)

	def test_the_assessments_own_close_counts_and_one_email_lists_all(self):
		own = {"enable_scheduling": 1, "schedule_start": self.close - 9 * HOUR, "schedule_end": self.close}
		frappe.db.set_value(ASSIGNMENT, self.assignment, own)  # not open yet at the run
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {self.batch}").name
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.append("assessment", {"assessment_type": QUIZ, "assessment_name": quiz})
		batch.save()
		self.set(doctype=QUIZ, name=quiz, schedule_end=self.close + HOUR)
		emails, logs = self.run_at(self.close - DAY)
		self.assertEqual((len(emails), len(logs)), (2, 4))
		self.assertIn("2 assessments close", emails[0]["subject"])
		self.assertEqual(self.told(self.close - DAY), [])

	def test_nothing_without_a_coming_close_in_a_running_batch(self):
		self.assertEqual(self.told(self.close - DAY), [])  # no close at all
		self.set(schedule_end=self.close)
		self.assertEqual(self.told(self.close + HOUR), [])
		for values in ({"frozen": 1}, {"frozen": 0, "end_date": (self.close - 2 * DAY).date()}):
			frappe.db.set_value("LMS Batch", self.batch, values)
			with self.subTest(**values):
				self.assertEqual(self.told(self.close - DAY), [])
