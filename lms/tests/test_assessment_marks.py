import frappe

from lms.lms.assessment_marks import compute_exercise_marks, exercise_status, status_from_marks
from lms.lms.grading import clear_evaluation, grade_submission
from lms.lms.test_helpers import BaseTestUtils


class TestAssignmentMarks(BaseTestUtils):
	"""max_marks on LMS Assignment, obtained_marks on its submissions: Float with
	two decimal places, like quiz marks."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("marks.student@example.com", "Marks", "Student", ["LMS Student"])
		cls.assignment = cls._create_assignment(title="Marks Assignment")
		instructor = cls._create_user(
			"marks.instructor@example.com", "Marks", "Instructor", ["Course Creator"]
		)
		course = cls._create_course(title="Marks Course", instructor=instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)

	def setUp(self):
		super().setUp()
		frappe.db.set_value("LMS Assignment", self.assignment.name, "max_marks", 20)

	def _submission(self, **values):
		doc = frappe.new_doc("LMS Assignment Submission")
		doc.update({"assignment": self.assignment.name, "member": self.student.name, "answer": "answer"})
		doc.update(values)
		return doc

	def test_max_marks_is_stored_with_two_decimal_places(self):
		assignment = frappe.get_doc("LMS Assignment", self.assignment.name)
		assignment.max_marks = 12.3456
		assignment.save()
		self.assertEqual(assignment.max_marks, 12.35)

	def _graded(self, marks, **values):
		doc = self._submission(**values).insert()
		grade_submission(doc.name, marks)
		return frappe.get_doc("LMS Assignment Submission", doc.name)

	def _stored(self, doc, field):
		return frappe.db.get_value("LMS Assignment Submission", doc.name, field)

	def test_a_grade_rounds_marks_to_two_places(self):
		doc = self._graded(17.256)
		self.assertEqual(doc.obtained_marks, 17.26)
		self.assertEqual(float(doc.max_marks), 20.0)

	def test_marks_above_the_maximum_are_refused(self):
		doc = self._submission().insert()
		with self.assertRaises(frappe.ValidationError):
			grade_submission(doc.name, 20.01)

	def test_negative_marks_are_refused(self):
		doc = self._submission().insert()
		with self.assertRaises(frappe.ValidationError):
			grade_submission(doc.name, -1)

	def test_without_max_marks_any_non_negative_marks_are_accepted(self):
		frappe.db.set_value("LMS Assignment", self.assignment.name, "max_marks", 0)
		doc = self._submission(obtained_marks=55).insert()
		self.assertEqual(doc.obtained_marks, 55)

	def test_a_learner_cannot_set_their_own_marks(self):
		frappe.set_user(self.student.name)
		with self.assertRaises(frappe.PermissionError):
			self._submission(obtained_marks=19).insert()
		doc = self._submission().insert()
		doc.obtained_marks = 19
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		self.assertEqual(self._stored(doc, "obtained_marks"), 0)

	def test_a_learner_save_keeps_the_graders_marks(self):
		frappe.set_user(self.student.name)
		doc = self._submission().insert()
		frappe.set_user("Administrator")
		grade_submission(doc.name, 15.5)
		frappe.set_user(self.student.name)
		doc = frappe.get_doc("LMS Assignment Submission", doc.name)
		doc.obtained_marks = 20
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		self.assertEqual(self._stored(doc, "obtained_marks"), 15.5)

	def test_max_marks_is_frozen_until_a_regrade(self):
		doc = self._graded(18)
		frappe.db.set_value("LMS Assignment", self.assignment.name, "max_marks", 25)
		doc.reload()
		doc.max_marks = 100  # a client value is ignored
		doc.comments = "<p>Note.</p>"
		doc.save()
		self.assertEqual(self._stored(doc, "max_marks"), 20)
		grade_submission(doc.name, 18)
		self.assertEqual(self._stored(doc, "max_marks"), 25)

	def test_an_ungraded_submission_follows_the_assignments_max_marks(self):
		doc = self._submission().insert()
		frappe.db.set_value("LMS Assignment", self.assignment.name, "max_marks", 25)
		doc.reload()
		doc.save()
		self.assertEqual(self._stored(doc, "max_marks"), 25)


class TestPassFromMarks(BaseTestUtils):
	"""With max_marks > 0 the status follows the marks and passing_percentage
	(spec-passing-percentage.md); with max_marks = 0 grading works as before."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("pass.student@example.com", "Pass", "Student", ["LMS Student"])
		cls.assignment = cls._create_assignment(title="Pass Marks Assignment")
		instructor = cls._create_user("pass.instructor@example.com", "Pass", "Instructor", ["Course Creator"])
		course = cls._create_course(title="Pass Marks Course", instructor=instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)

	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			"LMS Assignment", self.assignment.name, {"max_marks": 20, "passing_percentage": 40}
		)

	def _submission(self, **values):
		doc = frappe.new_doc("LMS Assignment Submission")
		doc.update({"assignment": self.assignment.name, "member": self.student.name, "answer": "answer"})
		doc.update(values)
		return doc.insert()

	def _status(self, doc):
		return frappe.db.get_value("LMS Assignment Submission", doc.name, "status")

	def test_the_status_follows_the_marks(self):
		doc = self._submission()
		for marks, status in ((8, "Pass"), (7.99, "Fail"), (0, "Fail"), (20, "Pass")):
			result = grade_submission(doc.name, marks)
			self.assertEqual((result["status"], self._status(doc)), (status, status), marks)

	def test_grading_at_zero_marks_grades_the_submission(self):
		doc = self._submission()
		grade_submission(doc.name, 0)
		self.assertEqual(self._status(doc), "Fail")
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", doc.name, "obtained_marks"), 0)

	def test_a_client_status_or_marks_is_ignored(self):
		doc = self._submission(status="Pass", obtained_marks=19)
		self.assertEqual((doc.status, doc.obtained_marks), ("Not Graded", 0))
		doc.status, doc.obtained_marks = "Pass", 19
		doc.save()
		self.assertEqual(self._status(doc), "Not Graded")

	def test_a_comment_save_leaves_the_submission_ungraded(self):
		doc = self._submission()
		doc.comments = "<p>Looks good so far.</p>"
		doc.save()
		self.assertEqual(self._status(doc), "Not Graded")

	def test_a_later_passing_percentage_change_doesnt_flip_a_grade(self):
		doc = self._submission()
		grade_submission(doc.name, 8)
		frappe.db.set_value("LMS Assignment", self.assignment.name, "passing_percentage", 50)
		doc.reload()
		doc.comments = "<p>Note.</p>"
		doc.save()
		self.assertEqual(self._status(doc), "Pass")
		grade_submission(doc.name, 8)
		self.assertEqual(self._status(doc), "Fail")

	def test_clear_evaluation(self):
		doc = self._submission()
		grade_submission(doc.name, 15)
		result = clear_evaluation(doc.name)
		self.assertEqual((result["status"], result["obtained_marks"]), ("Not Graded", 0))

	def test_a_learner_cannot_grade_or_clear(self):
		doc = self._submission()
		frappe.set_user(self.student.name)
		with self.assertRaises(frappe.PermissionError):
			grade_submission(doc.name, 20)
		with self.assertRaises(frappe.PermissionError):
			clear_evaluation(doc.name)

	def test_without_max_marks_a_grader_sets_pass_or_fail_by_hand(self):
		frappe.db.set_value("LMS Assignment", self.assignment.name, "max_marks", 0)
		doc = self._submission()
		self.assertEqual(self._status(doc), "Not Graded")
		doc.status = "Pass"
		doc.save()
		self.assertEqual(self._status(doc), "Pass")
		with self.assertRaises(frappe.ValidationError):
			grade_submission(doc.name, 5)

	def test_not_applicable_is_refused(self):
		frappe.db.set_value("LMS Assignment", self.assignment.name, "max_marks", 0)
		doc = self._submission()
		doc.status = "Not Applicable"
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_passing_percentage_must_be_within_0_and_100(self):
		assignment = frappe.get_doc("LMS Assignment", self.assignment.name)
		assignment.passing_percentage = 101
		with self.assertRaises(frappe.ValidationError):
			assignment.save()

	def test_status_from_marks(self):
		self.assertEqual(status_from_marks(7, 3.5, 50), "Pass")
		self.assertEqual(status_from_marks(7, 3.49, 50), "Fail")
		self.assertEqual(status_from_marks(10, 0, 0), "Pass")
		self.assertEqual(status_from_marks(6, 1.5, 50, "Passed", "Failed"), "Failed")


