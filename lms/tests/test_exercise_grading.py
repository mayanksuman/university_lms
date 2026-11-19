# fork: a programming exercise submission is graded on the server on every test case,
# as upstream grades it; the learner sees a hidden case's input, never its answer, and
# their submission's row for it holds its input and verdict only; staff get the program's
# output (lms/lms/exercise_grading.py).
from unittest.mock import patch

import frappe

from lms.lms.api import create_programming_exercise_submission
from lms.lms.test_helpers import BaseTestUtils


class ExerciseGradingBase(BaseTestUtils):
	"""The fixtures: a course placing each exercise, and a learner enrolled in it."""

	def setUp(self):
		super().setUp()
		h = frappe.generate_hash(length=8)
		instructor = self._create_user(
			f"eg-instr-{h}@example.com", "EG", "Instructor", roles=["Course Creator"]
		)
		self.course = self._create_course(title=f"EG Course {h}", instructor=instructor.name)
		self.student = self._create_user(
			f"eg-student-{h}@example.com", "EG", "Student", roles=["LMS Student"], user_type="Website User"
		)
		self._create_enrollment(self.student.name, self.course.name)

	def _exercise(self, cases, max_marks=10):
		exercise = frappe.get_doc(
			{
				"doctype": "LMS Programming Exercise",
				"title": frappe.generate_hash(length=8),
				"language": "Python",
				"problem_statement": "<p>Add two integers.</p>",
				"max_marks": max_marks,
				"test_cases": cases,
			}
		).insert()
		self._place_in_lesson(self.course.name, "LMS Programming Exercise", exercise.name)
		return exercise

	def _submit(self, exercise, outputs):
		frappe.set_user(self.student.name)
		try:
			with patch("lms.lms.api.run_test_cases", return_value=outputs) as runner:
				name = create_programming_exercise_submission(exercise.name, "new", "print(input())")
		finally:
			frappe.set_user("Administrator")
		return frappe.get_doc("LMS Programming Exercise Submission", name), runner.call_args.args[2]


class TestExerciseGrading(ExerciseGradingBase):
	def test_a_submission_runs_and_is_marked_on_every_case(self):
		exercise = self._exercise(
			[
				{"input": "2 3", "expected_output": "5", "hidden": 0},
				{"input": "0 0", "expected_output": "0", "hidden": 1},
				{"input": "4 4", "expected_output": "8", "hidden": 1},
			]
		)
		stored, ran = self._submit(exercise, ["5", "0", "9"])

		self.assertEqual([case.input for case in ran], ["2 3", "0 0", "4 4"])
		self.assertEqual([row.status for row in stored.test_cases], ["Passed", "Passed", "Failed"])
		self.assertEqual(stored.obtained_marks, 6.67)

	def test_a_hidden_row_holds_its_input_and_verdict_only(self):
		exercise = self._exercise(
			[
				{"input": "2 3", "expected_output": "5", "hidden": 0},
				{"input": "0 0", "expected_output": "0", "hidden": 1},
			]
		)
		# A passing program's output is the answer, so it stays out of the learner's row.
		stored, _ran = self._submit(exercise, ["5", "0"])

		row = stored.test_cases[1]
		self.assertEqual(row.status, "Passed")
		self.assertEqual((row.input, row.output, row.expected_output), ("0 0", None, None))

	def test_a_learner_gets_a_hidden_input_but_no_answer(self):
		from lms.lms.api import get_programming_exercise

		exercise = self._exercise(
			[
				{"input": "2 3", "expected_output": "5", "hidden": 0},
				{"input": "0 0", "expected_output": "0", "hidden": 1},
			]
		)
		frappe.set_user(self.student.name)
		try:
			visible, hidden = get_programming_exercise(exercise.name)["test_cases"]
		finally:
			frappe.set_user("Administrator")
		self.assertEqual((visible["input"], visible["expected_output"]), ("2 3", "5"))
		self.assertEqual((hidden["input"], hidden["expected_output"], hidden["hidden"]), ("0 0", None, 1))
		# The author sees the whole case.
		self.assertEqual(get_programming_exercise(exercise.name)["test_cases"][1]["expected_output"], "0")

	def test_the_document_api_gives_a_learner_inputs_but_no_answer(self):
		# Answers are permlevel 1, which learners lack, so Frappe's own routes (document
		# reads, lists, reports) carry the inputs only.
		exercise = self._exercise(
			[
				{"input": "2 3", "expected_output": "5", "hidden": 0},
				{"input": "0 0", "expected_output": "0", "hidden": 1},
			]
		)
		frappe.set_user(self.student.name)
		try:
			cases = frappe.get_attr("frappe.client.get")("LMS Programming Exercise", exercise.name)[
				"test_cases"
			]
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(
			[(case.get("input"), case.get("expected_output")) for case in cases],
			[("2 3", None), ("0 0", None)],
		)


class TestHiddenOutputsForStaff(ExerciseGradingBase):
	"""The hidden cases' outputs, kept out of the learner's rows, reach staff only."""

	def setUp(self):
		super().setUp()
		self.exercise = self._exercise(
			[
				{"input": "2 3", "expected_output": "5", "hidden": 0},
				{"input": "0 0", "expected_output": "0", "hidden": 1},
				{"input": "4 4", "expected_output": "8", "hidden": 1},
			]
		)
		self.stored, _ran = self._submit(self.exercise, ["5", "0 0", "8"])

	def test_staff_get_every_graded_case_whole(self):
		from lms.lms.exercise_grading import get_graded_cases

		rows = get_graded_cases(self.stored.name)  # as Administrator

		self.assertEqual(
			[(r["input"], r["expected_output"], r["output"], r["status"]) for r in rows],
			[("2 3", "5", "5", "Passed"), ("0 0", "0", "0 0", "Failed"), ("4 4", "8", "8", "Passed")],
		)

	def test_the_learner_is_refused_their_graded_cases(self):
		from lms.lms.exercise_grading import get_graded_cases

		frappe.set_user(self.student.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				get_graded_cases(self.stored.name)
			# Nor can they read the store itself.
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc("LMS Hidden Case Output", self.stored.name).check_permission("read")
		finally:
			frappe.set_user("Administrator")

	def test_a_resubmission_replaces_the_outputs(self):
		from lms.lms.api import update_exercise_submission
		from lms.lms.exercise_grading import get_graded_cases

		frappe.set_user(self.student.name)
		try:
			with patch("lms.lms.api.run_test_cases", return_value=["5", "0", "8"]):
				update_exercise_submission(self.stored.name, "print(1)")
		finally:
			frappe.set_user("Administrator")

		self.assertEqual([r["output"] for r in get_graded_cases(self.stored.name)], ["5", "0", "8"])

	def test_deleting_the_submission_deletes_its_outputs(self):
		self.assertTrue(frappe.db.exists("LMS Hidden Case Output", self.stored.name))
		frappe.delete_doc("LMS Programming Exercise Submission", self.stored.name, force=True)
		self.assertFalse(frappe.db.exists("LMS Hidden Case Output", self.stored.name))
