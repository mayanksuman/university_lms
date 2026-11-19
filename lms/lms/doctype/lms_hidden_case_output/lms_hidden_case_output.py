# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class LMSHiddenCaseOutput(Document):
	def autoname(self):
		self.name = self.submission
