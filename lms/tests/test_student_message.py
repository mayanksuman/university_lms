"""A batch dashboard's student sheet: a TA messages a student but cannot remove them
(lms/lms/student_message.py, LMS Batch Enrollment's delete rule)."""

from unittest.mock import patch

import frappe

from lms.lms.dashboard.batch import send_batch_reminder
from lms.lms.student_message import send_student_message
from lms.lms.test_helpers import BaseTestUtils


class TestStudentMessage(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("sm.instructor@example.com", "Ina", "Teach", ["Course Creator"]).name
		cls.ta = user("sm.ta@example.com", "Tom", "Assist", ["Batch Evaluator"]).name
		cls.outsider = user("sm.outsider@example.com", "Oz", "Out", ["Batch Evaluator"]).name
		cls.student = user("sm.student@example.com", "Sia", "Learner", ["LMS Student"]).name
		cls._create_evaluator(cls.ta)
		course = cls._create_course("SM Course", instructor=cls.instructor).name
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title="SM Batch", evaluator=cls.ta
		).name
		cls.enrollment = cls._create_batch_enrollment(cls.student, cls.batch).name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _send(self, user, subject="Hello", message="Line one\n<b>two</b>"):
		frappe.set_user(user)
		with patch("frappe.sendmail") as sendmail:
			result = send_student_message(self.batch, self.enrollment, subject, message)
		return result, sendmail.call_args.kwargs

	def test_staff_message_a_student_as_often_as_they_like(self):
		for user in (self.ta, self.instructor, self.ta):  # no daily limit
			result, mail = self._send(user)
			self.assertEqual(result["sent_to"], "Sia Learner")
		self.assertEqual((mail["recipients"], mail["subject"], mail["now"]), (self.student, "Hello", True))
		self.assertEqual(mail["reply_to"], self.ta)  # replies go to the staff member who wrote
		# Plain text: escaped, line breaks kept, the sender after it.
		self.assertEqual(
			mail["message"], "Line one<br>&lt;b&gt;two&lt;/b&gt;<br><br>Message sent by Tom Assist"
		)

	def test_the_student_is_notified_in_the_app_too(self):
		self._send(self.ta, subject="Your progress", message="Please <i>meet</i> me")
		frappe.set_user("Administrator")
		note = frappe.get_all(
			"Notification Log",
			{"for_user": self.student, "document_type": "LMS Batch", "document_name": self.batch},
			["subject", "email_content", "from_user", "type"],
			order_by="creation desc",
			limit=1,
		)[0]
		self.assertEqual(note.subject, "Message from Tom Assist: Your progress")
		self.assertEqual(note.email_content, "Please &lt;i&gt;meet&lt;/i&gt; me")  # plain text
		self.assertEqual((note.from_user, note.type), (self.ta, "Alert"))

	def test_replies_to_a_progress_reminder_go_to_its_sender(self):
		frappe.cache.delete(
			frappe.cache.make_key(f"lms:progress_reminder:LMS Batch Enrollment:{self.enrollment}")
		)
		frappe.set_user(self.ta)
		with patch("frappe.sendmail") as sendmail:
			send_batch_reminder(self.batch, self.enrollment)
		self.assertEqual(sendmail.call_args.kwargs["reply_to"], self.ta)

	def test_others_cannot_message_and_a_message_needs_both_parts(self):
		for user in (self.outsider, self.student):
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				self._send(user)
		with self.assertRaises(frappe.ValidationError):
			self._send(self.ta, subject="  ")

	def test_a_ta_cannot_remove_a_student_and_an_instructor_can(self):
		doc = frappe.get_doc("LMS Batch Enrollment", self.enrollment)
		self.assertFalse(frappe.has_permission("LMS Batch Enrollment", "delete", doc=doc, user=self.ta))
		self.assertTrue(
			frappe.has_permission("LMS Batch Enrollment", "delete", doc=doc, user=self.instructor)
		)
		frappe.set_user(self.ta)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("LMS Batch Enrollment", self.enrollment)
