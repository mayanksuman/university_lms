"""Fork: a submission belongs to the batch it was made in, so a learner repeating an assessment
in a later batch submits it again, with that batch's attempts.

A learner's work on an assessment is read by (assessment, batch, member). The batch is the
one they take it in now: of their batches that list it, the one whose page they came from
(frontend/src/utils/submissionBatch.ts), then one whose window is open, then one running
today, then the one that started last. None when no batch of theirs lists it.

That order only decides what a page shows. Work is never filed by it: with several batches the
request must name one (`told_batch`), and the pages ask the learner (AskBatch.vue)."""

from datetime import date
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Order
from frappe.utils import getdate

from lms.lms.access.assessment_placements import running_batches
from lms.lms.access.request_memo import memoize_for_request
from lms.lms.learner_methods import allow_learners
from lms.lms.schedule_utils import get_schedule_block_reason


@memoize_for_request
def batches_taking(doctype: str, name: str, member: str) -> list[frappe._dict]:
	"""The member's batches that list the assessment, latest start first: when they joined, and
	the batch's own window if it sets one, and until when it was reopened for them."""
	if not running_batches(doctype, name):  # the access check has usually asked already
		return []
	listed = frappe.qb.DocType("LMS Assessment")
	batch = frappe.qb.DocType("LMS Batch")
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	setting = frappe.qb.DocType("LMS Batch Assessment Setting")
	exemption = frappe.qb.DocType("LMS Batch Assessment Exemption")
	return (
		frappe.qb.from_(enrollment)
		.join(batch)
		.on(batch.name == enrollment.batch)
		.join(listed)
		.on((listed.parent == batch.name) & (listed.parenttype == "LMS Batch"))
		.left_join(setting)
		.on(
			(setting.batch == batch.name)
			& (setting.assessment_type == listed.assessment_type)
			& (setting.assessment_name == listed.assessment_name)
		)
		.left_join(exemption)
		.on((exemption.parent == setting.name) & (exemption.member == enrollment.member))
		.select(
			batch.name,
			batch.start_date,
			batch.end_date,
			enrollment.creation.as_("joined"),
			setting.schedule_start,
			setting.schedule_end,
			exemption.open_until,
		)
		.where(
			(enrollment.member == member)
			& (listed.assessment_type == doctype)
			& (listed.assessment_name == name)
			& (batch.frozen == 0)  # closed for good
		)
		.orderby(batch.start_date, batch.creation, order=Order.desc)
		.run(as_dict=True)
	)


def taken_in(doctype: str, name: str, member: str) -> frappe._dict | None:
	"""The row of batches_taking they take it in now."""
	from lms.lms.deadline_exemption import reopen

	found = [reopen(row, doctype, name, member) for row in batches_taking(doctype, name, member)]
	if len(found) > 1:
		named = _named_in_request() if member == frappe.session.user else None
		for batch in found:
			if batch.name == named:
				return batch
		from lms.lms.batch_assessment import own_window

		own, today = own_window(doctype, name), getdate()

		def rank(batch: frappe._dict) -> tuple[bool, bool]:
			window = batch if batch.schedule_start or batch.schedule_end else own
			closed = get_schedule_block_reason(
				bool(window), window.get("schedule_start"), window.get("schedule_end")
			)
			return bool(closed), not _runs_on(batch, today)

		found.sort(key=rank)  # stable: equal ones stay latest first
	return found[0] if found else None


def current_batch(doctype: str, name: str, member: str) -> str | None:
	batch = taken_in(doctype, name, member)
	return batch.name if batch else None


def told_batch(doctype: str, name: str, member: str) -> str | None:
	"""current_batch for work about to be made, a quiz about to start or a kit about to be
	downloaded: with several batches the request must name one."""
	found = [batch.name for batch in batches_taking(doctype, name, member)]
	if len(found) > 1 and (member != frappe.session.user or _named_in_request() not in found):
		frappe.throw(
			_("This is in more than one of your batches. Open it from the batch you are doing it for."),
			title=_("Which Batch?"),
		)
	return current_batch(doctype, name, member)


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_batches_to_choose(doctype: str, name: str) -> list[dict]:
	"""The caller's batches to choose between before they work on the assessment; none when
	there is nothing to choose."""
	found = [batch.name for batch in batches_taking(doctype, name, frappe.session.user)]
	if len(found) < 2:
		return []
	return frappe.get_all("LMS Batch", {"name": ["in", found]}, ["name", "title"], order_by="start_date desc")


def _named_in_request() -> str | None:
	"""A header, or a field of the quiz page's beacon, which can't carry headers."""
	header = frappe.request.headers.get("X-LMS-Batch") if frappe.request else None
	return unquote(header) if header else frappe.form_dict.get("batch")


def _runs_on(batch: frappe._dict, day: date) -> bool:
	return (not batch.start_date or batch.start_date <= day) and (not batch.end_date or batch.end_date >= day)


def batch_filter(batch: str | None) -> dict:
	return {"batch": batch or ["is", "not set"]}


def mine(doctype: str, field: str, name: str, member: str | None = None) -> dict:
	"""Filters for the member's submissions to the assessment in their current batch."""
	member = member or frappe.session.user
	return {field: name, "member": member, **batch_filter(current_batch(doctype, name, member))}


def is_from_earlier_batch(attempt: Document) -> bool:
	"""An open quiz attempt (one per learner and quiz) begun before they joined the batch they
	take the quiz in now, while they took it in another."""
	current = taken_in("LMS Quiz", attempt.quiz, attempt.member)
	if not current or attempt.creation >= current.joined:
		return False
	return len(batches_taking("LMS Quiz", attempt.quiz, attempt.member)) > 1
