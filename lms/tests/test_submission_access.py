import os

import frappe
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.utils import add_days, nowdate

from lms.lms.submission_access import get_file_access
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.batch_assessment_helpers import batch_with
from lms.tests.test_assignment_attachment import pdf_bytes


class TestSubmissionFileAccess(BaseTestUtils):
	"""A learner's submitted file, of any type, closes to them when the batch they
	take the assignment in has ended. Staff keep it; outside a batch it stays open.
	Once the batch is frozen it is its instructors' only (frozen_view.py)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("access.student@example.com", "Access", "Student", ["LMS Student"])
		cls.self_paced = cls._create_user("access.solo@example.com", "Access", "Solo", ["LMS Student"])
		cls.moderator = cls._create_user("access.moderator@example.com", "Access", "Moderator", ["Moderator"])
		cls.ta = cls._create_user("access.ta@example.com", "Access", "Grader", ["Batch Evaluator"])
		cls.instructor = instructor = cls._create_user(
			"access.instructor@example.com", "Access", "Instructor", ["Course Creator"]
		)
		cls.assignment = cls._create_assignment(title="Submission Access Assignment")
		frappe.db.set_value("LMS Assignment", cls.assignment.name, "type", "PDF")
		course = cls._create_course(title="Submission Access Course", instructor=instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		for member in (cls.student.name, cls.self_paced.name):
			cls._create_enrollment(member, course.name)
		cls.batch = batch_with(
			cls.assignment.name,
			[cls.student.name],
			"Submission Access Batch",
			instructor.name,
			graders=[cls.ta.name],
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(nowdate(), 10))
		frappe.db.set_value("LMS Batch Grading", {"batch": self.batch}, "frozen", 0)
		super().tearDown()

	def _submit(self, member):
		frappe.set_user(member)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		file = frappe.get_doc(
			{"doctype": "File", "file_name": "answer.pdf", "is_private": 1, "content": pdf_bytes()}
		).insert(ignore_permissions=True)
		path = file.get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		doc = frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": self.assignment.name,
				"member": member,
				"assignment_attachment": file.file_url,
			}
		).insert()
		frappe.set_user("Administrator")
		file.reload()
		self.assertEqual(file.attached_to_name, doc.name)
		return doc, file

	def _end_batch(self):
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(nowdate(), -1))

	def _freeze_batch(self):
		if not frappe.db.exists("LMS Batch Grading", {"batch": self.batch}):
			frappe.get_doc({"doctype": "LMS Batch Grading", "batch": self.batch}).insert(ignore_permissions=True)
		frappe.db.set_value("LMS Batch Grading", {"batch": self.batch}, "frozen", 1)

	def _can_read(self, file, user):
		"""Through the permission check and as /private/files serves it: the learner
		owns the File, which Frappe's own check lets through before any hook."""
		by_permission = frappe.has_permission("File", "read", file, user=user)
		frappe.set_user(user)
		served = find_file_by_url(file.file_url) is not None
		frappe.set_user("Administrator")
		self.assertEqual(by_permission, served)
		return served

	def _closed(self, doc, user):
		frappe.set_user(user)
		return get_file_access(doc.name)["closed"]

	def test_the_learner_has_the_file_while_the_batch_runs(self):
		doc, file = self._submit(self.student.name)
		self.assertTrue(self._can_read(file, self.student.name))
		self.assertFalse(self._closed(doc, self.student.name))

	def test_it_closes_to_the_learner_when_the_batch_ends(self):
		doc, file = self._submit(self.student.name)
		self._end_batch()
		self.assertFalse(self._can_read(file, self.student.name))
		self.assertTrue(self._closed(doc, self.student.name))

	def test_staff_keep_it(self):
		doc, file = self._submit(self.student.name)
		self._end_batch()
		self.assertTrue(self._can_read(file, self.moderator.name))
		self.assertFalse(self._closed(doc, self.moderator.name))

	def test_outside_a_batch_there_is_no_end(self):
		doc, file = self._submit(self.self_paced.name)
		self._end_batch()
		self.assertTrue(self._can_read(file, self.self_paced.name))
		self.assertFalse(self._closed(doc, self.self_paced.name))

	def test_a_frozen_batchs_file_is_its_instructors_only(self):
		doc, file = self._submit(self.student.name)
		self.assertEqual(doc.batch, self.batch)
		self.assertTrue(self._can_read(file, self.ta.name))
		self._freeze_batch()  # the batch still runs: only the freeze closes it
		self.assertFalse(self._can_read(file, self.student.name))
		self.assertFalse(self._can_read(file, self.ta.name))
		self.assertTrue(self._can_read(file, self.instructor.name))
		self.assertTrue(self._can_read(file, self.moderator.name))

	def _resend(self, member, file):
		"""The learner uploads the same bytes again, unattached: Frappe gives the new
		record the stored file's address (an earlier upload refused or abandoned, sent again)."""
		content = file.get_content()
		frappe.set_user(member)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		copy = frappe.get_doc(
			{"doctype": "File", "file_name": "answer.pdf", "is_private": 1, "content": content}
		).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		self.addCleanup(lambda: frappe.db.delete("File", copy.name))
		self.assertEqual(copy.file_url, file.file_url)
		self.assertFalse(copy.attached_to_name)
		return copy

	def _served(self, file, user):
		frappe.set_user(user)
		served = find_file_by_url(file.file_url) is not None
		frappe.set_user("Administrator")
		return served

	def test_a_second_record_of_the_same_file_does_not_reopen_it(self):
		doc, file = self._submit(self.student.name)
		self._resend(self.student.name, file)
		self.assertTrue(self._served(file, self.student.name))
		self._end_batch()
		self.assertFalse(self._served(file, self.student.name))
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(nowdate(), 10))
		self._freeze_batch()
		self.assertFalse(self._served(file, self.student.name))
		self.assertTrue(self._served(file, self.instructor.name))
