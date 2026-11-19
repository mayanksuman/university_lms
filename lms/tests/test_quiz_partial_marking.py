# Copyright (c) 2026, FOSS United and Contributors
# See license.txt

import json

import frappe

from lms.lms.doctype.lms_quiz.lms_quiz import submit_quiz
from lms.lms.quiz_marks import MARKS_PRECISION, format_marks, round_marks, score_choice_answer
from lms.lms.test_helpers import BaseTestUtils


class TestScoreChoiceAnswer(BaseTestUtils):
	"""Unit coverage for the partial-credit rule. An MSQ can earn marks for a
	non-empty subset of correct options so long as nothing wrong is picked.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		msq = frappe.new_doc("LMS Question")
		msq.update(
			{
				"question": "Which prime numbers are below 10?",
				"type": "Choices",
				"option_1": "2",
				"is_correct_1": 1,
				"option_2": "3",
				"is_correct_2": 1,
				"option_3": "4",
				"option_4": "5",
				"is_correct_4": 1,
				"option_5": "6",
			}
		)
		msq.save()
		cls.msq = msq

		single = frappe.new_doc("LMS Question")
		single.update(
			{
				"question": "What is 2 + 2?",
				"type": "Choices",
				"option_1": "3",
				"option_2": "4",
				"is_correct_2": 1,
				"option_3": "5",
			}
		)
		single.save()
		cls.single = single

	def test_all_correct_selected_earns_full_marks(self):
		verdict, marks = score_choice_answer(self.msq.name, ["2", "3", "5"], 6)
		self.assertEqual((verdict, marks), (1, 6))

	def test_subset_of_correct_with_no_wrong_earns_partial_marks(self):
		# 2 of 3 correct, no wrong picks: 6 * 2 / 3 = 4.0.
		verdict, marks = score_choice_answer(self.msq.name, ["2", "3"], 6)
		self.assertEqual(verdict, 2)
		self.assertAlmostEqual(marks, 4.0)

	def test_one_correct_with_no_wrong_earns_proportional_marks(self):
		# 1 of 3 correct, no wrong picks: 6 * 1 / 3 = 2.0.
		verdict, marks = score_choice_answer(self.msq.name, ["5"], 6)
		self.assertEqual(verdict, 2)
		self.assertAlmostEqual(marks, 2.0)

	def test_any_wrong_pick_zeroes_the_score_even_with_correct_picks(self):
		verdict, marks = score_choice_answer(self.msq.name, ["2", "3", "4"], 6)
		self.assertEqual((verdict, marks), (0, 0))

	def test_empty_answer_scores_zero(self):
		verdict, marks = score_choice_answer(self.msq.name, [], 6)
		self.assertEqual((verdict, marks), (0, 0))

	def test_partial_marks_keep_fractional_share_on_odd_totals(self):
		# 5 marks, 3 correct options, 2 picked: 5 * 2 / 3 = 3.333...
		# Kept as a float rather than floored, rounded to MARKS_PRECISION (2) places.
		verdict, marks = score_choice_answer(self.msq.name, ["2", "3"], 5)
		self.assertEqual(verdict, 2)
		self.assertEqual(marks, 3.33)

	def test_single_correct_question_scores_full_or_zero_only(self):
		full = score_choice_answer(self.single.name, ["4"], 5)
		wrong = score_choice_answer(self.single.name, ["3"], 5)
		empty = score_choice_answer(self.single.name, [], 5)
		self.assertEqual(full, (1, 5))
		self.assertEqual(wrong, (0, 0))
		self.assertEqual(empty, (0, 0))


class TestProcessResultsAppliesPartialMarking(BaseTestUtils):
	"""End-to-end: submit a partially-correct MSQ answer and read the row back."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		question = frappe.new_doc("LMS Question")
		question.update(
			{
				"question": "Which are even?",
				"type": "Choices",
				"option_1": "1",
				"option_2": "2",
				"is_correct_2": 1,
				"option_3": "3",
				"option_4": "4",
				"is_correct_4": 1,
			}
		)
		question.save()
		cls.question = question

		quiz = frappe.new_doc("LMS Quiz")
		quiz.update(
			{
				"title": f"Partial marking {frappe.generate_hash(length=6)}",
				"passing_percentage": 70,
			}
		)
		quiz.append("questions", {"question": question.name, "marks": 6})
		quiz.save()
		cls.quiz = quiz

		# A second quiz that enables negative marking, to show it stays clear
		# of the partial-credit path.
		penal = frappe.new_doc("LMS Quiz")
		penal.update(
			{
				"title": f"Partial marking (neg) {frappe.generate_hash(length=6)}",
				"passing_percentage": 70,
				"enable_negative_marking": 1,
				"marks_to_cut": 2,
			}
		)
		penal.append("questions", {"question": question.name, "marks": 6})
		penal.save()
		cls.penal_quiz = penal

	def _submit(self, quiz_name, answer):
		results = [
			{
				"question_name": self.question.name,
				"question": "Which are even?",
				"question_type": "Choices",
				"answer": answer,
			}
		]
		return submit_quiz(quiz=quiz_name, results=json.dumps(results))

	def _row(self, submission_name):
		return frappe.db.get_value(
			"LMS Quiz Result",
			{"parent": submission_name, "question_name": self.question.name},
			["marks", "is_correct"],
			as_dict=True,
		)

	def test_full_marks_for_an_exact_match(self):
		response = self._submit(self.quiz.name, ["2", "4"])
		row = self._row(response["submission"])
		self.assertEqual((row.marks, row.is_correct), (6, 1))

	def test_partial_marks_for_one_of_two_correct_no_wrong(self):
		response = self._submit(self.quiz.name, ["2"])
		row = self._row(response["submission"])
		# 6 * 1 / 2 = 3.0. is_correct stays 0 to signal "not fully right"; the
		# marks row carries the partial credit.
		self.assertAlmostEqual(row.marks, 3.0)
		self.assertEqual(row.is_correct, 0)

	def test_zero_for_any_wrong_pick(self):
		response = self._submit(self.quiz.name, ["1", "2"])
		row = self._row(response["submission"])
		self.assertEqual((row.marks, row.is_correct), (0, 0))

	def test_negative_marking_applies_to_zero_and_not_to_partial(self):
		# Partial subset: still positive, not dragged below.
		partial_response = self._submit(self.penal_quiz.name, ["4"])
		partial_row = self._row(partial_response["submission"])
		self.assertAlmostEqual(partial_row.marks, 3.0)
		self.assertEqual(partial_row.is_correct, 0)

		# Wrong pick: negative marking kicks in.
		wrong_response = self._submit(self.penal_quiz.name, ["1"])
		wrong_row = self._row(wrong_response["submission"])
		self.assertAlmostEqual(wrong_row.marks, -2.0)
		self.assertEqual(wrong_row.is_correct, 0)

		# Empty answer: wrong for scoring purposes, so negative marking too.
		empty_response = self._submit(self.penal_quiz.name, [])
		empty_row = self._row(empty_response["submission"])
		self.assertAlmostEqual(empty_row.marks, -2.0)
		self.assertEqual(empty_row.is_correct, 0)


