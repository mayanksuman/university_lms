import io
import json
import zipfile

import frappe

from lms.lms.course_transfer.import_assessments import create_main_assessment_docs
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_submission,
	grade_submission,
	save_own_submission,
)
from lms.tests.test_batch_assessment import BatchAssessmentCase


def criterion(key, *marks):
	levels = [{"key": f"{key}{n}", "label": f"L{n}", "description": "Does this", "marks": n} for n in marks]
	return {"key": key, "question": f"How is {key}?", "description": "", "levels": levels}


class TestRubric(BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		self.use({"criteria": [criterion("style", 0, 2, 4), criterion("logic", 0, 6)]})
		frappe.set_user(self.student)
		self.submission = save_own_submission(self.assignment, "Mine")
		frappe.set_user("Administrator")

	def use(self, rubric, max_marks=10):
		doc = frappe.get_doc("LMS Assignment", self.assignment)
		doc.update({"use_rubric": 1, "rubric": rubric, "max_marks": max_marks, "passing_percentage": 50})
		doc.save()

	def grade(self, status="Pass", comments=None, **picks):
		frappe.set_user(self.ta)
		rows = [
			{"criterion": key, "level": f"{key}{marks}", "comment": "Hm", "marks": 99}
			for key, marks in picks.items()
		]
		grade_submission(self.submission, status, comments, 99, json.dumps(rows))
		return self.shown()

	def shown(self):
		shown = get_submission(self.submission)
		return shown.status, shown.obtained_marks, json.loads(shown.rubric_scores or "[]")

	def test_the_rubric_must_be_whole_and_add_up(self):
		for rubric, message in (
			({"criteria": []}, "Add a criterion"),
			({"criteria": [criterion("style", 4)]}, "at least 2 levels"),
			({"criteria": [criterion("style", 0, 4)]}, "adds up to 4 but max marks is 10"),
			({"criteria": [criterion("style", 0, 5), criterion("style", 0, 5)]}, "its own key"),
			({"criteria": [criterion("style", 0, 10) | {"question": " "}]}, "needs a question"),
			({"criteria": [criterion("style", -1, 10)]}, "needs a label, a description and marks"),
			("[1]", "malformed"),
		):
			with self.subTest(message=message), self.assertRaisesRegex(frappe.ValidationError, message):
				self.use(rubric)

	def test_the_picks_set_the_marks_and_the_grade(self):
		for picks in ({"style": 2}, {"style": 2, "logic": 5}):
			with self.subTest(picks=picks), self.assertRaisesRegex(frappe.ValidationError, "Pick"):
				self.grade(**picks)
		status, marks, rows = self.grade(style=4, logic=0)
		self.assertEqual((status, marks), ("Fail", 4))
		self.assertEqual([row["marks"] for row in rows], [4, 0])
		self.assertEqual(rows[0]["criterion_question"], "How is style?")
		self.assertEqual(self.grade(style=2, logic=6)[:2], ("Pass", 8))
		self.assertEqual(self.grade("Not Graded"), ("Not Graded", 0, []))

	def test_an_edited_rubric_changes_no_grade_given(self):
		given = self.grade(style=2, logic=6)
		frappe.set_user("Administrator")
		self.use({"criteria": [criterion("effort", 0, 20)]}, max_marks=20)
		frappe.set_user(self.ta)
		doc = frappe.get_doc("LMS Assignment Submission", self.submission)
		grade_submission(self.submission, "Pass", "Only a comment", 8, doc.rubric_scores)
		self.assertEqual(self.shown(), given)
		self.assertEqual(get_submission(self.submission).max_marks, 10)

	def test_a_course_export_carries_the_rubric(self):
		frappe.set_user("Administrator")
		data = frappe.get_doc("LMS Assignment", self.assignment).as_dict()
		data.update(name=f"{self.assignment}-copy", title="Copied")
		with zipfile.ZipFile(io.BytesIO(), "w") as archive:
			archive.writestr("assessments/a.json", frappe.as_json(data))
			[copy] = create_main_assessment_docs(archive, {}).values()
		copied = frappe.get_doc("LMS Assignment", copy)
		self.assertEqual((copied.use_rubric, copied.max_marks), (1, 10))
		self.assertEqual(json.loads(copied.rubric), json.loads(data.rubric))
