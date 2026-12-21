"""A quiz submit that loses a deadlock is run again (lms/lms/deadlock_retry.py)."""

import json
from unittest.mock import patch

import frappe

from lms.lms.deadlock_retry import ATTEMPTS, retry_on_deadlock
from lms.lms.doctype.lms_quiz import lms_quiz
from lms.lms.test_helpers import BaseTestUtils


class TestDeadlockRetry(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		question = frappe.new_doc("LMS Question")
		question.update(
			{"question": "Two?", "type": "Choices", "option_1": "1", "option_2": "2", "is_correct_2": 1}
		)
		question.save()
		cls.question = question.name
		quiz = frappe.new_doc("LMS Quiz")
		quiz.update({"title": f"Deadlock retry {frappe.generate_hash(length=6)}", "passing_percentage": 50})
		quiz.append("questions", {"question": question.name, "marks": 2})
		quiz.save()
		cls.quiz = quiz.name

	def _submit(self):
		results = [
			{"question_name": self.question, "question": "Two?", "question_type": "Choices", "answer": ["2"]}
		]
		return lms_quiz.submit_quiz(quiz=self.quiz, results=json.dumps(results))

	def _deadlocks(self, times):
		"""create_submission loses a deadlock `times` times, then saves as usual."""
		real, calls = lms_quiz.create_submission, []

		def flaky(*args, **kwargs):
			calls.append(1)
			if len(calls) <= times:
				raise frappe.QueryDeadlockError("1213")
			return real(*args, **kwargs)

		return patch.object(lms_quiz, "create_submission", flaky), calls

	def _count(self):
		return frappe.db.count("LMS Quiz Submission", {"quiz": self.quiz})

	def test_a_submit_that_loses_a_deadlock_is_saved_on_a_later_try(self):
		before = self._count()
		flaky, calls = self._deadlocks(ATTEMPTS - 1)
		# The rollback is the real one's job; here it would undo the test's own fixtures.
		with flaky, patch.object(frappe.db, "rollback") as rollback, patch("time.sleep"):
			result = self._submit()
		self.assertEqual((len(calls), rollback.call_count), (ATTEMPTS, ATTEMPTS - 1))
		self.assertEqual((result["score"], result["pass"]), (2, True))
		self.assertEqual(self._count(), before + 1)  # saved once

	def test_it_gives_up_after_the_last_try(self):
		flaky, calls = self._deadlocks(ATTEMPTS)
		with flaky, patch.object(frappe.db, "rollback"), patch("time.sleep"):
			with self.assertRaises(frappe.QueryDeadlockError):
				self._submit()
		self.assertEqual(len(calls), ATTEMPTS)

	def test_other_errors_are_not_retried_and_each_try_gets_fresh_arguments(self):
		seen = []

		@retry_on_deadlock
		def work(rows):
			seen.append(list(rows))
			rows.append("changed")
			if len(seen) == 1:
				raise frappe.QueryDeadlockError("1213")
			raise frappe.ValidationError("no")

		with patch.object(frappe.db, "rollback"), patch("time.sleep"):
			with self.assertRaises(frappe.ValidationError):
				work(["a"])
		self.assertEqual(seen, [["a"], ["a"]])  # tried twice, never with the first try's change
