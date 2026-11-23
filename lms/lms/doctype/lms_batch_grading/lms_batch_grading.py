# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class LMSBatchGrading(Document):
	def validate(self):
		self.validate_groups()
		self.validate_grades()

	def validate_groups(self):
		names = [(row.group_name or "").strip() for row in self.groups]
		if len({name.lower() for name in names}) != len(names) or "" in names:
			frappe.throw(_("Each group needs a name of its own."))
		for row in self.groups:
			row.group_name = row.group_name.strip()
			if not 0 <= flt(row.weight) <= 100:
				frappe.throw(_("A group's weight must be between 0 and 100."))
			if (row.best_of or 0) < 0:
				frappe.throw(_("Best of can't be negative."))
		for item in self.group_items:
			if item.grade_group not in names:
				frappe.throw(_("{0} is not one of this batch's groups.").format(item.grade_group))

		total = sum(flt(row.weight) for row in self.groups)
		if total and round(total, 2) != 100:
			frappe.throw(
				_("Group weights add up to {0}%, they must total 100% (or be left empty).").format(
					round(total, 2)
				)
			)
		used = {item.grade_group for item in self.group_items}
		for row in self.groups:
			if flt(row.weight) > 0 and row.group_name not in used:
				frappe.throw(_("The group {0} has a weight but no assessments.").format(row.group_name))

	def validate_grades(self):
		grades = self.grades
		if not grades:
			if self.finalized:
				frappe.throw(_("Set the grades before finalizing a scale."))
			return
		names = [(row.grade or "").strip() for row in grades]
		if len(set(names)) != len(names) or "" in names:
			frappe.throw(_("Each grade needs a name of its own."))
		points = [flt(row.grade_point) for row in grades]
		if any(a <= b for a, b in zip(points, points[1:], strict=False)):
			frappe.throw(_("Grade points must go down from the top grade to the bottom one."))
		fails = [bool(row.is_fail) for row in grades]
		if all(fails) or not any(fails):
			frappe.throw(_("Mark at least one grade as a fail, and leave at least one as a pass."))
		if fails != sorted(fails):
			frappe.throw(_("Fail grades must be the bottom rows: no pass grade can sit below a fail grade."))

		before = self.get_doc_before_save()
		if before and before.finalized and self._grade_list(before) != self._grade_list(self):
			self.finalized = 0  # the cutoffs were for the old list

		if self.scale_method:
			cutoffs = [flt(row.min_marks) for row in grades]
			if any(not 0 <= c <= 100 for c in cutoffs):
				frappe.throw(_("Every cutoff must be between 0 and 100."))
			if any(a < b for a, b in zip(cutoffs, cutoffs[1:], strict=False)):
				frappe.throw(_("Cutoffs can't go up from one grade to the next one below it."))
			if cutoffs[-1] != 0:
				frappe.throw(_("The bottom grade's cutoff must be 0."))
		elif self.finalized:
			frappe.throw(_("Choose a scale before finalizing it."))

	@staticmethod
	def _grade_list(doc):
		return [(row.grade, flt(row.grade_point), bool(row.is_fail)) for row in doc.grades]
