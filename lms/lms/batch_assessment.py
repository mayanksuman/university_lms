"""An assessment's settings in each batch that uses it: the assigned evaluator, the
submission window, and (in lms.lms.evaluation_reminders) the evaluation reminders.
A reused assessment gets its own settings in every batch. Assignments, quizzes and
programming exercises all take a window; only those a person marks (assignments,
and quizzes of Open Ended questions) take an evaluator. The others are "Automatic".

Assignments and quizzes keep their own (upstream) window, set in their forms. A
batch that sets open or close times overrides it for that batch's learners; one that
sets neither leaves the assessment's window in force. Programming exercises have no
window of their own.

A submission carries the batch it was made in (lms.lms.submission_batch): its window
and evaluators are that batch's. A learner's own pages, before they submit, get those
of their current batch. Its own module, so upstream files gain only one-line hooks.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

from lms.lms.permissions import can_author_batch, can_instruct_batch, evaluator_role_reads_batch
from lms.lms.schedule_utils import (
	assert_within_schedule,
	enrich_schedule_payload,
	get_schedule_block_reason,
)
from lms.lms.submission_batch import CURRENT, resolve
from lms.lms.utils import PRIVILEGED_ROLES

ROW = "LMS Batch Assessment Setting"
ASSIGNMENT, QUIZ, EXERCISE = "LMS Assignment", "LMS Quiz", "LMS Programming Exercise"
TYPES = (ASSIGNMENT, QUIZ, EXERCISE)
# The submission doctype of each, and its field naming the assessment.
SUBMISSIONS = {
	"LMS Assignment Submission": (ASSIGNMENT, "assignment"),
	"LMS Quiz Submission": (QUIZ, "quiz"),
	"LMS Programming Exercise Submission": (EXERCISE, "exercise"),
}
SETTINGS = ("schedule_start", "schedule_end")
# The assessment's evaluators in a batch: a label naming who is responsible for
# marking it. How several share the work is theirs to settle.
EVALUATOR = "LMS Batch Assessment Evaluator"


# --- Whose settings apply ----------------------------------------------------------


def batches_using(doctype: str, name: str, member: str | None = None) -> list[str]:
	"""The batches listing the assessment; with `member`, only those they are enrolled in."""
	batches = frappe.get_all(
		"LMS Assessment",
		{"parenttype": "LMS Batch", "assessment_type": doctype, "assessment_name": name},
		pluck="parent",
	)
	if member is None or not batches:
		return batches
	return frappe.get_all("LMS Batch Enrollment", {"member": member, "batch": ["in", batches]}, pluck="batch")


def _settings(doctype: str, name: str, member: str, batch=CURRENT) -> tuple[list, list]:
	"""([the batch], its setting rows) for `batch` (default: the learner's current one)."""
	batch = resolve(doctype, name, member, batch)
	batches = [batch] if batch else []
	if not batches:
		return [], []
	rows = frappe.get_all(
		ROW,
		{"assessment_type": doctype, "assessment_name": name, "batch": ["in", batches]},
		["name", "batch", *SETTINGS],
		order_by="creation",
	)
	return batches, rows


def evaluators_of(settings: list[str]) -> dict[str, list[str]]:
	"""Setting row name -> its evaluators, in the order chosen."""
	out = {}
	for row in frappe.get_all(
		EVALUATOR,
		{"parenttype": ROW, "parentfield": "evaluators", "parent": ["in", list(settings) or [""]]},
		["parent", "evaluator"],
		order_by="idx",
	):
		out.setdefault(row.parent, []).append(row.evaluator)
	return out


def own_window(doctype: str, name: str):
	"""The assessment's own window, or None if it sets none (a programming exercise never does)."""
	if doctype == EXERCISE:
		return None
	own = frappe.db.get_value(
		doctype, name, ["enable_scheduling", "schedule_start", "schedule_end"], as_dict=True
	)
	return own if own and own.enable_scheduling else None


def batch_window(row, own):
	"""A batch's window: its own times if it sets any, else the assessment's (`own`)."""
	return row if row and (row.schedule_start or row.schedule_end) else own


def _closed(window) -> bool:
	end = (window or {}).get("schedule_end")
	return bool(end) and now_datetime() > get_datetime(end)


def ta_can_edit(row, own) -> bool:
	"""A TA (staff who isn't the batch's instructor) moves only the close of an
	assessment whose window in this batch hasn't closed yet."""
	return not _closed(batch_window(row, own))


def window_for(doctype: str, name: str, member: str, now=None, batch=CURRENT):
	"""The learner's submission window in `batch` (default: their current one), with
	schedule_start/schedule_end, or None if open."""
	from lms.lms.deadline_exemption import exempts

	batch = resolve(doctype, name, member, batch)
	if exempts(doctype, name, member, now, batch):
		return None  # an instructor reopened it for them (deadline_exemption.py)
	batches, rows = _settings(doctype, name, member, batch)
	own = own_window(doctype, name)
	if not batches:
		return own
	return batch_window(rows[0] if rows else None, own)


def evaluators_for(doctype: str, name: str, member: str, batch=CURRENT) -> list[str]:
	"""The assessment's evaluators in `batch` (default: the learner's current one)."""
	rows = _settings(doctype, name, member, batch)[1]
	found = evaluators_of([row.name for row in rows])
	return list(dict.fromkeys(user for row in rows for user in found.get(row.name, [])))


def full_names(users: list[str]) -> str | None:
	"""The users' full names, joined: "Tara Assist, Ravi Kumar"."""
	if not users:
		return None
	names = dict(frappe.get_all("User", {"name": ["in", users]}, ["name", "full_name"], as_list=True))
	return ", ".join(names.get(user) or user for user in users)


def needs_evaluator(doctype: str, name: str) -> bool:
	"""A person marks it: an assignment, or a quiz of Open Ended questions (upstream's
	validate_open_ended_questions keeps a quiz all Open Ended or none)."""
	if doctype == ASSIGNMENT:
		return True
	return doctype == QUIZ and bool(
		frappe.db.exists("LMS Quiz Question", {"parent": name, "parenttype": QUIZ, "type": "Open Ended"})
	)


# --- Hooks in upstream controllers and endpoints ----------------------------------


def validate_windows(doc) -> None:
	"""Assignment submission validate: upstream's own window, then the batch's. A
	submission refused there leaves the file the learner uploaded for it attached to
	nothing: it is deleted once the request has rolled back."""
	try:
		doc.validate_schedule_window()
		validate_batch_window(doc)
	except frappe.ValidationError:
		_drop_upload_after_rollback(doc)
		raise


def _drop_upload_after_rollback(doc) -> None:
	url = doc.get("assignment_attachment")
	before = doc.get_doc_before_save()
	if not url or (before and before.get("assignment_attachment") == url):
		return  # nothing new uploaded with this save
	owner = frappe.session.user
	# A job of its own: the rollback undid this request's work, and a commit inside a
	# rollback callback would drop the callbacks queued after it.
	frappe.db.after_rollback.add(
		lambda: frappe.enqueue(
			"lms.lms.batch_assessment.drop_refused_upload",
			file_url=url,
			owner=owner,
			now=frappe.in_test,
		)
	)


def drop_refused_upload(file_url: str, owner: str) -> None:
	"""Delete `owner`'s records of the file at `file_url` that serve no document."""
	for file in frappe.get_all(
		"File", {"file_url": file_url, "owner": owner}, ["name", "attached_to_doctype", "attached_to_name"]
	):
		if file.attached_to_name and frappe.db.exists(file.attached_to_doctype, file.attached_to_name):
			continue  # serves a document: not this refused upload
		# nosemgrep: lms-unjustified-ignore-permissions - the learner's own upload; the refused submission was its only use
		frappe.delete_doc("File", file.name, ignore_permissions=True)


def validate_batch_window(doc) -> None:
	"""Assignment and programming exercise submission validate: a learner of a batch
	submits only inside its window, which overrides the assessment's own (upstream's
	check covers everyone else). Graders may work outside it."""
	if doc.flags.get("group_save"):
		return  # fork: group_work._hand_in checks the captain's window once, before it saves
	doctype, field = SUBMISSIONS[doc.doctype]
	check_batch_window(doctype, doc.get(field), doc.member, doc.get("batch"))


def check_batch_window(doctype: str, name: str, member: str, batch=CURRENT) -> None:
	"""Refuse a learner's submission outside its batch's window (default: their current batch's)."""
	if PRIVILEGED_ROLES & set(frappe.get_roles()) or not name:
		return
	batch = resolve(doctype, name, member, batch)
	if not batch:
		return
	window = window_for(doctype, name, member, batch=batch)
	if window:
		title = frappe.db.get_value(doctype, name, "title")
		assert_within_schedule(1, window.schedule_start, window.schedule_end, label=title or name)


def apply_batch_window(
	data: dict, submission: str | None = None, *, doctype: str = ASSIGNMENT, name: str | None = None
) -> dict:
	"""Upstream's schedule reads (get_assignment, and the quiz's submit, question and
	question-media reads): the schedule fields become the window in force for the
	session user, or for the learner whose assignment `submission` a grader opened."""
	name = name or data.get("name")
	member, batch = frappe.session.user, CURRENT
	if submission and submission != "new":
		if not isinstance(submission, str):
			frappe.throw(_("Invalid submission."))
		doc = frappe.get_doc("LMS Assignment Submission", submission)
		doc.check_permission("read")
		if doc.assignment != name:
			frappe.throw(_("That submission is not of this assignment."))
		member, batch = doc.member, doc.batch
	window = window_for(doctype, name, member, batch=batch)
	data.update(
		enable_scheduling=1 if window else 0,
		schedule_start=window.schedule_start if window else None,
		schedule_end=window.schedule_end if window else None,
	)
	if doctype == QUIZ:  # a learner checks nothing live; review comes once, after the last attempt
		from lms.lms.quiz_review import apply

		apply(data, name)
	return data


# --- Endpoints ------------------------------------------------------------------------


def _check_staff(batch) -> None:
	"""The batch's staff, who see its gradebook: they read the settings; instructors change them."""
	from lms.lms.frozen_view import hides

	if not isinstance(batch, str) or not (can_author_batch(batch) or evaluator_role_reads_batch(batch)):
		frappe.throw(_("You are not allowed to see this batch's settings."), frappe.PermissionError)
	if hides(batch):  # a frozen batch is its instructors' only
		frappe.throw(_("You are not allowed to see this batch's settings."), frappe.PermissionError)


def _check_instructor(batch) -> None:
	if not isinstance(batch, str) or not can_instruct_batch(batch):
		frappe.throw(_("Only the batch's instructors can do this."), frappe.PermissionError)


def _batch_assessments(batch: str) -> list:
	rows = frappe.get_all(
		"LMS Assessment",
		{"parenttype": "LMS Batch", "parent": batch, "assessment_type": ["in", TYPES]},
		["assessment_type", "assessment_name"],
		order_by="idx",
	)
	return list(dict.fromkeys((row.assessment_type, row.assessment_name) for row in rows))


@frappe.whitelist(methods=["POST"])
def get_batch_assessment_settings(batch: str) -> list:
	"""Each of the batch's assessments, in order, with its settings in this batch.
	An instructor changes them all; a TA only an open assessment's close (`can_edit`).
	Only an instructor chooses the evaluator (`can_choose_evaluator`)."""
	from lms.lms.group_work import setting_summary

	_check_staff(batch)
	can_choose_evaluator = can_instruct_batch(batch)
	rows = {
		(row.assessment_type, row.assessment_name): row
		for row in frappe.get_all(
			ROW, {"batch": batch}, ["name", "assessment_type", "assessment_name", *SETTINGS]
		)
	}
	evaluators = evaluators_of([row.name for row in rows.values()])
	everyone = list({user for users in evaluators.values() for user in users})
	names = dict(
		frappe.get_all("User", {"name": ["in", everyone or [""]]}, ["name", "full_name"], as_list=True)
	)
	out = []
	for doctype, name in _batch_assessments(batch):
		row = rows.get((doctype, name)) or {}
		chosen = evaluators.get(row.get("name"), [])
		own = own_window(doctype, name) or {}
		out.append(
			{
				"assessment_type": doctype,
				"assessment_name": name,
				"needs_evaluator": needs_evaluator(doctype, name),
				"has_own_window": doctype != EXERCISE,
				"evaluators": chosen,
				"evaluator_names": [names.get(user) or user for user in chosen],
				"evaluator_name": ", ".join(names.get(user) or user for user in chosen) or None,
				# Shown, muted, where the batch sets no times: the window then in force.
				"own_start": own.get("schedule_start"),
				"own_end": own.get("schedule_end"),
				"can_edit": can_choose_evaluator or ta_can_edit(row, own),
				"can_choose_evaluator": can_choose_evaluator,
			}
			| {field: row.get(field) for field in SETTINGS}
			| setting_summary(batch, doctype, name)
		)
	return out


@frappe.whitelist(methods=["POST"])
def save_batch_assessment_setting(
	batch: str,
	assessment_type: str,
	assessment_name: str,
	evaluators: list | str | None = None,
	schedule_start: str | None = None,
	schedule_end: str | None = None,
) -> list:
	"""One assessment's settings in the batch, from the Assessments list's edit dialog.
	Its instructors change them all; a TA only an open assessment's close."""
	_check_staff(batch)
	if (assessment_type, assessment_name) not in _batch_assessments(batch):
		frappe.throw(_("That assessment is not part of this batch."))
	from lms.lms.group_work import check_everyone_grouped

	check_everyone_grouped(batch, assessment_type, assessment_name)  # group work
	filters = {"batch": batch, "assessment_type": assessment_type, "assessment_name": assessment_name}
	name = frappe.db.get_value(ROW, filters)
	doc = frappe.get_doc(ROW, name) if name else frappe.new_doc(ROW)
	if isinstance(evaluators, str):
		evaluators = frappe.parse_json(evaluators) if evaluators.strip() else []
	if not isinstance(evaluators, list | type(None)) or not all(isinstance(u, str) for u in evaluators or []):
		frappe.throw(_("Evaluators must be a list of users."))
	evaluators = list(dict.fromkeys(user for user in evaluators or [] if user))
	if evaluators != [row.evaluator for row in doc.get("evaluators") or []]:
		_check_instructor(batch)
	if not can_instruct_batch(batch):
		own = own_window(assessment_type, assessment_name)
		if not ta_can_edit(doc if name else None, own):
			frappe.throw(_("You can only change when an open assessment closes."), frappe.PermissionError)
		if not schedule_end:
			frappe.throw(_("Choose when the assessment closes."))
		# The opening in force stays, even when it was the assessment's own.
		schedule_start = (batch_window(doc if name else None, own) or {}).get("schedule_start")
	doc.update(filters)
	doc.set("evaluators", [{"evaluator": user} for user in evaluators])
	doc.update(
		{
			"schedule_start": schedule_start or None,
			"schedule_end": schedule_end or None,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; the batch's staff (an instructor for the evaluator, a TA for an open assessment's close) was checked above
	doc.save(ignore_permissions=True)
	return get_batch_assessment_settings(batch)


@frappe.whitelist(methods=["POST"])
def get_my_window(doctype: str, name: str) -> dict:
	"""The session learner's window in force, for a page upstream gives no schedule
	(the programming exercise page): its ISO times and whether it blocks now."""
	if doctype not in TYPES or not isinstance(name, str):
		frappe.throw(_("Invalid assessment."))
	from lms.lms.permissions import can_access_assessment

	if not can_access_assessment(doctype, name):
		frappe.throw(_("You do not have access to this assessment."), frappe.PermissionError)
	window = window_for(doctype, name, frappe.session.user)
	return enrich_schedule_payload(
		{
			"enable_scheduling": 1 if window else 0,
			"schedule_start": window.schedule_start if window else None,
			"schedule_end": window.schedule_end if window else None,
		}
	)


@frappe.whitelist(methods=["POST"])
def get_assigned_evaluator(submission: str) -> str | None:
	"""The full names of a quiz submission's batch's evaluators, for the marking page.
	(An assignment's comes with get_grading_lock.)"""
	if not isinstance(submission, str) or not submission:
		frappe.throw(_("Invalid submission."))
	doc = frappe.get_doc("LMS Quiz Submission", submission)
	doc.check_permission("read")
	return full_names(evaluators_for(QUIZ, doc.quiz, doc.member, doc.batch))


def batch_graders(batch: str) -> list[str]:
	"""Of the users who can grade, those who reach the batch's submissions: its
	instructors, and its Graders while it isn't frozen (submission_batch.reaches_batch)."""
	from lms.lms.submission_batch import reaches_batch

	return [user for user in grader_names() if reaches_batch(batch, user)]


def grader_names() -> list[str]:
	return frappe.get_all(
		"Has Role",
		filters={"role": ["in", list(PRIVILEGED_ROLES)], "parenttype": "User"},
		pluck="parent",
		distinct=True,
	)


@frappe.whitelist(methods=["POST"])
def search_graders(
	doctype: str,
	txt: str,
	searchfield: str | None = None,
	start: int = 0,
	page_len: int = 10,
	filters: dict | str | None = None,
):
	"""search_link `query` for the evaluators picker: for the batch's instructors (`filters`
	names the batch), the users who can grade and reach its submissions. No one else is
	offered: an evaluator outside the batch couldn't open its work."""
	filters = frappe.parse_json(filters) if isinstance(filters, str) and filters.strip() else filters or {}
	batch = filters.get("batch") if isinstance(filters, dict) else None
	_check_instructor(batch)
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))
	graders = batch_graders(batch)
	if not graders:
		return []
	return frappe.get_all(
		"User",
		filters=[
			["name", "in", graders],
			["name", "not in", ["Administrator", "Guest"]],
			["enabled", "=", 1],
		],
		or_filters=[
			["name", "like", f"%{txt}%"],
			["full_name", "like", f"%{txt}%"],
			["email", "like", f"%{txt}%"],  # a site may name users by a random ID
		],
		fields=["name", "full_name"],
		order_by="full_name asc",
		limit_start=cint(start),
		limit_page_length=cint(page_len),
		as_list=True,
	)
