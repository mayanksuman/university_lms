"""Daily cleanup of LMS Quiz Attempt Order rows nobody will submit.

A row is written when a learner starts a shuffled quiz and removed when they
submit it (lms/lms/quiz_shuffle.py). A learner who closes the tab and never
comes back leaves theirs behind; so does a quiz or a learner that is deleted
(the row's quiz and member are plain Data, so they never block those deletes).
Scheduled from hooks.py ("daily").
"""

import frappe
from frappe.query_builder import DocType
from frappe.utils import add_days, now_datetime

ATTEMPT_ORDER = "LMS Quiz Attempt Order"

# An attempt untouched this long is abandoned. Starting the quiz again writes a
# fresh row, so a learner who returns later only loses the record of the order
# their old attempt was shown in; grading never depends on it.
ABANDONED_AFTER_DAYS = 7


def clear_orphaned_attempt_orders() -> int:
	"""Delete abandoned rows and rows whose quiz or learner no longer exists.
	Returns how many rows were deleted."""
	cutoff = add_days(now_datetime(), -ABANDONED_AFTER_DAYS)
	stale = frappe.get_all(ATTEMPT_ORDER, filters={"modified": ("<", cutoff)}, pluck="name")

	order, quiz, user = DocType(ATTEMPT_ORDER), DocType("LMS Quiz"), DocType("User")
	dangling = (
		frappe.qb.from_(order)
		.left_join(quiz)
		.on(quiz.name == order.quiz)
		.left_join(user)
		.on(user.name == order.member)
		.select(order.name)
		.where(quiz.name.isnull() | user.name.isnull())
		.run(pluck=True)
	)

	names = list(set(stale) | set(dangling))
	if names:
		frappe.db.delete(ATTEMPT_ORDER, {"name": ("in", names)})
	return len(names)
