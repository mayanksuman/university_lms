import frappe
from frappe.utils import add_days, now_datetime

from lms.lms.quiz_attempt_cleanup import (
	ABANDONED_AFTER_DAYS,
	ATTEMPT_ORDER,
	clear_orphaned_attempt_orders,
)
from lms.lms.test_helpers import BaseTestUtils


class TestClearOrphanedAttemptOrders(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.learner = self._create_user("cleanup-learner@example.com", "Cleanup", "Learner", ["LMS Student"])
		quiz = frappe.new_doc("LMS Quiz")
		quiz.update({"title": f"Cleanup {frappe.generate_hash(length=6)}", "passing_percentage": 50})
		quiz.save()
		self.quiz = quiz

	def _row(self, quiz=None, member=None, days_old=0):
		doc = frappe.get_doc(
			{
				"doctype": ATTEMPT_ORDER,
				"quiz": quiz or self.quiz.name,
				"member": member or self.learner.name,
				"attempt_order": '{"seed": 1}',
			}
		).insert(ignore_permissions=True)
		if days_old:
			frappe.db.set_value(
				ATTEMPT_ORDER,
				doc.name,
				"modified",
				add_days(now_datetime(), -days_old),
				update_modified=False,
			)
		return doc.name

	def _exists(self, name):
		return bool(frappe.db.exists(ATTEMPT_ORDER, name))

	def test_keeps_an_attempt_in_progress(self):
		name = self._row(days_old=ABANDONED_AFTER_DAYS - 1)
		clear_orphaned_attempt_orders()
		self.assertTrue(self._exists(name))

	def test_removes_an_abandoned_attempt(self):
		name = self._row(days_old=ABANDONED_AFTER_DAYS + 1)
		clear_orphaned_attempt_orders()
		self.assertFalse(self._exists(name))

	def test_removes_rows_of_a_deleted_quiz(self):
		name = self._row(quiz="no-such-quiz")
		clear_orphaned_attempt_orders()
		self.assertFalse(self._exists(name))

	def test_removes_rows_of_a_deleted_learner(self):
		name = self._row(member="gone@example.com")
		clear_orphaned_attempt_orders()
		self.assertFalse(self._exists(name))

	def test_a_leftover_row_does_not_block_deleting_the_quiz(self):
		self._row()
		frappe.delete_doc("LMS Quiz", self.quiz.name)
		self.assertFalse(frappe.db.exists("LMS Quiz", self.quiz.name))

	def test_returns_how_many_rows_it_deleted(self):
		other = self._create_user("cleanup-other@example.com", "Cleanup", "Other", ["LMS Student"])
		self._row(days_old=ABANDONED_AFTER_DAYS + 1)
		self._row(quiz="no-such-quiz")
		kept = self._row(member=other.name)
		self.assertEqual(clear_orphaned_attempt_orders(), 2)
		self.assertTrue(self._exists(kept))

	def test_is_scheduled_daily(self):
		self.assertIn(
			"lms.lms.quiz_attempt_cleanup.clear_orphaned_attempt_orders",
			frappe.get_hooks("scheduler_events")["daily"],
		)
