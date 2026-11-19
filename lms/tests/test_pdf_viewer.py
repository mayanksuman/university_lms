import frappe

from lms.lms.pdf_viewer import get_course_pdf_viewer
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils


class TestCoursePdfViewer(BaseTestUtils):
	def test_guests_read_the_setting_of_a_published_course_only(self):
		course = self._course_with_lessons(self._user("Instructor", Role.INSTRUCTOR)).name
		self.assertFalse(get_course_pdf_viewer(course))
		frappe.db.set_value("LMS Course", course, "use_inline_pdf_viewer", 1)
		for published, guest_sees in ((1, True), (0, False)):
			frappe.db.set_value("LMS Course", course, "published", published)
			self.assertTrue(get_course_pdf_viewer(course))
			frappe.set_user("Guest")
			self.assertIs(get_course_pdf_viewer(course), guest_sees)
			frappe.set_user("Administrator")
