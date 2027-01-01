"""Fork: an instructor reopens a closed assignment or quiz for one learner of the batch who
hasn't submitted it.

It is open to them for OPEN_FOR, or until their first submission, whichever comes first. A timed
quiz they start in that time runs its full duration. In group work it is the captain's.

An exemption is a row of the batch's LMS Batch Assessment Setting. While it is open it replaces
the batch's window wherever the learner's own is read, so every page and check follows it."""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime

from lms.lms.access.batch import can_edit_batch

SETTING, QUIZ = "LMS Batch Assessment Setting", "LMS Quiz"
OPEN_FOR = timedelta(minutes=30)
# Assessment -> how the student sheet names it, and its submissions.
KINDS = {"LMS Assignment": "assignment", QUIZ: "quiz"}


def setting_for(batch: str, doctype: str, name: str, member: str) -> frappe._dict | None:
	"""The assessment's window in the batch, as `member` has it. None when nothing sets one."""
	key = {"batch": batch, "assessment_type": doctype, "assessment_name": name}
	row = frappe.db.get_value(SETTING, key, ["name", "schedule_start", "schedule_end"], as_dict=True)
	if not row:
		return None
	row.open_until = frappe.db.get_value(
		"LMS Batch Assessment Exemption", {"parent": row.name, "member": member}, "open_until"
	)
	row.name = batch
	return reopen(row, doctype, name, member)


def reopen(row: frappe._dict, doctype: str, name: str, member: str) -> frappe._dict:
	"""`row` (a batch's `name` and window, and the member's exemption there, `open_until`), with
	the exemption's window while it is open."""
	if row.open_until and (end := _end_of(row, doctype, name, member)):
		return frappe._dict(row, schedule_start=None, schedule_end=end, reopened=True)
	return row


def _end_of(row: frappe._dict, doctype: str, name: str, member: str) -> datetime | None:
	end = get_datetime(row.open_until)
	if doctype == QUIZ:
		attempt = {"quiz": name, "member": member, "creation": ["<=", end]}
		end = max(end, get_datetime(frappe.db.get_value("LMS Quiz Attempt", attempt, "deadline") or end))
	now = frappe.flags.schedule_now or now_datetime()  # submission_grace.judged_at
	return None if now > end or _submitted(row.name, doctype, name, member) else end


def _submitted(batch: str, doctype: str, name: str, member: str) -> bool:
	work = {KINDS[doctype]: name, "member": member, "batch": batch}
	return bool(frappe.db.exists(f"{doctype} Submission", work))


# --- For the batch's instructors ---------------------------------------------------


def _member_of(batch: str, enrollment: str) -> str:
	member = frappe.db.get_value("LMS Batch Enrollment", {"name": enrollment, "batch": batch}, "member")
	if not member:
		frappe.throw(_("This student is not enrolled in this batch."), frappe.DoesNotExistError)
	return member


def _state(batch: str, doctype: str, name: str, member: str) -> dict:
	from lms.lms.gradebook import window_closed

	row = setting_for(batch, doctype, name, member)
	if row and row.reopened:
		return {"open_until": row.schedule_end, "can_reopen": False}
	closed = window_closed(batch, doctype, name) and not _submitted(batch, doctype, name, member)
	return {"open_until": None, "can_reopen": closed}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_exemptions(batch: str, enrollment: str) -> dict[str, dict]:
	"""For the student sheet: each of the batch's assessments ("quiz:<name>"), until when it is
	reopened for the student, and whether it can be. Nothing for staff who can't reopen one."""
	if not can_edit_batch(batch):
		return {}
	member = _member_of(batch, enrollment)
	listed = frappe.get_all(
		"LMS Assessment",
		{"parenttype": "LMS Batch", "parent": batch, "assessment_type": ["in", list(KINDS)]},
		["assessment_type", "assessment_name"],
		as_list=True,
	)
	return {f"{KINDS[doctype]}:{name}": _state(batch, doctype, name, member) for doctype, name in listed}


@frappe.whitelist(methods=["POST"])
def reopen_assessment(batch: str, enrollment: str, assessment: str) -> None:
	"""`assessment` as get_exemptions names it."""
	if not can_edit_batch(batch):
		frappe.throw(_("Only the batch's instructors can do this."), frappe.PermissionError)
	member = _member_of(batch, enrollment)
	if not get_exemptions(batch, enrollment).get(assessment, {}).get("can_reopen"):
		frappe.throw(_("Only a closed assessment they have not submitted can be reopened."))
	kind, name = assessment.split(":", 1)
	doctype = next(doctype for doctype in KINDS if KINDS[doctype] == kind)
	if doctype == QUIZ:
		_drop_expired_attempt(name, member)
	key = {"batch": batch, "assessment_type": doctype, "assessment_name": name}
	setting = frappe.db.get_value(SETTING, key)
	doc = frappe.get_doc(SETTING, setting) if setting else frappe.new_doc(SETTING, **key)
	doc.exemptions = [row for row in doc.exemptions if row.member != member]
	until = now_datetime() + OPEN_FOR
	doc.append("exemptions", {"member": member, "open_until": until, "granted_by": frappe.session.user})
	# nosemgrep: lms-unjustified-ignore-permissions - the caller edits this batch, checked above; the doctype is System Manager only
	doc.save(ignore_permissions=True)


def _drop_expired_attempt(quiz: str, member: str) -> None:
	"""One begun before the close and never submitted would be submitted as it is, empty."""
	from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import get_open_attempt

	attempt = get_open_attempt(quiz, member, for_update=True)
	if attempt and attempt.is_expired:
		frappe.db.delete("LMS Quiz Attempt", {"name": attempt.name})
