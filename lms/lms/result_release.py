"""Results held until a batch is graded.

A quiz, assignment or programming exercise in a batch shows a learner no marks
until every submission to it from that batch's learners is graded. Learners who
have not submitted don't hold anything up. Staff always see marks.

The server withholds them: a learner opening their own held quiz or assignment
submission gets it without its marks and feedback (show_own_grade), lists, counts
and lookups leave it out, so no filter can tell its marks (held_submissions), and
the endpoints that answer with a learner's own marks ask is_held. The pages read
the flag from here to say so. Exercises are marked by the server as they are
handed in, so theirs are only left out by the pages.

Ungraded means:
- an assignment (one that is graded at all) still Not Graded;
- a quiz attempt with an Open Ended answer nobody has marked yet;
- a programming exercise submission without a result.
"""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from lms.lms.submission_batch import CURRENT, frozen_batches, resolve

ASSIGNMENT = "LMS Assignment"
QUIZ = "LMS Quiz"
EXERCISE = "LMS Programming Exercise"
UNGRADED_ASSIGNMENT = ("", "Not Graded")


def _members(batch: str) -> list[str]:
	"""The batch's learners; staff previewing it as a learner don't count."""
	from lms.lms.student_view import batch_learners

	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	return frappe.qb.from_(enrollment).select(enrollment.member).where(batch_learners(batch)).run(pluck=True)


def ungraded_submissions(assessment_type: str, assessment_name: str, members: list[str], batch: str) -> list:
	"""The ungraded submissions to the assessment by `members` in `batch`, as
	{name, member, evaluator} rows (evaluator: who graded it, if anyone; empty here)."""
	if not members:
		return []
	in_batch = {"batch": batch}  # fork: the batch's own submissions (submission_batch.py)
	if assessment_type == ASSIGNMENT:
		if not frappe.db.get_value(ASSIGNMENT, assessment_name, "grade_assignment"):
			return []
		rows = frappe.get_all(
			"LMS Assignment Submission",
			{"assignment": assessment_name, "member": ["in", members]} | in_batch,
			["name", "member", "status"],
		)
		return [r for r in rows if (r.status or "") in UNGRADED_ASSIGNMENT]
	if assessment_type == QUIZ:
		rows = frappe.get_all(
			"LMS Quiz Submission",
			{"quiz": assessment_name, "member": ["in", members], "evaluated_on": ["is", "not set"]}
			| in_batch,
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
			{"exercise": assessment_name, "member": ["in", members]} | in_batch,
			["name", "member", "status"],
		)
		return [r for r in rows if not r.status]
	return []


def held_in_batch(assessment_type: str, assessment_name: str, batch: str) -> bool:
	return bool(ungraded_submissions(assessment_type, assessment_name, _members(batch), batch))


def is_held(assessment_type: str, assessment_name: str, member: str, batch=CURRENT) -> bool:
	"""Whether `member`'s marks on the assessment wait for `batch` (default: their current
	batch) to be graded."""
	batch = resolve(assessment_type, assessment_name, member, batch)
	return bool(batch) and held_in_batch(assessment_type, assessment_name, batch)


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
			{
				"parent": batch,
				"parenttype": "LMS Batch",
				"assessment_type": ["in", (ASSIGNMENT, QUIZ, EXERCISE)],
			},
			["assessment_type", "assessment_name"],
		)
		if held_in_batch(row.assessment_type, row.assessment_name, batch)
	]


# --- What the server leaves out ---------------------------------------------

HELD_STATUS = "Awaiting results"
GRADE_FIELDS = {
	"LMS Assignment Submission": (
		"status",
		"obtained_marks",
		"rubric_scores",
		"comments",
		"evaluator_annotations",
		"evaluator",
		"evaluator_name",
		"evaluated_on",
	),
	"LMS Quiz Submission": ("score", "percentage", "evaluator", "evaluator_name", "evaluated_on"),
}


class OwnGrade:
	"""For the submission controllers: a member reads their own grade once it is released."""

	def apply_fieldlevel_read_permissions(self):
		grade = {field: self.get(field) for field in GRADE_FIELDS[self.doctype]}
		super().apply_fieldlevel_read_permissions()  # takes a quiz's score, at permlevel 1, from learners
		if self.member != frappe.session.user:
			return
		assessment_type, field = SUBMISSIONS[self.doctype]
		if is_held(assessment_type, self.get(field), self.member, self.batch):
			graded = grade.get("status") in ("Pass", "Fail")
			status = {"status": HELD_STATUS if graded else grade["status"]} if "status" in grade else {}
			grade = dict.fromkeys(grade) | status
		self.update(grade)

	def _has_fieldlevel_read_restrictions(self):
		# Frappe asks before it answers a save with the document.
		return self.member == frappe.session.user or super()._has_fieldlevel_read_restrictions()


def held_submissions(doctype: str, user: str) -> list[str]:
	"""`user`'s own submissions whose marks are held (submission_batch.narrow_query)."""
	if doctype not in SUBMISSIONS:
		return []
	assessment_type, field = SUBMISSIONS[doctype]
	rows = frappe.get_all(doctype, {"member": user, "batch": ["is", "set"]}, ["name", "batch", field])
	held = {
		(name, batch): held_in_batch(assessment_type, name, batch)
		for name, batch in {(row[field], row.batch) for row in rows}
	}
	return [row.name for row in rows if held[(row[field], row.batch)]]


def hide_held_status(row: dict, assessment_type: str, member: str, batch=None) -> None:
	"""A batch page's assessment `row`, as its learner may see it."""
	if (
		row.get("submission")
		and member == frappe.session.user
		and is_held(assessment_type, row["assessment_name"], member, batch or CURRENT)
	):
		row.update({"status": HELD_STATUS, "submission": {"name": row["submission"]["name"]}})


@frappe.whitelist(methods=["POST"])
def get_my_quiz_attempts(quiz: str) -> list[dict]:
	"""The session user's attempts at a quiz, newest first; held ones without their scores."""
	if frappe.session.user == "Guest":
		raise frappe.PermissionError
	frozen = frozen_batches()
	rows = frappe.get_all(
		"LMS Quiz Submission",
		{"quiz": quiz, "member": frappe.session.user},
		["name", "creation", "score", "score_out_of", "percentage", "passing_percentage", "batch"],
		order_by="creation desc",
	)
	rows = [row for row in rows if row.batch not in frozen]
	held = {batch: held_in_batch(QUIZ, quiz, batch) for batch in {row.batch for row in rows} if batch}
	for row in rows:
		if held.get(row.pop("batch")):
			row.update({"score": None, "percentage": None})
	return rows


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
	queued = frappe.get_all(
		HELD, {"reference_doctype": doc.doctype, "reference_name": doc.name}, pluck="name"
	)
	for name in queued:
		frappe.delete_doc(HELD, name, ignore_permissions=True, force=True)
	if withdrawn:
		if not queued:
			make_notification_logs(notification, [doc.member])
		return
	if is_held(assessment_type, doc.get(field), doc.member, doc.batch):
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
		["name", "member", "notification", "reference_doctype", "reference_name"],
		order_by="creation asc",
	):
		# fork: held in the batch of the submission the notice is about (submission_batch.py)
		batch = frappe.db.get_value(row.reference_doctype, row.reference_name, "batch")
		if (row.member, batch) not in held:
			held[(row.member, batch)] = is_held(assessment_type, assessment_name, row.member, batch)
		if held[(row.member, batch)]:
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
