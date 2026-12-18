"""Deadline exemption: a batch instructor reopens a closed quiz, assignment or
programming exercise for one learner who hasn't submitted it.

It is open for OPEN_FOR from when it is given, or until the learner's first
submission, whichever comes first. A quiz must be opened (its questions loaded)
within OPEN_FOR; one opened in time takes its submission until OPEN_FOR plus the
quiz's duration (and QUIZ_SLACK for the last answers' round trip), so a timed quiz
started late in the time still runs its full length.

It works through the learner's window (batch_assessment.window_for): while an
exemption is open the window is open, for the learner's own pages and submissions
alike. Only learners of a batch using the assessment are exempted; the batch's
instructors (and Moderators) give it from the batch's student sheet.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

from lms.lms.batch_assessment import QUIZ, SUBMISSIONS, TYPES, batches_using, window_for
from lms.lms.permissions import can_instruct_batch
from lms.lms.schedule_utils import get_schedule_block_reason
from lms.lms.submission_batch import CURRENT, batch_filter, resolve

EXEMPTION = "LMS Deadline Exemption"
OPEN_FOR = timedelta(minutes=30)
QUIZ_SLACK = timedelta(minutes=2)
# The batch student sheet's row keys (utils/dashboard/batchStudent.ts).
KEYS = {QUIZ: "quiz", "LMS Assignment": "assignment", "LMS Programming Exercise": "exercise"}
SUBMISSION_OF = {doctype: (submission, field) for submission, (doctype, field) in SUBMISSIONS.items()}


def _now(now=None):
	return get_datetime(now or frappe.flags.schedule_now or now_datetime())


def _submitted(doctype: str, name: str, member: str, batch: str | None) -> bool:
	submission, field = SUBMISSION_OF[doctype]
	return bool(frappe.db.exists(submission, {field: name, "member": member} | batch_filter(batch)))


def _latest(doctype: str, name: str, member: str, batch: str):
	rows = frappe.get_all(
		EXEMPTION,
		{"assessment_type": doctype, "assessment_name": name, "member": member, "batch": batch},
		["name", "expires_on", "started_on"],
		order_by="creation desc",
		limit=1,
	)
	return rows[0] if rows else None


def _ends(row, doctype: str, name: str):
	"""When the exemption stops taking submissions."""
	end = get_datetime(row.expires_on)
	if doctype == QUIZ and row.started_on:
		minutes = cint(frappe.db.get_value(QUIZ, name, "duration"))
		if minutes:
			end += timedelta(minutes=minutes) + QUIZ_SLACK
	return end


def open_until(doctype: str, name: str, member: str, now=None, batch=CURRENT):
	"""When the learner's open exemption in `batch` (default: their current one) ends,
	or None if none is open."""
	if doctype not in TYPES or not member:
		return None
	batch = resolve(doctype, name, member, batch)
	if not batch:
		return None
	row = _latest(doctype, name, member, batch)
	if not row:
		return None
	now = _now(now)
	if doctype == QUIZ and not row.started_on and now > get_datetime(row.expires_on):
		return None  # never opened in time
	end = _ends(row, doctype, name)
	if now > end or _submitted(doctype, name, member, batch):
		return None
	if doctype == QUIZ and not row.started_on and member == frappe.session.user:
		# The learner's first look at the quiz starts it.
		frappe.db.set_value(EXEMPTION, row.name, "started_on", now, update_modified=False)
		frappe.local.flags.commit = True  # the questions are read with a GET
		row.started_on = now
		end = _ends(row, doctype, name)
	return end


def reopened(doctype: str, name: str, member: str, batch: str, now=None) -> bool:
	"""Whether an exemption in `batch` would take the learner's submission now. Unlike
	open_until it never starts a quiz's time, so it can be asked while picking a batch."""
	row = _latest(doctype, name, member, batch) if doctype in TYPES and member and batch else None
	if not row:
		return False
	now = _now(now)
	end = (
		get_datetime(row.expires_on) if doctype == QUIZ and not row.started_on else _ends(row, doctype, name)
	)
	return now <= end and not _submitted(doctype, name, member, batch)


def exempts(doctype: str, name: str, member: str, now=None, batch=CURRENT) -> bool:
	"""window_for's hook: an open exemption leaves the learner's window open."""
	return open_until(doctype, name, member, now, batch) is not None


# --- For the batch's instructors ---------------------------------------------------


def _check(batch: str, member: str) -> None:
	if not isinstance(batch, str) or not isinstance(member, str):
		frappe.throw(_("Invalid batch or student."))
	if not (can_instruct_batch(batch) or "Moderator" in frappe.get_roles()):
		frappe.throw(_("Only the batch's instructors can reopen work."), frappe.PermissionError)
	if not frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member}):
		frappe.throw(_("{0} is not in this batch.").format(member))


def _assessments(batch: str) -> list[tuple[str, str]]:
	rows = frappe.get_all(
		"LMS Assessment",
		{"parent": batch, "parenttype": "LMS Batch", "assessment_type": ["in", list(TYPES)]},
		["assessment_type", "assessment_name"],
		order_by="idx",
	)
	return list(dict.fromkeys((row.assessment_type, row.assessment_name) for row in rows))


def _closed(doctype: str, name: str, member: str, batch: str) -> bool:
	window = window_for(doctype, name, member, batch=batch)
	return bool(window) and (
		get_schedule_block_reason(1, window.schedule_start, window.schedule_end) == "ended"
	)


def _state(doctype: str, name: str, member: str, batch: str) -> dict:
	end = open_until(doctype, name, member, batch=batch)
	submitted = _submitted(doctype, name, member, batch)
	return {
		"open_until": str(end) if end else None,
		"can_grant": not end and not submitted and _closed(doctype, name, member, batch),
	}


@frappe.whitelist(methods=["POST"])
def get_deadline_exemptions(batch: str, member: str) -> dict:
	"""For the student sheet: per batch assessment ("quiz:name"), whether it is open to
	the student by an exemption (until when), and whether one can be given now."""
	_check(batch, member)
	return {
		f"{KEYS[doctype]}:{name}": _state(doctype, name, member, batch)
		for doctype, name in _assessments(batch)
	}


@frappe.whitelist(methods=["POST"])
def grant_deadline_exemption(batch: str, member: str, assessment_type: str, assessment_name: str) -> dict:
	"""Reopen a closed assessment for one student who hasn't submitted it, for OPEN_FOR."""
	_check(batch, member)
	if (assessment_type, assessment_name) not in _assessments(batch):
		frappe.throw(_("That assessment is not part of this batch."))
	if batch not in batches_using(assessment_type, assessment_name, member):
		frappe.throw(_("{0} is not in this batch.").format(member))
	if _submitted(assessment_type, assessment_name, member, batch):
		frappe.throw(_("They have already submitted it."))
	if open_until(assessment_type, assessment_name, member, batch=batch):
		frappe.throw(_("It is already open for them."))
	if not _closed(assessment_type, assessment_name, member, batch):
		frappe.throw(_("Its deadline hasn't passed for them."))
	frappe.get_doc(
		{
			"doctype": EXEMPTION,
			"batch": batch,
			"member": member,
			"assessment_type": assessment_type,
			"assessment_name": assessment_name,
			"granted_by": frappe.session.user,
			"expires_on": now_datetime() + OPEN_FOR,
		}
	).insert(ignore_permissions=True)
	return get_deadline_exemptions(batch, member)
