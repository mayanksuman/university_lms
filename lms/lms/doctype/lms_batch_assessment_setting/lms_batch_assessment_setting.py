# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime

from lms.lms.assignment_kit.kit import validate_batch_window
from lms.lms.batch_assessment import batch_graders, needs_evaluator


class LMSBatchAssessmentSetting(Document):
	"""Written by lms.lms.batch_assessment; its reminder fields by lms.lms.evaluation_reminders."""

	def validate(self) -> None:
		if self.schedule_start and self.schedule_end:
			if get_datetime(self.schedule_end) <= get_datetime(self.schedule_start):
				frappe.throw(_("Submissions must close after they open."))
		validate_batch_window(self)
		self.validate_evaluators()

	def validate_evaluators(self) -> None:
		"""One already named stays, even after losing the role."""
		before = self.get_doc_before_save()
		kept = {row.evaluator for row in before.evaluators} if before else set()
		added = {row.evaluator for row in self.evaluators} - kept
		if not added:
			return
		if not needs_evaluator(self.assessment_type, self.assessment_name):
			frappe.throw(_("This assessment is marked automatically."))
		if added - set(batch_graders(self.batch)):
			frappe.throw(_("Choose evaluators from the batch's people who can grade."))
