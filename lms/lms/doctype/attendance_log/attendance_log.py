# Copyright (c) 2026, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class AttendanceLog(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("Attendance log entries can't be edited."))

	def on_trash(self):
		frappe.throw(_("Attendance log entries can't be deleted."))
