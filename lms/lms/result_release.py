"""Results held until a batch is graded.

A quiz, assignment or programming exercise in a batch shows a learner no marks
until every submission to it from that batch's learners is graded. Learners who
have not submitted don't hold anything up. The learner's own pages and the
Provisional Marks on their dashboard read the flag from here and leave the marks
out; staff always see marks. Nothing is withheld on the server: this only says
what the learner's screens show.

Ungraded means:
- an assignment (one that is graded at all) still Not Graded;
- a quiz attempt with an Open Ended answer nobody has marked yet;
- a programming exercise submission without a result.
"""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from lms.lms.batch_assessment import batches_using

ASSIGNMENT = "LMS Assignment"
QUIZ = "LMS Quiz"
EXERCISE = "LMS Programming Exercise"
UNGRADED_ASSIGNMENT = ("", "Not Graded")


def _members(batch: str) -> list[str]:
	"""The batch's learners; staff previewing it as a learner don't count."""
	from lms.lms.student_view import batch_learners

	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	return frappe.qb.from_(enrollment).select(enrollment.member).where(batch_learners(batch)).run(pluck=True)


def ungraded_submissions(assessment_type: str, assessment_name: str, members: list[str]) -> list:
	"""The ungraded submissions to the assessment by `members`, as
	{name, member, evaluator} rows (evaluator: who graded it, if anyone; empty here)."""
	if not members:
		return []
	if assessment_type == ASSIGNMENT:
		if not frappe.db.get_value(ASSIGNMENT, assessment_name, "grade_assignment"):
			return []
		rows = frappe.get_all(
			"LMS Assignment Submission",
			{"assignment": assessment_name, "member": ["in", members]},
			["name", "member", "status"],
		)
		return [r for r in rows if (r.status or "") in UNGRADED_ASSIGNMENT]
	if assessment_type == QUIZ:
		rows = frappe.get_all(
			"LMS Quiz Submission",
			{"quiz": assessment_name, "member": ["in", members], "evaluated_on": ["is", "not set"]},
			["name", "member"],
		)
		open_ended = set(
			frappe.get_all(
				"LMS Quiz Result",
				{
					"parent": ["in", [r.name for r in rows] or [""]],
					"parenttype": "LMS Quiz Submission",
					"question_type": "Open Ended",
				},
				pluck="parent",
			)
		)
		return [r for r in rows if r.name in open_ended]
	if assessment_type == EXERCISE:
		rows = frappe.get_all(
			"LMS Programming Exercise Submission",
			{"exercise": assessment_name, "member": ["in", members]},
			["name", "member", "status"],
		)
		return [r for r in rows if not r.status]
	return []


def held_in_batch(assessment_type: str, assessment_name: str, batch: str) -> bool:
	return bool(ungraded_submissions(assessment_type, assessment_name, _members(batch)))


def is_held(assessment_type: str, assessment_name: str, member: str) -> bool:
	"""Whether `member`'s marks on the assessment wait for one of their batches to be graded."""
	return any(
		held_in_batch(assessment_type, assessment_name, batch)
		for batch in batches_using(assessment_type, assessment_name, member)
	)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=600, seconds=60 * 60)
def get_my_result_holds(batch: str) -> list[str]:
	"""For a learner's own batch page: its assessments whose marks are held, as
	"type::name". Nothing for anyone who isn't a learner of the batch."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Please log in."), frappe.PermissionError)
	if not isinstance(batch, str) or frappe.session.user not in _members(batch):
		return []
	return [
		f"{row.assessment_type}::{row.assessment_name}"
		for row in frappe.get_all(
			"LMS Assessment",
			{"parent": batch, "parenttype": "LMS Batch", "assessment_type": ["in", (ASSIGNMENT, QUIZ, EXERCISE)]},
			["assessment_type", "assessment_name"],
		)
		if held_in_batch(row.assessment_type, row.assessment_name, batch)
	]


# --- Grading notifications wait too ----------------------------------------
# A "graded" notification is queued (LMS Held Notification) while the learner's marks
# are held, and the batch's queue goes out once its last submission is graded.

HELD = "LMS Held Notification"
SUBMISSIONS = {
	"LMS Assignment Submission": (ASSIGNMENT, "assignment"),
	"LMS Quiz Submission": (QUIZ, "quiz"),
}


def hold_or_send(doc, notification: dict, withdrawn: bool = False) -> None:
	"""Send the learner `notification` about their submission `doc` (saved already), or
	queue it while their marks are held. A newer notice replaces a queued one; a grade
	withdrawn before the learner heard of it tells them nothing."""
	from frappe.desk.doctype.notification_log.notification_log import make_notification_logs

	assessment_type, field = SUBMISSIONS[doc.doctype]
	queued = frappe.get_all(HELD, {"reference_doctype": doc.doctype, "reference_name": doc.name}, pluck="name")
	for name in queued:
		frappe.delete_doc(HELD, name, ignore_permissions=True, force=True)
	if withdrawn:
		if not queued:
			make_notification_logs(notification, [doc.member])
		return
	if is_held(assessment_type, doc.get(field), doc.member):
		frappe.get_doc(
			{
				"doctype": HELD,
				"assessment_type": assessment_type,
				"assessment_name": doc.get(field),
				"member": doc.member,
				"reference_doctype": doc.doctype,
				"reference_name": doc.name,
				"notification": frappe.as_json(notification),
			}
		).insert(ignore_permissions=True)
		return
	make_notification_logs(notification, [doc.member])
	release(assessment_type, doc.get(field))


def release(assessment_type: str, assessment_name: str) -> None:
	"""Send the assessment's queued notifications whose learners' marks are no longer held."""
	from frappe.desk.doctype.notification_log.notification_log import make_notification_logs

	held = {}
	for row in frappe.get_all(
		HELD,
		{"assessment_type": assessment_type, "assessment_name": assessment_name},
		["name", "member", "notification"],
		order_by="creation asc",
	):
		if row.member not in held:
			held[row.member] = is_held(assessment_type, assessment_name, row.member)
		if held[row.member]:
			continue
		make_notification_logs(frappe._dict(frappe.parse_json(row.notification)), [row.member])
		frappe.delete_doc(HELD, row.name, ignore_permissions=True, force=True)


def release_waiting() -> None:
	"""Daily: a batch can also be released by an ungraded submission being deleted."""
	for row in frappe.get_all(HELD, ["assessment_type", "assessment_name"], distinct=True):
		release(row.assessment_type, row.assessment_name)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=600, seconds=60 * 60)
def get_result_hold(assessment_type: str, assessment_name: str) -> dict:
	"""For the session user's own submission pages: whether its marks are held."""
	if assessment_type not in (ASSIGNMENT, QUIZ, EXERCISE) or not isinstance(assessment_name, str):
		frappe.throw(_("Invalid assessment."))
	if frappe.session.user == "Guest":
		raise frappe.PermissionError
	return {"held": is_held(assessment_type, assessment_name, frappe.session.user)}
