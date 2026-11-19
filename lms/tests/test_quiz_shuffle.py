# Copyright (c) 2026, FOSS United and Contributors
# See license.txt

import json
import unittest

import frappe

from lms.lms.doctype.lms_quiz.lms_quiz import submit_quiz
from lms.lms.quiz_shuffle import (
	_remember_attempt_order,
	fisher_yates,
	new_seed,
	splitmix32,
	start_quiz_attempt,
)
from lms.lms.test_helpers import BaseTestUtils


class TestSplitMix32(unittest.TestCase):
	"""Pin the PRNG output. Any change to the constants or shifts breaks this.

	Reason the pin matters: LMS Quiz Submission.attempt_order is the source of
	truth for replay, so the generator is only ever consulted at attempt start.
	But a drift still means tests, fixtures and audits that record expected
	orders stop matching, and the only warning sign is this file.
	"""

	def test_first_eight_outputs_from_seed_zero(self):
		rand = splitmix32(0)
		self.assertEqual(
			[next(rand) for _ in range(8)],
			[
				0x92CA2F0E,
				0x3CD6E3F3,
				0x1B147DCC,
				0x4C081DBF,
				0x487981AB,
				0xDB408C9D,
				0x78BC1B8F,
				0xD83072E5,
			],
		)

	def test_outputs_are_32_bit_unsigned(self):
		rand = splitmix32(0xDEADBEEF)
		for _ in range(32):
			value = next(rand)
			self.assertGreaterEqual(value, 0)
			self.assertLess(value, 1 << 32)

	def test_fisher_yates_is_deterministic_by_seed(self):
		# A retake must draw a different seed; the same seed must replay.
		original = list(range(5))
		first = fisher_yates(original, splitmix32(42))
		second = fisher_yates(original, splitmix32(42))
		third = fisher_yates(original, splitmix32(43))
		self.assertEqual(first, second)
		self.assertNotEqual(first, third)
		self.assertEqual(sorted(first), original)

	def test_new_seed_is_32_bit(self):
		for _ in range(16):
			seed = new_seed()
			self.assertGreaterEqual(seed, 0)
			self.assertLess(seed, 1 << 32)


