from unittest.mock import patch

import frappe
import frappe.client

from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_submission,
	grade_submission,
	save_own_submission,
)
from lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission import (
	submit_exercise,
)
from lms.tests.test_assignments import PAUSED, RUNNER, AssessmentTestCase


class TestAssessmentMarks(AssessmentTestCase):
	def file_submission(self, **marking):
		assignment = self._create_assignment(f"Essay {frappe.generate_hash(length=6)}")
		assignment.update(marking)
		assignment.save()
		self._place_in_lesson(self.course, "LMS Assignment", assignment.name)
		frappe.set_user(self.student)
		name = save_own_submission(assignment.name, "My answer.")
		frappe.set_user(self.evaluator)
		return name

	def graded(self, name, *args, **kwargs):
		grade_submission(name, *args, **kwargs)
		return frappe.db.get_value("LMS Assignment Submission", name, ["status", "obtained_marks"])

	def test_the_marks_decide_pass_or_fail(self):
		name = self.file_submission(max_marks=10, passing_percentage=40)
		self.assertEqual(self.graded(name, "Fail", obtained_marks=4), ("Pass", 4))
		self.assertEqual(self.graded(name, "Pass", obtained_marks=3.996), ("Pass", 4))
		self.assertEqual(self.graded(name, "Pass", obtained_marks=3.99), ("Fail", 3.99))
		self.assertEqual(self.graded(name, "Pass", obtained_marks=0), ("Fail", 0))
		self.assertEqual(self.graded(name, "Not Graded", obtained_marks=7), ("Not Graded", 0))
		for marks in (-1, 10.01):
			with self.subTest(marks=marks), self.assertRaises(frappe.ValidationError):
				grade_submission(name, "Pass", obtained_marks=marks)

	def test_a_passing_percentage_is_between_0_and_100(self):
		for percentage in (-1, 101):
			with self.subTest(percentage=percentage), self.assertRaises(frappe.ValidationError):
				self.file_submission(max_marks=10, passing_percentage=percentage)

	def test_without_max_marks_the_grader_passes_or_fails(self):
		name = self.file_submission()
		self.assertEqual(self.graded(name, "Pass", obtained_marks=5), ("Pass", 0))

	def test_a_comment_keeps_a_grade_given_under_an_earlier_pass_mark(self):
		name = self.file_submission(max_marks=10, passing_percentage=40)
		self.graded(name, "Pass", obtained_marks=5)
		assignment = frappe.db.get_value("LMS Assignment Submission", name, "assignment")
		frappe.db.set_value("LMS Assignment", assignment, "passing_percentage", 90)
		self.assertEqual(self.graded(name, "Pass", "Good.", obtained_marks=5), ("Pass", 5))

	def test_a_learner_reads_their_marks_and_sets_none(self):
		name = self.file_submission(max_marks=10)
		self.graded(name, "Pass", obtained_marks=8)
		frappe.set_user(self.student)
		submission = get_submission(name)
		self.assertEqual((submission.obtained_marks, submission.max_marks), (8, 10))
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("LMS Assignment Submission", name, "obtained_marks", 10)

	def test_a_run_earns_the_share_of_the_cases_it_passes(self):
		exercise = frappe.get_doc(
			{
				"doctype": "LMS Programming Exercise",
				"title": f"Sum {frappe.generate_hash(length=6)}",
				"language": "Python",
				"problem_statement": "Add.",
				"max_marks": 10,
				"passing_percentage": 60,
				"test_cases": [{"input": str(n), "expected_output": str(n)} for n in range(3)],
			}
		).insert()
		self._place_in_lesson(self.course, "LMS Programming Exercise", exercise.name)
		frappe.set_user(self.student)
		for outputs, expected in (
			(["0", "1", "x"], ("Passed", 6.67)),
			(["0", "x", "x"], ("Failed", 3.33)),
			(["0", "1", "2"], ("Passed", 10)),
		):
			with self.subTest(outputs=outputs), patch(PAUSED, False), patch(RUNNER, return_value=outputs):
				name = submit_exercise(exercise.name, "print(1)")
				stored = frappe.db.get_value(
					"LMS Programming Exercise Submission", name, ["status", "obtained_marks"]
				)
				self.assertEqual(stored, expected)
