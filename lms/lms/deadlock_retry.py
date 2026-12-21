"""A learner's submit that loses a database deadlock is run again instead of failing.

Two learners submitting at the same moment can deadlock: the quiz's attempt limit is
checked with a locking count (lms_quiz_submission.validate_if_max_attempts_exceeded),
which locks the gap after the learner's rows on the `member` index, where the other
learner's new row may go. MariaDB then rolls back one transaction whole and returns
1213, "try restarting transaction". Frappe doesn't retry a web request, so the
learner saw an error and had to submit again.

Retrying is safe because a deadlock has already undone everything the transaction
wrote, and frappe.db.rollback() drops its after-commit callbacks too (no email,
realtime event or job is left over from the lost try). Each try gets its own copy of
the arguments, so a try that changed them in place can't affect the next.
"""

import copy
import functools
import random
import time

import frappe

ATTEMPTS = 4


def retry_on_deadlock(fn):
	"""Run `fn` again, up to ATTEMPTS times in all, when it loses a deadlock. Use it on a
	whole request's work only: the rollback discards everything the request wrote."""

	@functools.wraps(fn)
	def wrapper(*args, **kwargs):
		for attempt in range(1, ATTEMPTS + 1):
			try:
				return fn(*copy.deepcopy(args), **copy.deepcopy(kwargs))
			except frappe.QueryDeadlockError:
				if attempt == ATTEMPTS:
					raise
				frappe.db.rollback()
				# A little later, and not in step with the transaction that won.
				time.sleep(random.uniform(0.05, 0.15) * attempt)

	return wrapper
