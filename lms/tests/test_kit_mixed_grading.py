import json
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from lms.lms.assignment_kit import grading, review
from lms.lms.grading import clear_evaluation, grade_submission, next_ungraded_submission
from lms.tests import test_assignment_kit as kit_tests
from lms.tests.test_assignment_kit import TESTS, KitCase, notebook, stored, zipped
from lms.tests.test_rubric import rubric

# Max marks 10: the tests give 4, graders 6, by marks or with this rubric (4 + 2).
SIX = rubric(("c1", [("c1-low", 0), ("c1-high", 4)]), ("c2", [("c2-low", 0), ("c2-high", 2)]))["rubric"]
HALF = [{"name": "a", "outcome": "passed", "weight": 1}, {"name": "b", "outcome": "failed", "weight": 1}]


class TestManualPlusAutomatic(KitCase):
	"""A Manual + Automatic kit (ASSIGNMENT_KIT_SPEC.md §6.5)."""

	run_result = kit_tests.TestAutomaticGrading.run_result

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")

	def mixed(self, **values):
		doc = self.new_kit(
			**{
				"grading_method": "Manual + Automatic",
				"test_marks": 4,
				"test_kit": stored("tests.zip", zipped(TESTS)),
				"schedule_end": now_datetime() - timedelta(hours=3),
				**values,
			}
		)
		frappe.db.set_value("LMS Assignment", doc.name, {"test_image": "img", "test_image_status": "Ready"})
		self.submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		return doc

	def grade(self, **marks_or_picks):
		frappe.set_user(self.instructor.name)
		with patch("lms.lms.grading_lock.window_for", return_value=None):
			grade_submission(self.submission.name, **marks_or_picks)
		frappe.set_user("Administrator")

	def state(self):
		s = self.submission.reload() or self.submission
		return s.status, s.obtained_marks, review.get_kit_review(s.name)["waiting_for"]

	def test_both_parts_need_marks_and_a_rubric_must_add_up_to_the_manual_part(self):
		for test_marks in (0, 10, 12):
			with self.assertRaisesRegex(frappe.ValidationError, "each need marks"):
				self.mixed(test_marks=test_marks)
		five = rubric(("c1", [("lo", 0), ("hi", 5)]))["rubric"]
		with self.assertRaisesRegex(frappe.ValidationError, "manual part's max marks is 6"):
			self.mixed(use_rubric=1, rubric=json.dumps(five))
		self.mixed(use_rubric=1, rubric=json.dumps(SIX))  # 6 of 10: fine
		self.mixed()  # no rubric: fine too
		with self.assertRaisesRegex(frappe.ValidationError, "choose Manual \\+ Automatic"):
			self.new_kit(
				grading_method="Automatic",
				test_kit=stored("tests.zip", zipped(TESTS)),
				max_marks=6,
				use_rubric=1,
				rubric=json.dumps(SIX),
			)

	def test_tests_first_then_the_manual_marks_complete_the_grade(self):
		self.mixed()
		self.run_result(self.submission, HALF)
		self.assertEqual(self.submission.auto_score, 2)  # half of the automatic part's 4
		self.assertEqual(self.state(), ("Not Graded", 2, "manual"))
		with self.assertRaisesRegex(frappe.ValidationError, "cannot exceed its max marks \\(6\\)"):
			self.grade(obtained_marks=7)
		self.grade(obtained_marks=3)
		self.assertEqual(self.state(), ("Pass", 5, ""))
		self.assertEqual(
			(self.submission.graded_by, self.submission.evaluator), ("Person", self.instructor.name)
		)
		self.assertEqual(self.submission.manual_marks, 3)
		frappe.set_user(self.student.name)
		self.assertEqual(grading.get_test_results(self.submission.name)["max_marks"], 4)

	def test_the_manual_part_first_waits_for_the_tests_and_keeps_its_grader(self):
		self.mixed()
		self.grade(obtained_marks=0)  # 0 is a mark: the grader record says it's graded
		self.assertEqual(self.state(), ("Not Graded", 0, "tests"))
		self.assertEqual(self.submission.evaluator, self.instructor.name)
		self.submission.comments = "<p>Clear report.</p>"
		self.submission.save()  # another save, as the panel's Save: the grader stays
		self.assertEqual(self.submission.reload().evaluator, self.instructor.name)
		assignment = frappe.get_doc("LMS Assignment", self.submission.assignment)
		other = self.submit(assignment, self.other.name, {"instructions.ipynb": notebook("y")})
		frappe.set_user(self.instructor.name)
		self.assertEqual(next_ungraded_submission(other.name), None)  # graded manual part: not up next
		frappe.set_user("Administrator")
		self.run_result(self.submission, HALF)
		self.assertEqual(self.state(), ("Fail", 2, ""))  # 2 of 10, under the 30 % pass mark
		self.assertEqual(
			(self.submission.graded_by, self.submission.evaluator), ("Person", self.instructor.name)
		)
		self.run_result(self.submission, [{"name": "a", "outcome": "passed", "weight": 1}])  # a re-run
		self.assertEqual(self.state(), ("Pass", 4, ""))  # only the automatic part moved

	def test_with_a_rubric_the_picks_are_the_manual_part(self):
		self.mixed(use_rubric=1, rubric=json.dumps(SIX))
		self.grade(
			rubric_scores=[{"criterion": "c1", "level": "c1-high"}, {"criterion": "c2", "level": "c2-low"}]
		)
		self.assertEqual(self.state(), ("Not Graded", 4, "tests"))
		self.assertTrue(self.submission.rubric_scores)
		self.run_result(self.submission, HALF)
		self.assertEqual(self.state(), ("Pass", 6, ""))

	def test_clearing_takes_back_the_manual_part_and_keeps_the_tests(self):
		self.mixed()
		self.run_result(self.submission, HALF)
		self.grade(obtained_marks=1)
		frappe.set_user(self.instructor.name)
		with patch("lms.lms.grading_lock.window_for", return_value=None):
			clear_evaluation(self.submission.name)
		frappe.set_user("Administrator")
		self.assertEqual(self.state(), ("Not Graded", 0, "manual"))
		self.assertEqual((self.submission.auto_score, self.submission.evaluator), (2, None))
		self.grade(obtained_marks=6)
		self.assertEqual(self.state(), ("Pass", 8, ""))
