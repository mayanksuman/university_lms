import json
from unittest.mock import patch

import frappe

from lms.lms.assignment_files import serve_file
from lms.lms.doctype.lms_assignment.lms_assignment import get_assignment
from lms.lms.roles import Role
from lms.tests.test_assignment_kit import stored
from lms.tests.test_helpers import BaseTestUtils


class TestAssignmentFiles(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("files.student@example.com", "Files", "Student", [])
		cls.outsider = cls._create_user("files.out@example.com", "Files", "Out", [])
		cls.instructor = cls._create_user("files.teacher@example.com", "Files", "Teacher", [Role.INSTRUCTOR])
		cls.course = cls._create_course(title="Assignment Files Course", instructor=cls.instructor.name)
		cls._create_enrollment(cls.student.name, cls.course.name)

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")

	def upload(self, name: str, owner=None) -> str:
		return stored(name, b"data " + frappe.generate_hash().encode(), owner=owner or self.instructor.name)

	def new_assignment(self, question="Do it.", files=()):
		frappe.set_user(self.instructor.name)
		doc = frappe.get_doc(
			{
				"doctype": "LMS Assignment",
				"title": f"Files {frappe.generate_hash(length=6)}",
				"question": question,
				"type": "PDF",
				"reference_files": json.dumps([{"file_url": url, "file_name": "f"} for url in files]),
			}
		).insert()
		frappe.set_user("Administrator")
		self._place_in_lesson(self.course.name, "LMS Assignment", doc.name)
		return doc

	def opens(self, doc, url: str, user: str) -> bool:
		frappe.set_user(user)
		try:
			with patch("lms.lms.doctype.course_lesson.course_lesson._serve_private_file") as send:
				serve_file(doc.name, url)
			return send.called
		except frappe.PermissionError:
			return False
		finally:
			frappe.set_user("Administrator")

	def test_the_question_and_reference_files_open_for_those_who_can_open_it(self):
		image, sheet, loose = self.upload("q.png"), self.upload("sheet.csv"), self.upload("loose.csv")
		doc = self.new_assignment(question=f'<p>See <img src="{image}"></p>', files=[sheet])
		for url in (image, sheet):
			self.assertTrue(self.opens(doc, url, self.student.name))
			self.assertFalse(self.opens(doc, url, self.outsider.name))
		self.assertFalse(self.opens(doc, loose, self.student.name))  # on no assignment

		frappe.set_user(self.student.name)
		page = get_assignment(doc.name)
		endpoint = "/api/method/lms.lms.assignment_files.serve_file?"
		self.assertIn(endpoint, page["question"])
		self.assertTrue(page["reference_files"][0]["file_url"].startswith(endpoint))

	def test_a_question_naming_someone_elses_upload_does_not_open_it(self):
		theirs = self.upload("private.png", owner=self.outsider.name)
		doc = self.new_assignment(question=f'<img src="{theirs}">')
		self.assertFalse(self.opens(doc, theirs, self.student.name))

	def test_only_your_own_uploads_and_no_links(self):
		for url in (self.upload("theirs.csv", owner=self.student.name), "https://example.com/data.csv"):
			with self.assertRaisesRegex(frappe.PermissionError, "Only a file you uploaded"):
				self.new_assignment(files=[url])
			frappe.set_user("Administrator")

	def test_a_reference_file_taken_off_the_list_is_deleted(self):
		keep, drop = self.upload("keep.csv"), self.upload("drop.csv")
		doc = self.new_assignment(files=[keep, drop])
		frappe.set_user(self.instructor.name)
		doc.reload()
		doc.reference_files = json.dumps([{"file_url": keep, "file_name": "keep.csv"}])
		doc.save()
		self.assertTrue(frappe.db.exists("File", {"file_url": keep}))
		self.assertFalse(frappe.db.exists("File", {"file_url": drop}))
