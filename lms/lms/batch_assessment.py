"""Fork: an assessment's settings in each batch that runs it: who marks it there, and when
that batch's learners may submit. Rows of LMS Batch Assessment Setting.

A batch that sets an open or close time replaces the assessment's own schedule for its
learners. Evaluators are a label: how several share the marking is theirs to settle."""

from datetime import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, now_datetime

from lms.lms.access.assessment_placements import running_batches
from lms.lms.access.batch import can_edit_batch, is_batch_staff
from lms.lms.access.submission import enrolled_since
from lms.lms.people import EDITOR, GRADER, can_grade, is_grader

SETTING = "LMS Batch Assessment Setting"
ASSIGNMENT, QUIZ = "LMS Assignment", "LMS Quiz"
# Programming exercises are left out while upstream keeps their runs paused.
ASSESSMENTS = (ASSIGNMENT, QUIZ)


def learner_batch(doctype: str, name: str, member: str) -> str | None:
	"""The batch `member`'s next submission is filed in (set_submission_scope)."""
	return next(
		iter(enrolled_since("LMS Batch Enrollment", "batch", running_batches(doctype, name), member)), None
	)


def apply_batch_window(details: dict, doctype: str, name: str, batch: str | None = None) -> dict:
	"""`details`, with its schedule fields replaced by the window of `batch` (default: the
	session learner's) when that batch sets one."""
	windows = {
		row.batch: row
		for row in frappe.get_all(
			SETTING,
			{"assessment_type": doctype, "assessment_name": name},
			["batch", "schedule_start", "schedule_end"],
		)
		if row.schedule_start or row.schedule_end
	}
	if windows:
		batch = batch or learner_batch(doctype, name, frappe.session.user)
		if row := windows.get(batch):
			details.update(
				enable_scheduling=1, schedule_start=row.schedule_start, schedule_end=row.schedule_end
			)
	return details


def own_window(doctype: str, name: str) -> frappe._dict:
	window = frappe.db.get_value(
		doctype, name, ["enable_scheduling", "schedule_start", "schedule_end"], as_dict=True
	)
	return window if window and window.enable_scheduling else frappe._dict()


def window_in(row: dict | None, doctype: str, name: str) -> dict:
	"""The window in force in the batch whose setting is `row`."""
	return row if row and (row.schedule_start or row.schedule_end) else own_window(doctype, name)


def evaluators_of(settings: list[str]) -> dict[str, list[str]]:
	evaluators: dict[str, list[str]] = {}
	for row in frappe.get_all(
		"LMS Batch Assessment Evaluator",
		{"parenttype": SETTING, "parent": ["in", settings]},
		["parent", "evaluator"],
		order_by="idx",
	):
		evaluators.setdefault(row.parent, []).append(row.evaluator)
	return evaluators


def evaluators_in(batch: str | None, doctype: str, name: str) -> list[str]:
	setting = batch and frappe.db.get_value(
		SETTING, {"batch": batch, "assessment_type": doctype, "assessment_name": name}
	)
	return evaluators_of([setting]).get(setting, []) if setting else []


def needs_evaluator(doctype: str, name: str) -> bool:
	"""A person marks it: an assignment, or a quiz of Open Ended questions."""
	return doctype == ASSIGNMENT or bool(
		frappe.db.exists("LMS Quiz Question", {"parent": name, "parenttype": QUIZ, "type": "Open Ended"})
	)


def batch_graders(batch: str) -> list[str]:
	"""The batch's people who can mark its work."""
	people = frappe.get_all(
		"LMS Role Assignment",
		{
			"parenttype": "LMS Batch",
			"parent": batch,
			"parentfield": "people",
			"role": ["in", [EDITOR, GRADER]],
		},
		pluck="member",
		order_by="idx",
	)
	return [user for user in dict.fromkeys(people) if can_grade(user)]


def delete_batch_settings(doc: Document, method: str | None = None) -> None:
	"""LMS Batch on_trash: the settings link to the batch, so they go first."""
	settings = frappe.get_all(SETTING, {"batch": doc.name}, pluck="name")
	frappe.db.delete("LMS Batch Assessment Evaluator", {"parent": ["in", settings]})
	frappe.db.delete(SETTING, {"batch": doc.name})


