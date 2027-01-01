# Copyright (c) 2026, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class LMSCourseComponent(Document):
	def validate(self) -> None:
		self.title = (self.title or "").strip()
		if not self.title:
			frappe.throw(_("A component needs a title."))
		taken = frappe.db.exists(
			"LMS Course Component",
			{"course": self.course, "title": self.title, "name": ["!=", self.name]},
		)
		if taken:
			frappe.throw(_("This course already has a component named {0}.").format(frappe.bold(self.title)))

	def on_trash(self) -> None:
		# A chapter's Link blocks the delete before this runs; once it does, the files go too.
		from lms.lms.course_packages import remove_component_files

		remove_component_files(self)
