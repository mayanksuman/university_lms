import frappe
import frappe.client

from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_submission,
	grade_submission,
	save_own_submission,
)
from lms.lms.evaluator_annotations import save_annotations
from lms.tests.test_assignments import AssessmentTestCase

INK = '{"pdfjs_internal_editor_0": {"annotationType": 15, "pageIndex": 0}}'


class TestEvaluatorAnnotations(AssessmentTestCase):
	def setUp(self):
		super().setUp()
		self.assignment = self._create_assignment(f"Report {frappe.generate_hash(length=6)}").name
		frappe.db.set_value("LMS Assignment", self.assignment, "type", "PDF")
		self._place_in_lesson(self.course, "LMS Assignment", self.assignment)
		self.submission = self.submit("/files/original.pdf")

	def submit(self, file):
		frappe.set_user(self.student)
		name = save_own_submission(self.assignment, assignment_attachment=file)
		frappe.set_user("Administrator")
		return name

	def stored(self):
		return frappe.db.get_value("LMS Assignment Submission", self.submission, "evaluator_annotations")

	def test_only_a_grader_annotates(self):
		for user in (self.student, self.instructor, self.outsider):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				save_annotations(self.submission, INK)
			with self.subTest(user=user, rest=True), self.assertRaises(frappe.PermissionError):
				frappe.client.set_value(
					"LMS Assignment Submission", self.submission, "evaluator_annotations", INK
				)
		self.assertIsNone(self.stored())
		frappe.set_user(self.evaluator)
		save_annotations(self.submission, INK)
		self.assertEqual(self.stored(), INK)

	def test_the_learner_sees_them_and_a_grade_keeps_them(self):
		frappe.set_user(self.evaluator)
		save_annotations(self.submission, INK)
		grade_submission(self.submission, "Pass", "Good.")
		frappe.set_user(self.student)
		self.assertEqual(get_submission(self.submission).evaluator_annotations, INK)

	def test_a_replaced_pdf_drops_them(self):
		frappe.set_user(self.evaluator)
		save_annotations(self.submission, INK)
		self.submit("/files/original.pdf")
		self.assertEqual(self.stored(), INK)
		self.submit("/files/replacement.pdf")
		self.assertIsNone(self.stored())
