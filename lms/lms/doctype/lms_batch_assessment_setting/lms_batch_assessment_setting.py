# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime


class LMSBatchAssessmentSetting(Document):
	"""Settings written through lms.lms.batch_assessment; the reminder fields only by
	lms.lms.evaluation_reminders, with db.set_value."""

	def validate(self):
		from lms.lms.assignment_kit.kit import validate_batch_window
		from lms.lms.batch_assessment import grader_names, needs_evaluator

		validate_batch_window(self)

		if self.schedule_start and self.schedule_end:
			if get_datetime(self.schedule_end) <= get_datetime(self.schedule_start):
				frappe.throw(_("Submissions must close after they open."))
		before = self.get_doc_before_save()
		kept = {row.evaluator for row in (before.get("evaluators") or [])} if before else set()
		added = [row.evaluator for row in self.evaluators if row.evaluator not in kept]
		if not added:
			return  # an evaluator who has since lost their grading role stays named
		if not needs_evaluator(self.assessment_type, self.assessment_name):
			frappe.throw(_("{0} is marked automatically.").format(self.assessment_name))
		graders = set(grader_names())
		for user in added:
			if user not in graders:
				frappe.throw(_("{0} can't grade assessments.").format(user))
