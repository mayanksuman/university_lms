"""Server-side quiz shuffling.

The resolved per-attempt order is persisted on ``LMS Quiz Submission.attempt_order``
and is the source of truth for replay, so the PRNG below only runs when a new
attempt starts. Changing the constants or shifts breaks the pinned test vector
in ``test_quiz_shuffle.py`` on purpose — any such change must be deliberate.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms.doctype.lms_question.lms_question import QUESTION_OPTION_FIELDS

MASK = 0xFFFFFFFF


def new_seed() -> int:
	return secrets.randbits(32)


def splitmix32(seed: int) -> Iterator[int]:
	"""Yields 32-bit unsigned ints. Pinned algorithm; see the module docstring."""
	state = seed & MASK
	while True:
		state = (state + 0x9E3779B9) & MASK
		z = state
		z = ((z ^ (z >> 16)) * 0x85EBCA6B) & MASK
		z = ((z ^ (z >> 13)) * 0xC2B2AE35) & MASK
		z = (z ^ (z >> 16)) & MASK
		yield z


def fisher_yates(items: list, rand: Iterator[int]) -> list:
	"""Shuffle ``items`` (new list) by draining ``rand``. The caller owns the stream
	so multiple shuffles in one attempt share one seeded sequence."""
	out = list(items)
	for i in range(len(out) - 1, 0, -1):
		j = next(rand) % (i + 1)
		out[i], out[j] = out[j], out[i]
	return out


# --- Attempt order: drawn at attempt start, stored on the submission --------
#
# Lives here rather than in lms_quiz.py so the fork touches that busy upstream
# file with one line (submit_quiz stores the order). The server keeps the order
# between start_quiz_attempt and submit_quiz, so the browser never sends it
# back and cannot send a forged one. It is kept in the database (LMS Quiz
# Attempt Order, one row per learner per quiz), not the cache: `bench migrate`
# and `bench clear-cache` delete every cache key, and Redis may evict keys, which
# would lose the order of every attempt in progress.

ATTEMPT_ORDER = "LMS Quiz Attempt Order"


def _remember_attempt_order(quiz: str, order_json: str) -> None:
	from lms.lms.doctype.lms_quiz_attempt_order.lms_quiz_attempt_order import attempt_order_name

	name = attempt_order_name(quiz, frappe.session.user)
	if frappe.db.exists(ATTEMPT_ORDER, name):
		frappe.db.set_value(ATTEMPT_ORDER, name, "attempt_order", order_json)
		return
	try:
		frappe.get_doc(
			{
				"doctype": ATTEMPT_ORDER,
				"quiz": quiz,
				"member": frappe.session.user,
				"attempt_order": order_json,
			}
		).insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		# The learner's other tab inserted it first: the latest draw wins.
		frappe.db.set_value(ATTEMPT_ORDER, name, "attempt_order", order_json)


def _forget_attempt_order(quiz: str) -> str | None:
	"""Remove the learner's kept order for this quiz and return it."""
	from lms.lms.doctype.lms_quiz_attempt_order.lms_quiz_attempt_order import attempt_order_name

	name = attempt_order_name(quiz, frappe.session.user)
	order = frappe.db.get_value(ATTEMPT_ORDER, name, "attempt_order")
	if order is not None:
		frappe.db.delete(ATTEMPT_ORDER, {"name": name})
	return order


def save_attempt_order(submission: str, quiz: str) -> None:
	"""Store the order this learner's attempt was drawn with on their new
	LMS Quiz Submission, and forget it: the next attempt draws a fresh one."""
	order = _forget_attempt_order(quiz)
	if order:
		frappe.db.set_value("LMS Quiz Submission", submission, "attempt_order", order, update_modified=False)


@frappe.whitelist(methods=["POST"])
def start_quiz_attempt(quiz: str) -> dict:
	"""Generate the shuffled question / option order for one new attempt.

	Returns ``{seed, question_order, option_orders}``. ``question_order`` is a
	list of LMS Question names in display order (truncated by
	``limit_questions_to``). ``option_orders`` maps a question name to its MCQ
	slot display order (1-indexed). The order is also kept on the server until
	``submit_quiz`` stores it on the LMS Quiz Submission, so instructor replay
	never re-runs the PRNG.
	"""
	from lms.lms.permissions import can_access_quiz

	if not isinstance(quiz, str):
		frappe.throw(_("Invalid quiz."), frappe.ValidationError)
	if not can_access_quiz(quiz):
		frappe.throw(_("You are not authorized to view this quiz."), frappe.PermissionError)

	quiz_doc = frappe.get_doc("LMS Quiz", quiz)
	empty = {"seed": None, "question_order": [], "option_orders": {}}
	if not quiz_doc.shuffle_questions:
		_forget_attempt_order(quiz)
		return empty

	question_names = [row.question for row in quiz_doc.questions if row.question]
	if not question_names:
		_forget_attempt_order(quiz)
		return empty

	seed = new_seed()
	rand = splitmix32(seed)
	shuffled = fisher_yates(question_names, rand)
	limit = cint(quiz_doc.limit_questions_to)
	if limit:
		shuffled = shuffled[:limit]

	# nosemgrep: lms-unjustified-ignore-permissions - access gated by can_access_quiz above
	rows = frappe.get_all(
		"LMS Question",
		filters=[["name", "in", shuffled]],
		fields=["name", "type", *QUESTION_OPTION_FIELDS],
		ignore_permissions=True,
	)
	rows_by_name = {row["name"]: row for row in rows}

	option_orders: dict[str, list[int]] = {}
	# Consume the stream in display order so the option order depends only on
	# the seed and the quiz's question list, not on insertion / dict iteration.
	for question_name in shuffled:
		row = rows_by_name.get(question_name)
		if not row or row.get("type") != "Choices":
			continue
		populated_slots = [i for i in range(1, len(QUESTION_OPTION_FIELDS) + 1) if row.get(f"option_{i}")]
		if len(populated_slots) <= 1:
			continue
		option_orders[question_name] = fisher_yates(populated_slots, rand)

	order = {"seed": seed, "question_order": shuffled, "option_orders": option_orders}
	_remember_attempt_order(quiz, frappe.as_json(order))
	return order