def _can_move_close(row: dict | None, doctype: str, name: str) -> bool:
	end = window_in(row, doctype, name).get("schedule_end")
	return not end or now_datetime() <= get_datetime(end)


def _check_runs(batch: str, doctype: str, name: str) -> None:
	if doctype not in ASSESSMENTS or not frappe.db.exists(
		"LMS Assessment",
		{"parenttype": "LMS Batch", "parent": batch, "assessment_type": doctype, "assessment_name": name},
	):
		frappe.throw(_("That assessment is not part of this batch."))


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_batch_assessment_settings(batch: str) -> dict:
	"""For the batch's staff: each assessment's settings in it, and the people who may mark."""
	if not is_batch_staff(batch):
		frappe.throw(_("You are not allowed to see this batch's settings."), frappe.PermissionError)
	edits, grades = can_edit_batch(batch), is_grader(frappe.session.user, None, batch)
	rows = {
		(row.assessment_type, row.assessment_name): row
		for row in frappe.get_all(
			SETTING,
			{"batch": batch},
			["name", "assessment_type", "assessment_name", "schedule_start", "schedule_end"],
		)
	}
	evaluators = evaluators_of([row.name for row in rows.values()])
	graders = batch_graders(batch)
	people = {*graders, *(user for users in evaluators.values() for user in users)}
	names = dict(frappe.get_all("User", {"name": ["in", list(people)]}, ["name", "full_name"], as_list=True))
	settings = []
	for doctype, name in frappe.get_all(
		"LMS Assessment",
		{"parenttype": "LMS Batch", "parent": batch, "assessment_type": ["in", ASSESSMENTS]},
		["assessment_type", "assessment_name"],
		as_list=True,
	):
		row = rows.get((doctype, name))
		chosen = evaluators.get(row.name, []) if row else []
		window = window_in(row, doctype, name)
		settings.append(
			{
				"assessment_type": doctype,
				"assessment_name": name,
				"needs_evaluator": needs_evaluator(doctype, name),
				"evaluators": chosen,
				"evaluator_names": [names.get(user) or user for user in chosen],
				"schedule_start": row.schedule_start if row else None,
				"schedule_end": row.schedule_end if row else None,
				"opens": window.get("schedule_start"),
				"closes": window.get("schedule_end"),
				"can_edit": edits or (grades and _can_move_close(row, doctype, name)),
				"can_edit_all": edits,
			}
		)
	return {
		"assessments": settings,
		"graders": [{"value": user, "label": names.get(user) or user} for user in graders],
	}


@frappe.whitelist(methods=["POST"])
def save_batch_assessment_setting(
	batch: str,
	assessment_type: str,
	assessment_name: str,
	evaluators: list[str] | None = None,
	schedule_start: str | datetime | None = None,
	schedule_end: str | datetime | None = None,
) -> None:
	"""The batch's editors set everything; its Graders only move the close of an assessment
	that is still open, so the rest of what they send is ignored."""
	edits = can_edit_batch(batch)
	if not edits and not is_grader(frappe.session.user, None, batch):
		frappe.throw(_("You are not allowed to change this batch's settings."), frappe.PermissionError)
	_check_runs(batch, assessment_type, assessment_name)
	key = {"batch": batch, "assessment_type": assessment_type, "assessment_name": assessment_name}
	name = frappe.db.get_value(SETTING, key)
	doc = frappe.get_doc(SETTING, name) if name else frappe.new_doc(SETTING, **key)
	if edits:
		doc.set("evaluators", [{"evaluator": user} for user in dict.fromkeys(evaluators or [])])
		doc.schedule_start = schedule_start or None
	else:
		if not _can_move_close(doc, assessment_type, assessment_name):
			frappe.throw(_("You can only change when an open assessment closes."), frappe.PermissionError)
		if not schedule_end:
			frappe.throw(_("Choose when the assessment closes."))
		# The opening in force stays, even when it was the assessment's own.
		doc.schedule_start = window_in(doc, assessment_type, assessment_name).get("schedule_start")
	doc.schedule_end = schedule_end or None
	# nosemgrep: lms-unjustified-ignore-permissions - the caller edits or grades this batch, checked above; the doctype is System Manager only
	doc.save(ignore_permissions=True)
