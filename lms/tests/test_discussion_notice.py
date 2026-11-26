from unittest.mock import patch

import frappe

from lms.lms.test_helpers import BaseTestUtils


class TestDiscussionNotice(BaseTestUtils):
	"""Replies in a batch discussion keep one unread notification per reader."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		country_patch = patch("lms.lms.utils.get_country_code", return_value=None)
		country_patch.start()
		cls.addClassCleanup(country_patch.stop)
		user = cls._create_user
		cls.instructor = user("dn.instructor@example.com", "Dina", "Teach", ["Course Creator"]).name
		cls.students = [user(f"dn.student{i}@example.com", "Dev", f"Learner{i}", ["LMS Student"]).name for i in (1, 2)]
		course = cls._create_course("Discussion Notice Course", instructor=cls.instructor).name
		cls._create_evaluator(cls.instructor)
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title="Discussion Notice Batch", evaluator=cls.instructor
		).name
		for student in cls.students:
			cls._create_batch_enrollment(student, cls.batch)
		cls.topic = (
			frappe.get_doc(
				{
					"doctype": "Discussion Topic",
					"title": "Week 1",
					"reference_doctype": "LMS Batch",
					"reference_docname": cls.batch,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _reply(self, user, text):
		frappe.set_user(user)
		try:
			frappe.get_doc({"doctype": "Discussion Reply", "topic": self.topic, "reply": f"<p>{text}</p>"}).insert()
		finally:
			frappe.set_user("Administrator")

	def _notes(self, user, **filters):
		return frappe.get_all(
			"Notification Log",
			{"for_user": user, "document_type": "LMS Batch", "document_name": self.batch, **filters},
			["name", "subject", "email_content", "read", "from_user"],
			order_by="creation desc",
		)

	def test_many_replies_leave_one_unread_notification_with_the_latest(self):
		for n in range(1, 6):
			self._reply(self.instructor, f"Reply {n}")
		for student in self.students:
			[note] = self._notes(student)
			self.assertIn("New comment in batch Discussion Notice Batch", note.subject)
			self.assertIn("Reply 5", note.email_content)
			self.assertEqual((note.read, note.from_user), (0, self.instructor))

	def test_once_read_the_next_reply_starts_a_new_one(self):
		self._reply(self.instructor, "First")
		[note] = self._notes(self.students[0])
		frappe.db.set_value("Notification Log", note.name, "read", 1)
		self._reply(self.instructor, "Second")
		self.assertEqual(len(self._notes(self.students[0])), 2)
		[unread] = self._notes(self.students[0], read=0)
		self.assertIn("Second", unread.email_content)
		self.assertEqual(len(self._notes(self.students[1])), 1)  # never read: still one

	def test_the_writer_is_not_notified_of_their_own_reply(self):
		self._reply(self.students[0], "From a learner")
		self.assertEqual(self._notes(self.students[0]), [])
		self.assertEqual(len(self._notes(self.instructor)), 1)
		self.assertEqual(len(self._notes(self.students[1])), 1)
