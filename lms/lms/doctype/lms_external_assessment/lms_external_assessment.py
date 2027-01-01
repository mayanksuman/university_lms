# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class LMSExternalAssessment(Document):
	def validate(self) -> None:
		self.title = (self.title or "").strip()
		if not self.title:
			frappe.throw(_("An external assessment needs a title."))
		self.max_marks = flt(self.max_marks, 2)
		if self.max_marks <= 0:
			frappe.throw(_("{0}: maximum marks must be more than 0.").format(self.title))
		seen = set()
		for row in self.marks:
			if row.member in seen:
				frappe.throw(_("{0}: a learner has two marks.").format(self.title))
			seen.add(row.member)
			row.marks = flt(row.marks, 2)
			if not 0 <= row.marks <= self.max_marks:
				frappe.throw(_("{0}: marks must be between 0 and {1}.").format(self.title, self.max_marks))
