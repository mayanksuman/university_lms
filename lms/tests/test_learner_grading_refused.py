# fork: a learner's change to a grading field of their own assignment submission is
# refused (lms.lms.assessment_marks.refuse_learner_grading), not reverted quietly; their
# answer they still change while the assignment is open.
from unittest.mock import patch

import frappe

from lms.lms.test_helpers import BaseTestUtils


class TestLearnerGradingRefused(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		country = patch("lms.lms.utils.get_country_code", return_value=None)
		country.start()
		self.addCleanup(country.stop)
		h = frappe.generate_hash(length=6)
		instructor = self._create_user(f"lg-ins-{h}@example.com", "Ina", "Teach", ["Course Creator"]).name
		self.student = self._create_user(f"lg-stu-{h}@example.com", "Sam", "Learns", ["LMS Student"]).name
		course = self._create_course(f"LG Course {h}", instructor=instructor).name
		self._create_enrollment(self.student, course)
		assignment = frappe.get_doc(
			{"doctype": "LMS Assignment", "title": f"LG Assignment {h}", "question": "Q", "type": "Text",
			 "grade_assignment": 1, "max_marks": 10, "passing_percentage": 40}
		).insert()
		self._place_in_lesson(course, "LMS Assignment", assignment.name)
		frappe.set_user(self.student)
		try:
			self.submission = frappe.get_doc(
				{"doctype": "LMS Assignment Submission", "assignment": assignment.name, "member": self.student,
				 "answer": "<p>mine</p>"}
			).insert().name
		finally:
			frappe.set_user("Administrator")

	def _set(self, field, value):
		frappe.set_user(self.student)
		try:
			frappe.get_attr("frappe.client.set_value")("LMS Assignment Submission", self.submission, field, value)
		finally:
			frappe.set_user("Administrator")

	def test_a_learner_cannot_grade_their_own_submission(self):
		for field, value in (("obtained_marks", 10), ("status", "Pass"), ("comments", "Great"), ("evaluator", self.student)):
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				self._set(field, value)
		stored = frappe.db.get_value("LMS Assignment Submission", self.submission, ["obtained_marks", "status"], as_dict=True)
		self.assertEqual((stored.obtained_marks, stored.status), (0, "Not Graded"))

	def test_a_learner_still_changes_their_answer(self):
		self._set("answer", "<p>better</p>")
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", self.submission, "answer"), "<p>better</p>")
