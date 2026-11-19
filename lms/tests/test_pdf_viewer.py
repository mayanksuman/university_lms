import frappe

from lms.lms.pdf_viewer import get_course_pdf_viewer
from lms.lms.test_helpers import BaseTestUtils

ON = {"use_inline_pdf_viewer": 1}
OFF = {"use_inline_pdf_viewer": 0}


class TestCoursePdfViewer(BaseTestUtils):
	def setUp(self):
		super().setUp()
		instructor = self._create_user(
			"pdf-viewer-instructor@example.com", "PDF", "Instructor", ["Course Creator"]
		)
		self.course = self._create_course(title="PDF Viewer Course", instructor=instructor.name)

	def test_returns_the_course_setting(self):
		frappe.db.set_value("LMS Course", self.course.name, "use_inline_pdf_viewer", 1)
		self.assertEqual(get_course_pdf_viewer(self.course.name), ON)
		frappe.db.set_value("LMS Course", self.course.name, "use_inline_pdf_viewer", 0)
		self.assertEqual(get_course_pdf_viewer(self.course.name), OFF)

	def test_unknown_or_malformed_course_is_off(self):
		self.assertEqual(get_course_pdf_viewer("no-such-course"), OFF)
		self.assertEqual(get_course_pdf_viewer(""), OFF)
		self.assertEqual(get_course_pdf_viewer(["x"]), OFF)

	def test_guest_reads_published_courses_only(self):
		frappe.db.set_value("LMS Course", self.course.name, {"use_inline_pdf_viewer": 1, "published": 0})
		frappe.set_user("Guest")
		self.assertEqual(get_course_pdf_viewer(self.course.name), OFF)
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Course", self.course.name, "published", 1)
		frappe.set_user("Guest")
		self.assertEqual(get_course_pdf_viewer(self.course.name), ON)
