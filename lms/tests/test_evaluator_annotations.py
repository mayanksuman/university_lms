import frappe

from lms.lms.test_helpers import BaseTestUtils

INK_PAYLOAD = '{"pdfjs_internal_editor_0": {"annotationType": 15, "pageIndex": 0}}'


class TestEvaluatorAnnotations(BaseTestUtils):
	"""LMS Assignment Submission.evaluator_annotations is a grading field: only
	those who may grade set it, and replacing the PDF clears it."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("ink.student@example.com", "Ink", "Student", ["LMS Student"])
		cls.moderator = cls._create_user("ink.moderator@example.com", "Ink", "Moderator", ["Moderator"])
		cls.assignment = cls._create_assignment()
		cls.instructor = cls._create_user(
			"ink.instructor@example.com", "Ink", "Instructor", ["Course Creator"]
		)
		cls.evaluator = cls._create_user("ink.evaluator@example.com", "Ink", "Evaluator", ["Batch Evaluator"])
		course = cls._create_course(title="Evaluator Annotations Course", instructor=cls.instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)

	def _new_submission(self):
		doc = frappe.new_doc("LMS Assignment Submission")
		doc.assignment = self.assignment.name
		doc.member = self.student.name
		doc.answer = "submission answer"
		return doc

	def _stored(self, doc):
		return frappe.db.get_value("LMS Assignment Submission", doc.name, "evaluator_annotations")

	def test_student_cannot_write_annotations_on_insert(self):
		frappe.set_user(self.student.name)
		doc = self._new_submission()
		doc.evaluator_annotations = INK_PAYLOAD
		with self.assertRaises(frappe.PermissionError):
			doc.insert()

	def test_student_cannot_write_annotations_on_update(self):
		frappe.set_user(self.student.name)
		doc = self._new_submission()
		doc.insert()
		doc.evaluator_annotations = INK_PAYLOAD
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		self.assertIsNone(self._stored(doc))

	def test_student_update_keeps_the_evaluators_annotations(self):
		frappe.set_user(self.student.name)
		doc = self._new_submission()
		doc.insert()
		frappe.set_user(self.moderator.name)
		frappe.db.set_value("LMS Assignment Submission", doc.name, "evaluator_annotations", INK_PAYLOAD)
		frappe.set_user(self.student.name)
		doc = frappe.get_doc("LMS Assignment Submission", doc.name)
		doc.evaluator_annotations = "{}"
		doc.answer = "edited answer"
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		self.assertEqual(self._stored(doc), INK_PAYLOAD)
		doc = frappe.get_doc("LMS Assignment Submission", doc.name)
		doc.answer = "edited answer"
		doc.save()  # the answer alone is theirs to change
		self.assertEqual(self._stored(doc), INK_PAYLOAD)

	def test_privileged_user_can_write_annotations(self):
		frappe.set_user(self.moderator.name)
		doc = self._new_submission()
		doc.evaluator_annotations = INK_PAYLOAD
		doc.insert()
		self.assertEqual(self._stored(doc), INK_PAYLOAD)

	def test_course_creator_who_cannot_grade_cannot_write_annotations(self):
		frappe.set_user(self.student.name)
		doc = self._new_submission()
		doc.insert()
		frappe.set_user(self.instructor.name)
		doc = frappe.get_doc("LMS Assignment Submission", doc.name)
		doc.evaluator_annotations = INK_PAYLOAD
		doc.save(ignore_permissions=True)
		self.assertIsNone(self._stored(doc))

	def test_evaluator_can_write_annotations(self):
		frappe.set_user(self.student.name)
		doc = self._new_submission()
		doc.insert()
		frappe.set_user(self.evaluator.name)
		doc = frappe.get_doc("LMS Assignment Submission", doc.name)
		doc.evaluator_annotations = INK_PAYLOAD
		doc.save(ignore_permissions=True)
		self.assertEqual(self._stored(doc), INK_PAYLOAD)

	def test_replacing_the_attachment_clears_annotations(self):
		frappe.set_user(self.moderator.name)
		doc = self._new_submission()
		doc.assignment_attachment = "/files/original.pdf"
		doc.evaluator_annotations = INK_PAYLOAD
		doc.insert()
		doc.reload()
		doc.assignment_attachment = "/files/replacement.pdf"
		doc.save()
		self.assertIsNone(self._stored(doc))

	def test_resaving_without_a_new_attachment_keeps_annotations(self):
		frappe.set_user(self.moderator.name)
		doc = self._new_submission()
		doc.assignment_attachment = "/files/original.pdf"
		doc.evaluator_annotations = INK_PAYLOAD
		doc.insert()
		doc.reload()
		doc.comments = "noted"
		doc.save()
		self.assertEqual(self._stored(doc), INK_PAYLOAD)
