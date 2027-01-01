# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

from itertools import pairwise

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class LMSBatchGrading(Document):
	def validate(self) -> None:
		self.validate_group_names()
		self.validate_weights()
		if self.grades:
			self.validate_grades()
			self.reopen_changed_scale()
		if self.scale_method:
			self.validate_cutoffs()
		elif self.finalized:
			frappe.throw(_("Choose a scale before finalizing it."))

	def on_trash(self) -> None:
		from lms.lms.batch_archive import delete_archive  # it reads the gradebook, which loads this

		delete_archive(self)

	def validate_group_names(self) -> None:
		for row in self.groups:
			row.group_name = (row.group_name or "").strip()
		names = [row.group_name for row in self.groups]
		if "" in names or len({name.lower() for name in names}) != len(names):
			frappe.throw(_("Each group needs a name of its own."))
		for item in self.group_items:
			if item.grade_group not in names:
				frappe.throw(_("{0} is not one of this batch's groups.").format(item.grade_group))

	def validate_weights(self) -> None:
		if any(flt(row.weight) < 0 or (row.best_of or 0) < 0 for row in self.groups):
			frappe.throw(_("A group's weight and best-of can't be negative."))
		total = round(sum(flt(row.weight) for row in self.groups), 2)
		if total not in (0, 100):
			frappe.throw(_("Group weights add up to {0}%. They must total 100%, or all be 0.").format(total))
		used = {item.grade_group for item in self.group_items}
		for row in self.groups:
			if flt(row.weight) and row.group_name not in used:
				frappe.throw(_("The group {0} has a weight but no assessments.").format(row.group_name))

	def validate_grades(self) -> None:
		names = [(row.grade or "").strip() for row in self.grades]
		if "" in names or len(set(names)) != len(names):
			frappe.throw(_("Each grade needs a name of its own."))
		if any(flt(above.grade_point) <= flt(below.grade_point) for above, below in pairwise(self.grades)):
			frappe.throw(_("Grade points must go down from the top grade to the bottom one."))
		fails = [bool(row.is_fail) for row in self.grades]
		if all(fails) or not any(fails):
			frappe.throw(_("Mark at least one grade as a fail, and leave at least one as a pass."))
		if fails != sorted(fails):
			frappe.throw(_("Fail grades must be the bottom rows."))

	def validate_cutoffs(self) -> None:
		cutoffs = [flt(row.min_marks) for row in self.grades]
		if not cutoffs or cutoffs[-1] != 0 or cutoffs[0] > 100 or cutoffs != sorted(cutoffs, reverse=True):
			frappe.throw(_("Cutoffs must go down from at most 100 to 0 for the bottom grade."))

	def reopen_changed_scale(self) -> None:
		"""The cutoffs were finalized for the old list."""
		before = self.get_doc_before_save()
		if before and before.finalized and _grade_list(before) != _grade_list(self):
			self.finalized = 0


def _grade_list(doc: Document) -> list[tuple]:
	return [(row.grade, flt(row.grade_point), bool(row.is_fail)) for row in doc.grades]
