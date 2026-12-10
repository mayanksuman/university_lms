# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from lms.lms.assessment_marks import round_max_marks
from lms.lms.assignment_files import attach_assignment_files, validate_assignment_files
from lms.lms.assignment_kit.kit import validate_kit
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.group_work import validate_group_settings
from lms.lms.lesson_assessments import RenamableAssessment
from lms.lms.rubric import validate_rubric
from lms.lms.schedule_utils import validate_schedule_fields
from lms.lms.utils import generate_slug


class LMSAssignment(RenamableAssessment, AuthoredDocument, Document):
	def autoname(self):
		# Insert only, so ASG-##### names and live URLs survive a retitle. "new" is
		# the form's create route, so a title slugging to it takes "new-2".
		if not self.name:
			self.name = generate_slug(self.title, "LMS Assignment", reserved=frozenset({"new"}))

	def validate(self):
		validate_schedule_fields(self)
		validate_group_settings(self)  # fork: group work's max marks
		validate_rubric(self)
		validate_kit(self)  # fork: Assignment Kit checks and build
		validate_assignment_files(self)  # fork: reference files
		round_max_marks(self)

	def on_update(self):
		attach_assignment_files(self)  # fork: the question's and reference files, for its readers
