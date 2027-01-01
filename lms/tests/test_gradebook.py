import json

import frappe

from lms.lms.gradebook import (
	EXTERNAL,
	GRADING,
	get_gradebook,
	get_grading,
	get_my_marks,
	save_external_assessments,
	save_grade_groups,
	save_grading,
	upload_external_marks,
)
from lms.lms.student_view import enroll_self
from lms.tests import test_batch_assessment as batches
from lms.tests.test_batch_assessment import ASSIGNMENT, HOUR, QUIZ

GRADES = [
	{"grade": "A", "grade_point": 10, "is_fail": False, "min_marks": 80},
	{"grade": "B", "grade_point": 8, "is_fail": False, "min_marks": 50},
	{"grade": "F", "grade_point": 0, "is_fail": True, "min_marks": 0},
]


class TestGradebook(batches.BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(ASSIGNMENT, self.assignment, "max_marks", 10)
		self._create_batch_enrollment(self.other_student, self.batch)
		self.row = frappe.db.get_value("LMS Assessment", {"parent": self.batch})
		frappe.set_user(self.instructor)

	def graded(self, student, status, marks=0, batch=None):
		return frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": self.assignment,
				"member": student,
				"batch": batch or self.batch,
				"status": status,
				"obtained_marks": marks,
			}
		).db_insert()

	def enrollment(self, student):
		return frappe.db.get_value("LMS Batch Enrollment", {"batch": self.batch, "member": student})

	def another_batch(self):
		frappe.set_user("Administrator")
		batch = self.batch_of(self.student)
		frappe.set_user(self.instructor)
		return batch

	def assessment(self, answer):
		return answer["assessments"][0]

	def test_marks_are_those_of_this_batch_and_keep_ng_apart_from_0(self):
		self.graded(self.student, "Not Graded")
		self.graded(self.other_student, "Fail", 0)
		other = self.another_batch()
		self.graded(self.student, "Pass", 9, batch=other)
		answer = get_gradebook(self.batch)
		marks = answer["marks"][self.row]
		self.assertEqual(marks[self.enrollment(self.student)]["state"], "not_graded")
		self.assertIsNone(marks[self.enrollment(self.student)]["obtained"])
		self.assertEqual(marks[self.enrollment(self.other_student)]["obtained"], 0)
		self.assertEqual(self.assessment(answer)["max_marks"], 10)
		self.assertNotIn(self.student, json.dumps(answer, default=str))

	def test_staff_previewing_the_batch_are_no_learners(self):
		enroll_self("LMS Batch", self.batch)
		self.graded(self.instructor, "Pass", 5)
		answer = get_gradebook(self.batch)
		self.assertEqual(len(answer["students"]), 2)
		self.assertFalse(self.assessment(answer)["in_play"])

	def test_missed_work_counts_once_anyone_is_graded_or_the_window_closes(self):
		self.assertFalse(self.assessment(get_gradebook(self.batch))["in_play"])
		self.set(schedule_end=frappe.utils.now_datetime() - HOUR)
		self.assertTrue(self.assessment(get_gradebook(self.batch))["in_play"])

	def test_a_quiz_counts_its_best_attempt_and_waits_for_open_ended_marking(self):
		frappe.set_user("Administrator")
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {frappe.generate_hash(length=6)}").name
		batch = self.batch_of(self.student, doctype=QUIZ, name=quiz)
		attempts = []
		for score in (4, 9, 9, 2):
			attempts.append(
				frappe.get_doc(
					doctype="LMS Quiz Submission",
					quiz=quiz,
					member=self.student,
					batch=batch,
					score=score,
					score_out_of=10,
				)
			)
			attempts[-1].db_insert()
			frappe.db.set_value(
				"LMS Quiz Submission",
				attempts[-1].name,
				"creation",
				frappe.utils.add_days(None, len(attempts)),
			)

		def mark():
			(row,) = get_gradebook(batch)["marks"].values()
			(mark,) = row.values()
			return mark

		self.assertEqual((mark()["obtained"], mark()["maximum"]), (9, 10))
		frappe.get_doc(
			doctype="LMS Quiz Result",
			parent=attempts[2].name,
			parenttype="LMS Quiz Submission",
			parentfield="result",
			question_type="Open Ended",
		).db_insert()
		self.assertEqual(mark()["state"], "not_graded")

	def test_a_learner_gets_their_own_marks_and_no_grades(self):
		self.graded(self.other_student, "Pass", 7)
		save_grading(self.batch, GRADES)
		frappe.set_user(self.student)
		answer = get_my_marks(self.batch)
		self.assertEqual(answer["marks"], {self.row: {}})
		self.assertTrue(self.assessment(answer)["in_play"])
		self.assertNotIn("grades", json.dumps(answer, default=str))
		frappe.set_user(self.ta)
		with self.assertRaises(frappe.PermissionError):
			get_my_marks(self.batch)

	def test_only_the_batchs_editors_use_the_gradebook(self):
		for user in (self.ta, self.student):
			frappe.set_user(user)
			for call in (
				lambda: get_gradebook(self.batch),
				lambda: get_grading(self.batch),
				lambda: save_grading(self.batch, GRADES),
				lambda: save_grade_groups(self.batch, [], {}),
				lambda: save_external_assessments(self.batch, []),
				lambda: upload_external_marks(self.batch, "any", {}),
			):
				with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
					call()

	def test_weights_total_100_over_groups_with_assessments(self):
		mapping = {self.row: "Work"}
		for groups in (
			[{"name": "Work", "weight": 90}],
			[{"name": "Work", "weight": 50}, {"name": "work", "weight": 50}],
			[{"name": "Work", "weight": 60}, {"name": "Empty", "weight": 40}],
			[{"name": "Other", "weight": 100}],
			[{"name": "Work", "weight": 100, "best_of": -1}],
		):
			with self.subTest(groups=groups), self.assertRaises(frappe.ValidationError):
				save_grade_groups(self.batch, groups, mapping)
		save_grade_groups(self.batch, [{"name": "Work", "weight": 100, "best_of": 1}], mapping)
		answer = get_gradebook(self.batch)
		self.assertEqual(answer["groups"], [{"name": "Work", "weight": 100, "best_of": 1}])
		self.assertEqual(self.assessment(answer)["group"], "Work")

	def test_a_changed_grade_list_reopens_the_scale(self):
		for grades in (
			[dict(row, is_fail=False) for row in GRADES],
			[GRADES[0], GRADES[2], GRADES[1]],
			[GRADES[0], dict(GRADES[1], grade=GRADES[0]["grade"]), *GRADES[2:]],
			[dict(GRADES[0], is_fail=True), *GRADES[1:]],
			[dict(GRADES[0], min_marks=40), *GRADES[1:]],
		):
			with self.subTest(grades=grades), self.assertRaises(frappe.ValidationError):
				save_grading(self.batch, grades, scale_method="Custom")
		with self.assertRaisesRegex(frappe.ValidationError, "Choose a scale"):
			save_grading(self.batch, GRADES, finalize=True)
		save_grading(self.batch, GRADES, scale_method="Custom", finalize=True)
		self.assertTrue(get_grading(self.batch)["finalized"])
		save_grading(self.batch, [dict(GRADES[0], grade="A+"), *GRADES[1:]], "Custom", finalize=True)
		self.assertFalse(get_grading(self.batch)["finalized"])

	def test_external_marks_are_all_saved_or_none(self):
		save_external_assessments(self.batch, [{"title": "Mid-term", "max_marks": 50}])
		exam = get_grading(self.batch)["external"][0]["name"]
		mine, theirs = self.enrollment(self.student), self.enrollment(self.other_student)
		with self.assertRaises(frappe.ValidationError):
			upload_external_marks(self.batch, exam, {mine: 40, theirs: 51})
		self.assertEqual(get_gradebook(self.batch)["marks"][exam], {})
		upload_external_marks(self.batch, exam, {mine: 40, theirs: 0})
		upload_external_marks(self.batch, exam, {mine: None})
		marks = get_gradebook(self.batch)["marks"][exam]
		self.assertEqual({key: mark["obtained"] for key, mark in marks.items()}, {theirs: 0})
		other = self.another_batch()
		with self.assertRaises(frappe.ValidationError):
			upload_external_marks(other, exam, {})
		with self.assertRaisesRegex(frappe.ValidationError, "no longer in this batch"):
			upload_external_marks(self.batch, exam, {"someone-else": 1})
		for bad in ({"title": " ", "max_marks": 5}, {"title": "Final", "max_marks": 0}, {"name": "x"}):
			with self.subTest(exam=bad), self.assertRaises(frappe.ValidationError):
				save_external_assessments(self.batch, [bad])
		save_external_assessments(self.batch, [])  # left out: deleted with its marks
		self.assertFalse(frappe.db.exists("LMS External Assessment", exam))
		self.assertFalse(frappe.db.exists("LMS External Mark", {"parent": exam}))

	def test_deleting_the_batch_deletes_its_gradebook(self):
		save_grading(self.batch, GRADES)
		save_external_assessments(self.batch, [{"title": "Mid-term", "max_marks": 50}])
		frappe.set_user("Administrator")
		frappe.delete_doc("LMS Batch", self.batch)
		self.assertFalse(frappe.db.exists(GRADING, self.batch))
		self.assertFalse(frappe.db.exists(EXTERNAL, {"batch": self.batch}))