class TestExerciseMarks(BaseTestUtils):
	"""Auto-grading a programming exercise run: max_marks * passed / total, two
	decimal places."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.exercise = cls._make_exercise(max_marks=6)
		cls.untracked = cls._make_exercise(max_marks=0)
		cls.fractional = cls._make_exercise(max_marks=7.5)

	@classmethod
	def _make_exercise(cls, max_marks):
		exercise = frappe.new_doc("LMS Programming Exercise")
		exercise.update(
			{
				"title": f"Auto-grade {frappe.generate_hash(length=6)}",
				"problem_statement": "Return n*2",
				"language": "Python",
				"max_marks": max_marks,
			}
		)
		# compute_exercise_marks reads only max_marks; the case satisfies validation.
		exercise.append("test_cases", {"expected_output": "ok"})
		exercise.insert()
		return exercise

	def test_all_cases_passed_earns_full_marks(self):
		self.assertEqual(compute_exercise_marks(self.exercise.name, [{"status": "Passed"}] * 4), 6.0)

	def test_none_passed_scores_zero(self):
		self.assertEqual(compute_exercise_marks(self.exercise.name, [{"status": "Failed"}] * 4), 0.0)

	def test_a_partial_pass_is_rounded_to_two_places(self):
		exercise = self._make_exercise(max_marks=5)
		cases = [{"status": "Passed"}, {"status": "Passed"}, {"status": "Failed"}]
		self.assertEqual(compute_exercise_marks(exercise.name, cases), 3.33)

	def test_fractional_max_marks(self):
		cases = [{"status": "Passed"}, {"status": "Failed"}]
		self.assertEqual(compute_exercise_marks(self.fractional.name, cases), 3.75)

	def test_max_marks_zero_keeps_pass_fail_only(self):
		self.assertEqual(compute_exercise_marks(self.untracked.name, [{"status": "Passed"}] * 2), 0.0)

	def test_no_test_cases_scores_zero(self):
		self.assertEqual(compute_exercise_marks(self.exercise.name, []), 0.0)

	def test_only_passed_counts(self):
		cases = [{"status": s} for s in ("Passed", "Failed", "Pending", "", "Error")]
		self.assertEqual(compute_exercise_marks(self.exercise.name, cases), 1.2)

	def test_exercise_max_marks_is_stored_with_two_decimal_places(self):
		exercise = self._make_exercise(max_marks=9.876)
		self.assertEqual(exercise.max_marks, 9.88)

	def test_a_reviewer_cannot_set_marks_above_the_maximum(self):
		submission = frappe.new_doc("LMS Programming Exercise Submission")
		submission.update({"exercise": self.exercise.name, "member": "Administrator", "obtained_marks": 6.5})
		with self.assertRaises(frappe.ValidationError):
			submission.insert()

	def test_a_run_with_marks_passes_by_passing_percentage(self):
		frappe.db.set_value("LMS Programming Exercise", self.exercise.name, "passing_percentage", 50)
		half = [{"status": "Passed"}, {"status": "Passed"}, {"status": "Failed"}, {"status": "Failed"}]
		quarter = [{"status": "Passed"}, {"status": "Failed"}, {"status": "Failed"}, {"status": "Failed"}]
		self.assertEqual(exercise_status(self.exercise.name, half), "Passed")
		self.assertEqual(exercise_status(self.exercise.name, quarter), "Failed")

	def test_a_run_without_marks_needs_every_case_to_pass(self):
		self.assertEqual(exercise_status(self.untracked.name, [{"status": "Passed"}] * 3), "Passed")
		self.assertEqual(
			exercise_status(self.untracked.name, [{"status": "Passed"}, {"status": "Failed"}]), "Failed"
		)
		self.assertEqual(exercise_status(self.untracked.name, []), "Failed")
