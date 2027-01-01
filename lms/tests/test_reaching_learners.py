from unittest.mock import patch

import frappe
from frappe.utils import get_email_address, parse_addr

from lms.lms.batches.announcements import get_announcements, send_batch_announcement
from lms.lms.dashboard.batch import send_batch_reminder
from lms.lms.discussions.notify import notify_participants
from lms.lms.discussions.threads import create_topic, post_reply
from lms.lms.student_message import send_student_message
from lms.tests import test_batch_assessment as batches

OUTGOING = "frappe.core.doctype.communication.mixins.CommunicationEmailMixin.get_outgoing_email_account"


class TestReachingLearners(batches.BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		frappe.db.delete("Notification Log", {"document_name": self.batch})
		self.enrollment = frappe.db.get_value(
			"LMS Batch Enrollment", {"batch": self.batch, "member": self.student}
		)
		self.everyone = {self.instructor, self.ta, *self._learners()}

	def _learners(self):
		return frappe.get_all("LMS Batch Enrollment", {"batch": self.batch}, pluck="member")

	def _notes(self, **filters):
		return frappe.get_all(
			"Notification Log",
			{"document_name": self.batch, **filters},
			["name", "for_user", "subject", "email_content", "from_user"],
			order_by="creation desc",
		)

	def _announce(self, account=None, **kwargs):
		frappe.set_user(self.instructor)
		with patch(OUTGOING, return_value=account), patch("frappe.sendmail") as sendmail:
			send_batch_announcement(self.batch, "Exam moved", "Body", **kwargs)
		frappe.set_user(self.student)
		self.assertEqual([row.subject for row in get_announcements(self.batch)], ["Exam moved"])
		frappe.set_user("Administrator")
		self.assertEqual({note.for_user for note in self._notes()}, self.everyone)
		return sendmail

	def test_an_announcement_is_kept_and_notified_without_an_email_account(self):
		self._announce().assert_not_called()

	def test_an_announcement_can_stay_in_the_app(self):
		account = frappe.new_doc("Email Account")
		self._announce(account, send_email=False).assert_not_called()

	def test_an_announcement_is_mailed_to_the_batch_and_its_staff(self):
		mail = self._announce(frappe.new_doc("Email Account")).call_args.kwargs
		sent = {parse_addr(address)[1] for address in [*mail["bcc"], *mail["recipients"]]}
		self.assertEqual(sent, {get_email_address(user) for user in self.everyone})
		self.assertEqual(mail["reply_to"], get_email_address(self.instructor))

	def test_a_busy_discussion_keeps_one_unread_notification(self):
		frappe.set_user(self.instructor)
		topic = create_topic("LMS Batch", self.batch, "Week 1", "<p>one</p>")
		second, third = (post_reply(topic, f"<p>{text}</p>") for text in ("two", "three"))
		first = frappe.db.get_value("Discussion Reply", {"topic": topic, "reply": ["like", "%one%"]})
		frappe.db.delete("Notification Log", {"document_name": self.batch})
		notify_participants(first)
		notify_participants(second)
		[note] = self._notes(for_user=self.student)
		self.assertIn("two", note.email_content)
		self.assertFalse(self._notes(for_user=self.instructor))
		frappe.db.set_value("Notification Log", note.name, "read", 1)
		notify_participants(third)
		self.assertEqual(len(self._notes(for_user=self.student)), 2)

	def test_staff_message_a_student(self):
		for user in (self.instructor, self.ta):
			frappe.set_user(user)
			with patch("frappe.sendmail") as sendmail:
				send_student_message(self.batch, self.enrollment, "Hello", "Line one\n<b>two</b>")
			mail = sendmail.call_args.kwargs
			self.assertEqual(mail["recipients"], get_email_address(self.student))
			self.assertEqual(mail["reply_to"], get_email_address(user))
			self.assertTrue(mail["message"].startswith("Line one<br>&lt;b&gt;two&lt;/b&gt;<br>"))
			self.assertEqual(self._notes(for_user=self.student)[0].from_user, user)
			with self.assertRaises(frappe.ValidationError):
				send_student_message(self.batch, self.enrollment, " ", "x")
		for user in (self.other_ta, self.other_student):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				send_student_message(self.batch, self.enrollment, "Hello", "x")

	def test_replies_to_a_reminder_go_to_its_sender(self):
		frappe.cache.delete(
			frappe.cache.make_key(f"lms:progress_reminder:LMS Batch Enrollment:{self.enrollment}")
		)
		frappe.set_user(self.ta)
		with patch("frappe.sendmail") as sendmail:
			send_batch_reminder(self.batch, self.enrollment)
		self.assertEqual(sendmail.call_args.kwargs["reply_to"], get_email_address(self.ta))
