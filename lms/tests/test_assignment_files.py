import json

import frappe
from frappe.utils import add_days, now_datetime

from lms.lms.submission_access import SubmissionFile
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.test_assignment_kit import stored


class TestAssignmentFiles(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("files.student@example.com", "Files", "Student", ["LMS Student"])
		cls.outsider = cls._create_user("files.out@example.com", "Files", "Out", ["LMS Student"])
		cls.instructor = cls._create_user("files.teacher@example.com", "Files", "Teacher", ["Course Creator"])
		cls.course = cls._create_course(title="Assignment Files Course", instructor=cls.instructor.name)
		cls._create_enrollment(cls.student.name, cls.course.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def upload(self, name: str, owner=None) -> str:
		return stored(name, b"data " + name.encode(), owner=owner or self.instructor.name)

	def new_assignment(self, question="Do it.", files=()):
		frappe.set_user(self.instructor.name)
		doc = frappe.get_doc(
			{
				"doctype": "LMS Assignment",
				"title": f"Files {frappe.generate_hash(length=6)}",
				"question": question,
				"type": "PDF",
				"enable_scheduling": 1,
				"schedule_start": add_days(now_datetime(), -1),
				"schedule_end": add_days(now_datetime(), 1),
				"authors": [{"author": self.instructor.name}],
				"reference_files": json.dumps([{"file_url": url, "file_name": "f"} for url in files]),
			}
		).insert()
		frappe.set_user("Administrator")
		self._place_in_lesson(self.course.name, "LMS Assignment", doc.name)
		return doc

	def downloadable(self, url: str, user: str) -> bool:
		file = frappe.get_doc("File", {"file_url": url})
		file.__class__ = SubmissionFile
		frappe.set_user(user)
		try:
			return file.is_downloadable()
		finally:
			frappe.set_user("Administrator")

	def test_the_question_and_reference_files_open_for_those_who_can_open_it(self):
		image, sheet = self.upload("q.png"), self.upload("sheet.csv")
		doc = self.new_assignment(question=f'<p>See <img src="{image}"></p>', files=[sheet])
		for url, field in ((image, "question"), (sheet, "reference_files")):
			row = frappe.db.get_value("File", {"file_url": url}, ["attached_to_name", "attached_to_field"])
			self.assertEqual(tuple(row), (doc.name, field))
			self.assertTrue(self.downloadable(url, self.student.name))
			self.assertFalse(self.downloadable(url, self.outsider.name))

	def test_only_your_own_uploads_and_no_links(self):
		with self.assertRaises(frappe.PermissionError):
			self.new_assignment(files=[self.upload("theirs.csv", owner=self.student.name)])
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			self.new_assignment(files=["https://example.com/data.csv"])

	def test_a_reference_file_taken_off_the_list_is_deleted(self):
		keep, drop = self.upload("keep.csv"), self.upload("drop.csv")
		doc = self.new_assignment(files=[keep, drop])
		frappe.set_user(self.instructor.name)
		doc.reload()
		doc.reference_files = json.dumps([{"file_url": keep, "file_name": "keep.csv"}])
		doc.save()
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("File", {"file_url": keep}))
		self.assertFalse(frappe.db.exists("File", {"file_url": drop}))
