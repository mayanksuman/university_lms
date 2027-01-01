"""A course's optional code: its instructor sets it, and it travels with an export."""

import frappe

from lms.lms.catalog.course import get_course_details
from lms.lms.catalog.courses import get_courses
from lms.lms.course_transfer.exporter import export_course_as_file
from lms.lms.course_transfer.importer import import_course_zip
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils


class TestCourseCode(BaseTestUtils):
	def setUp(self):
		super().setUp()
		h = frappe.generate_hash(length=6)
		self.instructor = self._create_user(f"cc-{h}@example.com", "Cody", "Teach", [Role.INSTRUCTOR]).name
		self.course = self._create_course(f"Course Code {h}", instructor=self.instructor).name
		self.addCleanup(frappe.set_user, "Administrator")

	def test_it_is_optional_and_its_instructor_sets_it(self):
		frappe.set_user(self.instructor)
		course = frappe.get_doc("LMS Course", self.course)
		self.assertFalse(course.course_code)
		course.course_code = "CE 101"
		course.save()
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "course_code"), "CE 101")

	def test_an_imported_course_keeps_it(self):
		frappe.db.set_value("LMS Course", self.course, "course_code", "CE 101")
		imported = import_course_zip(export_course_as_file(self.course))
		name = imported["course"] if isinstance(imported, dict) else imported
		self.assertNotEqual(name, self.course)
		self.assertEqual(frappe.db.get_value("LMS Course", name, "course_code"), "CE 101")

	def test_its_card_has_it(self):
		frappe.db.set_value("LMS Course", self.course, {"course_code": "CE 101", "published": 1})
		title = frappe.db.get_value("LMS Course", self.course, "title")
		self.assertEqual(get_course_details(self.course)["course_code"], "CE 101")
		self.assertEqual([row["course_code"] for row in get_courses(filters={"title": title})], ["CE 101"])