class TestMarksPrecision(BaseTestUtils):
	"""Marks are stored with at most MARKS_PRECISION (2) decimal places."""

	def test_round_marks(self):
		self.assertEqual(MARKS_PRECISION, 2)
		self.assertEqual(round_marks(2 / 3), 0.67)
		self.assertEqual(round_marks(None), 0)
		self.assertEqual(round_marks("1.23456"), 1.23)

	def test_format_marks_shows_at_most_two_places(self):
		self.assertEqual(format_marks(0.6667), "0.67")
		self.assertEqual(format_marks(2.5), "2.5")
		self.assertEqual(format_marks(3.0), "3")
		self.assertEqual(format_marks(None), "0")

	def _question(self, marks=1):
		question = frappe.new_doc("LMS Question")
		question.update(
			{
				"question": f"Which are odd? {frappe.generate_hash(length=6)}",
				"type": "Choices",
				"option_1": "1",
				"is_correct_1": 1,
				"option_2": "3",
				"is_correct_2": 1,
				"option_3": "5",
				"is_correct_3": 1,
				"option_4": "6",
				"marks": marks,
			}
		)
		question.save()
		return question

	def test_question_and_quiz_marks_are_rounded_on_save(self):
		question = self._question(marks=1.23456)
		self.assertEqual(question.marks, 1.23)

		quiz = frappe.new_doc("LMS Quiz")
		quiz.update(
			{
				"title": f"Precision {frappe.generate_hash(length=6)}",
				"passing_percentage": 50,
				"enable_negative_marking": 1,
				"marks_to_cut": 0.123456,
			}
		)
		quiz.append("questions", {"question": question.name, "marks": 2.004})
		quiz.save()
		self.assertEqual(quiz.questions[0].marks, 2.0)
		self.assertEqual(quiz.marks_to_cut, 0.12)
		self.assertEqual(quiz.total_marks, 2.0)

	def test_partial_credit_and_score_are_stored_to_two_places(self):
		question = self._question()
		quiz = frappe.new_doc("LMS Quiz")
		quiz.update({"title": f"Precision submit {frappe.generate_hash(length=6)}", "passing_percentage": 50})
		quiz.append("questions", {"question": question.name, "marks": 1})
		quiz.save()

		results = [{"question_name": question.name, "answer": ["1", "3"]}]
		response = submit_quiz(quiz=quiz.name, results=json.dumps(results))
		marks = frappe.db.get_value("LMS Quiz Result", {"parent": response["submission"]}, "marks")
		self.assertEqual(float(marks), 0.67)
		self.assertEqual(float(response["score"]), 0.67)
