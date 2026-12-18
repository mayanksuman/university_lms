"""Grading with a rubric, evaluated_on and the frozen max_marks (spec-assignment-rubric.md §5.2-§5.6)."""

import json

import frappe
from frappe.utils import add_days, now_datetime

from lms.lms.grading import clear_evaluation, grade_submission
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.batch_assessment_helpers import batch_with, set_batch_assessment
from lms.tests.test_rubric import TWENTY, rubric

SUBMISSION = "LMS Assignment Submission"
PICKS = [{"criterion": "c1", "level": "c1-high"}, {"criterion": "c2", "level": "c2-low", "comment": "Thin."}]


class TestRubricGrading(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.ta_a = user("rg.ta.a@example.com", "Asha", "Assistant", ["Batch Evaluator"])
		cls.ta_b = user("rg.ta.b@example.com", "Bilal", "Assistant", ["Batch Evaluator"])
		cls.student = user("rg.student@example.com", "Rg", "Student", ["LMS Student"])
		cls.assignment = cls._create_assignment(title="Rubric Grading Assignment")
		cls.assignment.reload()
		cls.assignment.set("authors", [{"author": u.name} for u in (cls.ta_a, cls.ta_b)])
		cls.assignment.save()
		course = cls._create_course(title="Rubric Grading Course", instructor="Administrator")
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)
		cls.batch = batch_with(
			cls.assignment.name,
			[cls.student.name],
			"Rubric Grading Batch",
			"Administrator",
			graders=[cls.ta_a.name, cls.ta_b.name],
		)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		doc = frappe.get_doc("LMS Assignment", self.assignment.name)
		doc.update(
			{"max_marks": 20, "passing_percentage": 50, "enable_scheduling": 0, "use_rubric": 1} | TWENTY
		)
		doc.save()
		frappe.set_user(self.student.name)
		sub = frappe.new_doc(SUBMISSION)
		sub.update({"assignment": self.assignment.name, "member": self.student.name, "answer": "answer"})
		self.name = sub.insert().name
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _grade(self, user="Administrator", picks=PICKS, **kw):
		frappe.set_user(user)
		return grade_submission(self.name, rubric_scores=picks, **kw)

	def _doc(self):
		return frappe.get_doc(SUBMISSION, self.name)

	def _rows(self):
		return json.loads(self._doc().rubric_scores or "[]")

	def _save(self, user, **values):
		frappe.set_user(user)
		doc = self._doc()
		doc.update(values)
		return doc.save()

	def _edit_rubric(self, **values):
		frappe.set_user("Administrator")
		doc = frappe.get_doc("LMS Assignment", self.assignment.name)
		doc.update(values)
		doc.save()

	def test_a_grade_stores_frozen_rows_in_rubric_order_and_the_marks(self):
		result = self._grade(picks=list(reversed(PICKS)))
		self.assertEqual((result["obtained_marks"], result["status"]), (16, "Pass"))
		rows = self._rows()
		self.assertEqual(
			[(r["criterion"], r["level"], r["marks"]) for r in rows],
			[("c1", "c1-high", 12), ("c2", "c2-low", 4)],
		)
		self.assertEqual(
			(rows[1]["comment"], rows[1]["level_label"], rows[1]["criterion_question"]),
			("Thin.", "c2-low", "Question c2"),
		)
		doc = self._doc()
		self.assertEqual((doc.evaluator, float(doc.max_marks)), ("Administrator", 20))
		self.assertTrue(doc.evaluated_on)

	def test_a_low_rubric_score_fails(self):
		low = [{"criterion": "c1", "level": "c1-low"}, {"criterion": "c2", "level": "c2-high"}]
		self.assertEqual(self._grade(picks=low)["status"], "Fail")  # 8 of 20 < 50%

	def test_a_grade_needs_one_current_level_per_criterion(self):
		cases = {
			"missing a criterion": PICKS[:1],
			"two rows for one criterion": PICKS + [{"criterion": "c1", "level": "c1-low"}],
			"another criterion's level": [{"criterion": "c1", "level": "c2-high"}, PICKS[1]],
			"a level not on the rubric": [{"criterion": "c1", "level": "gone"}, PICKS[1]],
			"an unknown criterion": PICKS + [{"criterion": "c9", "level": "x"}],
			"no picks": None,
		}
		for name, picks in cases.items():
			with self.subTest(name), self.assertRaises(frappe.ValidationError):
				self._grade(picks=picks)
		self.assertEqual(self._doc().status, "Not Graded")

	def test_typed_marks_are_ignored_while_the_rubric_is_on(self):
		self.assertEqual(self._grade(obtained_marks=20)["obtained_marks"], 16)

	def test_a_rubric_edit_leaves_a_graded_snapshot_until_the_regrade(self):
		self._grade()
		self._edit_rubric(
			**rubric(("c1", [("c1-low", 0), ("c1-high", 11)]), ("c2", [("c2-low", 5), ("c2-high", 9)]))
		)
		self.assertEqual([r["marks"] for r in self._rows()], [12, 4])
		self.assertEqual(self._grade()["obtained_marks"], 16)  # re-grade, same picks, current marks: 11 + 5

	def test_a_free_form_grade_after_the_rubric_is_off_drops_the_rows(self):
		self._grade()
		self._edit_rubric(use_rubric=0)
		frappe.set_user("Administrator")
		grade_submission(self.name, obtained_marks=9)
		self.assertEqual((self._rows(), float(self._doc().obtained_marks)), ([], 9))

	def test_a_save_changes_only_comments(self):
		self._grade(user=self.ta_a.name)
		rows = self._rows()
		rows[0].update(level="c1-low", marks=0, comment="Strong.")
		self._save(
			self.ta_a.name,
			rubric_scores=json.dumps(rows),
			comments="Overall fine",
			status="Fail",
			obtained_marks=1,
		)
		doc = self._doc()
		self.assertEqual(
			[(r["level"], r["comment"]) for r in self._rows()], [("c1-high", "Strong."), ("c2-low", "Thin.")]
		)
		self.assertEqual((doc.status, float(doc.obtained_marks), doc.comments), ("Pass", 16, "Overall fine"))

	def test_a_learner_cant_write_scores_or_evaluated_on(self):
		self._grade()
		before = self._doc()
		frappe.set_user(self.student.name)
		doc = self._doc()
		doc.rubric_scores = "[]"
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		doc = self._doc()  # the server's own fields are put back quietly
		doc.update({"evaluated_on": "2020-01-01 00:00:00", "max_marks": 99})
		doc.save()
		after = self._doc()
		self.assertEqual(
			(after.rubric_scores, after.evaluated_on, after.max_marks),
			(before.rubric_scores, before.evaluated_on, before.max_marks),
		)

	def test_before_close_picks_wait_and_comments_dont(self):
		self._grade(user=self.ta_a.name)
		end = add_days(now_datetime(), 2)
		set_batch_assessment(
			self.batch, self.assignment.name, schedule_start=add_days(end, -30), schedule_end=end
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Grading opens"):
			self._grade(user=self.ta_a.name, picks=[PICKS[0], {"criterion": "c2", "level": "c2-high"}])
		rows = self._rows()
		rows[1]["comment"] = "Revised."
		self._save(self.ta_a.name, rubric_scores=json.dumps(rows))
		self.assertEqual(self._rows()[1]["comment"], "Revised.")

	def test_another_ta_cant_change_a_pick_or_a_criterion_comment(self):
		self._grade(user=self.ta_a.name)
		with self.assertRaisesRegex(frappe.PermissionError, "graded by"):
			self._grade(user=self.ta_b.name, picks=[PICKS[0], {"criterion": "c2", "level": "c2-high"}])
		rows = self._rows()
		rows[0]["comment"] = "Mine now."
		with self.assertRaisesRegex(frappe.PermissionError, "graded by"):
			self._save(self.ta_b.name, rubric_scores=json.dumps(rows))

	def test_a_clear_drops_the_rows_and_resets_the_record(self):
		self._grade()
		self._save("Administrator", comments="Keep me", evaluator_annotations='{"1": []}')
		frappe.db.set_value("LMS Assignment", self.assignment.name, {"use_rubric": 0, "max_marks": 30})
		clear_evaluation(self.name)
		doc = self._doc()
		self.assertEqual(
			(doc.status, doc.rubric_scores, doc.evaluator, doc.evaluated_on, float(doc.max_marks)),
			("Not Graded", None, None, None, 30),
		)
		self.assertEqual((doc.comments, doc.evaluator_annotations), ("Keep me", '{"1": []}'))

	def test_evaluated_on_moves_with_the_evaluation_only(self):
		self._grade()
		stamp = self._doc().evaluated_on
		self._save("Administrator", evaluator_annotations='{"2": []}')
		frappe.set_user(self.student.name)
		self._doc().save()
		self.assertEqual(self._doc().evaluated_on, stamp)
		frappe.db.set_value(SUBMISSION, self.name, "evaluated_on", "2020-01-01 00:00:00")
		self._save("Administrator", comments="New overall comment")
		self.assertNotEqual(str(self._doc().evaluated_on), "2020-01-01 00:00:00")

	def test_without_max_marks_the_dropdowns_not_graded_drops_the_rows(self):
		self._grade()
		frappe.db.set_value("LMS Assignment", self.assignment.name, {"use_rubric": 0, "max_marks": 0})
		self._save("Administrator", status="Not Graded")
		doc = self._doc()
		self.assertEqual(
			(doc.rubric_scores, doc.evaluator, doc.evaluated_on, float(doc.max_marks)), (None, None, None, 0)
		)