class TestStartQuizAttempt(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.member = cls._create_user(
			"shuffle-learner@example.com",
			"Shuffle",
			"Learner",
			["LMS Student"],
		)

		cls.questions = []
		for i in range(1, 5):
			q = frappe.new_doc("LMS Question")
			q.update(
				{
					"question": f"Which of these is {i}?",
					"type": "Choices",
					"option_1": f"q{i}-A",
					"is_correct_1": 1,
					"option_2": f"q{i}-B",
					"option_3": f"q{i}-C",
				}
			)
			q.save()
			cls.questions.append(q)

		cls.shuffled_quiz = cls._make_quiz(shuffle_questions=1)
		cls.plain_quiz = cls._make_quiz(shuffle_questions=0)

	@classmethod
	def _make_quiz(cls, **settings):
		quiz = frappe.new_doc("LMS Quiz")
		quiz.update({"title": f"Shuffle test {frappe.generate_hash(length=6)}", "passing_percentage": 70})
		quiz.update(settings)
		for q in cls.questions:
			quiz.append("questions", {"question": q.name, "marks": 5})
		quiz.save()
		return quiz

	def test_returns_empty_when_shuffle_is_off(self):
		result = start_quiz_attempt(self.plain_quiz.name)
		self.assertEqual(result["question_order"], [])
		self.assertEqual(result["option_orders"], {})

	def test_returns_a_full_permutation_of_the_question_names(self):
		result = start_quiz_attempt(self.shuffled_quiz.name)
		expected_names = {q.name for q in self.questions}
		self.assertEqual(set(result["question_order"]), expected_names)
		self.assertEqual(len(result["question_order"]), len(self.questions))

	def test_each_mcq_gets_an_option_order_over_its_populated_slots(self):
		result = start_quiz_attempt(self.shuffled_quiz.name)
		# Every question in this fixture has three options in slots 1, 2, 3.
		for q in self.questions:
			order = result["option_orders"].get(q.name)
			self.assertIsNotNone(order)
			self.assertEqual(sorted(order), [1, 2, 3])

	def test_two_calls_produce_different_orders(self):
		# Not strictly guaranteed by randomness, but with 4 questions and three
		# 3-option permutations each, a collision would have to occur every call
		# of this test — overwhelmingly indicates a seed that is not refreshed.
		seen = {tuple(start_quiz_attempt(self.shuffled_quiz.name)["question_order"]) for _ in range(8)}
		self.assertGreater(len(seen), 1)


class TestSubmitQuizPersistsAttemptOrder(BaseTestUtils):
	"""Runs as Administrator: access control lives in can_access_quiz and is
	covered by its own tests. These cover the server-kept order reaching the
	submission."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		question = frappe.new_doc("LMS Question")
		question.update(
			{
				"question": "Pick one",
				"type": "Choices",
				"option_1": "yes",
				"is_correct_1": 1,
				"option_2": "no",
			}
		)
		question.save()
		cls.question = question

		quiz = frappe.new_doc("LMS Quiz")
		quiz.update(
			{
				"title": f"Submit shuffle {frappe.generate_hash(length=6)}",
				"passing_percentage": 70,
				"shuffle_questions": 1,
			}
		)
		quiz.append("questions", {"question": question.name, "marks": 5})
		quiz.save()
		cls.quiz = quiz

	def _results(self):
		return [
			{
				"question_name": self.question.name,
				"question": "Pick one",
				"question_type": "Choices",
				"answer": ["yes"],
			}
		]

	def test_the_drawn_order_is_stored_on_the_submission(self):
		order = start_quiz_attempt(self.quiz.name)
		response = submit_quiz(quiz=self.quiz.name, results=json.dumps(self._results()))
		stored = frappe.db.get_value("LMS Quiz Submission", response["submission"], "attempt_order")
		self.assertTrue(stored)
		self.assertEqual(json.loads(stored), json.loads(frappe.as_json(order)))

	def test_the_order_is_used_once(self):
		start_quiz_attempt(self.quiz.name)
		submit_quiz(quiz=self.quiz.name, results=json.dumps(self._results()))
		second = submit_quiz(quiz=self.quiz.name, results=json.dumps(self._results()))
		self.assertFalse(frappe.db.get_value("LMS Quiz Submission", second["submission"], "attempt_order"))

	def test_a_retake_stores_the_latest_order(self):
		start_quiz_attempt(self.quiz.name)
		latest = start_quiz_attempt(self.quiz.name)
		response = submit_quiz(quiz=self.quiz.name, results=json.dumps(self._results()))
		stored = frappe.db.get_value("LMS Quiz Submission", response["submission"], "attempt_order")
		self.assertEqual(json.loads(stored)["seed"], latest["seed"])

	def test_submit_without_a_drawn_order_leaves_the_field_empty(self):
		frappe.db.delete("LMS Quiz Attempt Order", {"quiz": self.quiz.name, "member": frappe.session.user})
		response = submit_quiz(quiz=self.quiz.name, results=json.dumps(self._results()))
		self.assertFalse(frappe.db.get_value("LMS Quiz Submission", response["submission"], "attempt_order"))

	def test_one_kept_order_per_learner_and_quiz(self):
		start_quiz_attempt(self.quiz.name)
		start_quiz_attempt(self.quiz.name)
		self.assertEqual(
			frappe.db.count(
				"LMS Quiz Attempt Order", {"quiz": self.quiz.name, "member": frappe.session.user}
			),
			1,
		)

	def test_learners_keep_separate_orders(self):
		other = self._create_user("shuffle-other@example.com", "Other", "Learner", ["LMS Student"])
		mine = start_quiz_attempt(self.quiz.name)
		# Another learner's attempt of the same quiz, kept at the same time.
		frappe.set_user(other.name)
		_remember_attempt_order(self.quiz.name, frappe.as_json({"seed": 1}))
		frappe.set_user("Administrator")
		response = submit_quiz(quiz=self.quiz.name, results=json.dumps(self._results()))
		stored = frappe.db.get_value("LMS Quiz Submission", response["submission"], "attempt_order")
		self.assertEqual(json.loads(stored)["seed"], mine["seed"])
		self.assertEqual(
			frappe.db.count("LMS Quiz Attempt Order", {"quiz": self.quiz.name, "member": other.name}), 1
		)
