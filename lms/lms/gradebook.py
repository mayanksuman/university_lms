"""Fork: a batch's gradebook: weighted groups, grade scales, and exams held outside the LMS.

The server checks who asks, returns raw marks and stores the settings. Every percentage,
group mark, final mark and grade is worked out in the browser (frontend/src/utils/gradebook.ts
and gradeScales.ts). Only the batch's editors see it; a learner sees their own final."""

from collections.abc import Container
from typing import NamedTuple

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, get_datetime, now_datetime

from lms.lms.access.batch import can_edit_batch
from lms.lms.batch_assessment import ASSESSMENTS, ASSIGNMENT, QUIZ, SETTING, window_in
from lms.lms.frozen_batch import freeze, is_frozen, refuse_change
from lms.lms.learner_methods import allow_learners
from lms.lms.student_view import batch_learners

GRADING = "LMS Batch Grading"
EXTERNAL = "LMS External Assessment"
EXERCISE = "LMS Programming Exercise"
DEFAULT_GRADES = (
	("A", 10, 0),
	("A-", 9, 0),
	("B", 8, 0),
	("B-", 7, 0),
	("C", 6, 0),
	("C-", 5, 0),
	("D", 4, 0),
	("E", 3, 0),
	("F", 0, 1),
)


class Marks(NamedTuple):
	"""One assessment in one batch: what it is out of, and the learners who submitted it."""

	maximum: float
	by_member: dict[str, dict]


def check_editor(batch: str) -> None:
	if not can_edit_batch(batch):
		frappe.throw(_("Only the batch's instructors can do this."), frappe.PermissionError)


def grading_of(batch: str) -> Document:
	if frappe.db.exists(GRADING, batch):
		return frappe.get_doc(GRADING, batch)
	return frappe.new_doc(GRADING, batch=batch)


def delete_batch_gradebook(doc: Document, method: str | None = None) -> None:
	"""LMS Batch on_trash: these link to the batch, so they go first."""
	exams = frappe.get_all(EXTERNAL, {"batch": doc.name}, pluck="name")
	for doctype, names in ((GRADING, [doc.name]), (EXTERNAL, exams)):
		for name in names:
			# nosemgrep: lms-unjustified-ignore-permissions - the batch they belong to is being deleted
			frappe.delete_doc(doctype, name, ignore_permissions=True, ignore_missing=True)


def learners_of(batch: str) -> dict[str, str]:
	"""User -> enrollment, without staff previewing the batch. The browser gets the enrollment,
	never the user ID."""
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	return dict(
		frappe.qb.from_(enrollment)
		.select(enrollment.member, enrollment.name)
		.where(batch_learners(batch))
		.orderby(enrollment.creation)
		.run()
	)


def assessments_of(batch: str) -> list[frappe._dict]:
	"""The batch's assessments in its own order, then its external ones."""
	rows = frappe.get_all(
		"LMS Assessment",
		{"parent": batch, "parenttype": "LMS Batch", "assessment_type": ["in", [*ASSESSMENTS, EXERCISE]]},
		["name as row", "assessment_type as type", "assessment_name as name"],
		order_by="idx",
	)
	return rows + [
		frappe._dict(row=name, type=EXTERNAL, name=name)
		for name in frappe.get_all(EXTERNAL, {"batch": batch}, pluck="name", order_by="creation")
	]


def marks_in(batch: str, doctype: str, name: str, learners: Container[str]) -> Marks:
	if doctype == QUIZ:
		found = _quiz_marks(batch, name)
	elif doctype == EXTERNAL:
		found = _external_marks(name)
	else:
		found = _submission_marks(batch, doctype, name)
	return Marks(found.maximum, {user: mark for user, mark in found.by_member.items() if user in learners})


def _mark(obtained: float | None, maximum: float, passed: bool | None = None, *, graded: bool = True) -> dict:
	return {
		"state": "graded" if graded else "not_graded",
		"obtained": obtained if graded else None,
		"maximum": maximum,
		"passed": passed if graded else None,
	}


def _quiz_marks(batch: str, quiz: str) -> Marks:
	"""Each learner's best attempt: the highest share of the marks, the latest on a tie."""
	attempts = frappe.get_all(
		"LMS Quiz Submission",
		{"quiz": quiz, "batch": batch},
		["name", "member", "score", "score_out_of", "evaluated_on"],
		order_by="creation",
	)
	best = {}
	for attempt in sorted(
		attempts, key=lambda a: flt(a.score) / flt(a.score_out_of) if a.score_out_of else 0
	):
		best[attempt.member] = attempt
	unmarked = [attempt.name for attempt in best.values() if not attempt.evaluated_on]
	waiting = set(
		frappe.get_all(
			"LMS Quiz Result", {"parent": ["in", unmarked], "question_type": "Open Ended"}, pluck="parent"
		)
	)
	return Marks(
		flt(frappe.db.get_value(QUIZ, quiz, "total_marks")),
		{
			member: _mark(flt(a.score), flt(a.score_out_of), graded=a.name not in waiting)
			for member, a in best.items()
		},
	)


def _submission_marks(batch: str, doctype: str, name: str) -> Marks:
	field, passed = ("assignment", "Pass") if doctype == ASSIGNMENT else ("exercise", "Passed")
	maximum = flt(frappe.db.get_value(doctype, name, "max_marks"))
	return Marks(
		maximum,
		{
			row.member: _mark(
				flt(row.obtained_marks) if maximum else None,
				maximum,
				row.status == passed,
				graded=row.status in (passed, "Fail", "Failed"),
			)
			for row in frappe.get_all(
				f"{doctype} Submission",
				{field: name, "batch": batch},
				["member", "status", "obtained_marks"],
				order_by="modified",
			)
		},
	)


def _external_marks(name: str) -> Marks:
	"""A learner without a mark was absent, as one who did not submit."""
	maximum = flt(frappe.db.get_value(EXTERNAL, name, "max_marks"))
	rows = frappe.get_all("LMS External Mark", {"parent": name, "parenttype": EXTERNAL}, ["member", "marks"])
	return Marks(maximum, {row.member: _mark(flt(row.marks), maximum) for row in rows})


def window_closed(batch: str, doctype: str, name: str) -> bool:
	"""The batch's learners can no longer submit, so work not in by now is missed."""
	if doctype not in ASSESSMENTS:
		return False
	row = frappe.db.get_value(
		SETTING,
		{"batch": batch, "assessment_type": doctype, "assessment_name": name},
		["schedule_start", "schedule_end"],
		as_dict=True,
	)
	end = window_in(row, doctype, name).get("schedule_end")
	return bool(end) and now_datetime() > get_datetime(end)


def waits_for_others(marks: Marks, member: str) -> bool:
	"""Whether someone else's submission is still to be graded (lms/lms/result_release.py)."""
	return any(mark["state"] == "not_graded" and user != member for user, mark in marks.by_member.items())


def build_gradebook(batch: str, learners: dict[str, str], viewer: str | None = None) -> dict:
	"""The groups, and each assessment with the marks of `learners` (user -> key in the answer).

	An assessment is in play once anyone in the batch is graded on it or its window has closed:
	from then on, work not submitted counts 0. For a learner (`viewer`) one whose results are
	held is still to come."""
	grading = grading_of(batch)
	groups = {(item.assessment_type, item.assessment_name): item.grade_group for item in grading.group_items}
	everyone = learners_of(batch)
	assessments, marks = [], {}
	for each in assessments_of(batch):
		found = marks_in(batch, each.type, each.name, everyone)
		held = bool(viewer) and waits_for_others(found, viewer)
		if held:
			found = Marks(found.maximum, {})
		assessments.append(
			{
				**each,
				"title": frappe.db.get_value(each.type, each.name, "title") or each.name,
				"group": groups.get((each.type, each.name)),
				"max_marks": found.maximum,
				"pass_fail": each.type != QUIZ and not found.maximum,
				"in_play": not held
				and (
					any(mark["state"] == "graded" for mark in found.by_member.values())
					or window_closed(batch, each.type, each.name)
				),
			}
		)
		marks[each.row] = {
			key: found.by_member[user] for user, key in learners.items() if user in found.by_member
		}
	return {
		"groups": [
			{"name": row.group_name, "weight": flt(row.weight), "best_of": cint(row.best_of)}
			for row in grading.groups
		],
		"assessments": assessments,
		"marks": marks,
	}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_gradebook(batch: str) -> dict:
	"""For the batch's editors: everything the Gradebook tab shows."""
	check_editor(batch)
	learners = learners_of(batch)
	users = {
		user.name: user
		for user in frappe.get_all(
			"User", {"name": ["in", list(learners)]}, ["name", "full_name", "username", "roll_number"]
		)
	}
	return {
		"title": frappe.db.get_value("LMS Batch", batch, "title"),
		"students": [
			{
				"student": enrollment,
				"full_name": users[user].full_name,
				"roll": users[user].roll_number or users[user].username or "",
			}
			for user, enrollment in learners.items()
			if user in users
		],
		"grading": get_grading(batch),
		**build_gradebook(batch, learners),
	}


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_my_marks(batch: str) -> dict:
	"""A learner's own marks in their batch, under the key "me", and never the grades."""
	user = frappe.session.user
	if is_frozen(batch) or user not in learners_of(batch):
		frappe.throw(_("You are not enrolled in this batch."), frappe.PermissionError)
	return build_gradebook(batch, {user: "me"}, viewer=user)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_grading(batch: str) -> dict:
	"""For the batch's editors: the grade list, its scale and the external assessments."""
	check_editor(batch)
	grading = grading_of(batch)
	grades = [(row.grade, row.grade_point, row.is_fail, row.min_marks) for row in grading.grades]
	return {
		"saved": bool(grades),
		"grades": [
			{"grade": grade, "grade_point": flt(point), "is_fail": bool(fail), "min_marks": flt(cutoff)}
			for grade, point, fail, cutoff in grades or [(*row, 0) for row in DEFAULT_GRADES]
		],
		"scale_method": grading.scale_method,
		"scale_inputs": grading.scale_inputs,
		"finalized": bool(grading.finalized),
		"finalized_by": grading.finalized_by,
		"finalized_on": grading.finalized_on,
		"frozen": is_frozen(batch),
		"external": frappe.get_all(
			EXTERNAL, {"batch": batch}, ["name", "title", "max_marks"], order_by="creation"
		),
	}


def _save(doc: Document) -> None:
	# nosemgrep: lms-unjustified-ignore-permissions - a System Manager only doctype; every caller checked the batch's editor first
	doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def save_grade_groups(batch: str, groups: list[dict], mapping: dict[str, str | None]) -> None:
	"""`groups` as {name, weight, best_of}; `mapping`: assessment row -> its group's name."""
	check_editor(batch)
	grading = grading_of(batch)
	grading.set(
		"groups",
		[
			{
				"group_name": row.get("name"),
				"weight": flt(row.get("weight")),
				"best_of": cint(row.get("best_of")),
			}
			for row in groups
		],
	)
	grading.set(
		"group_items",
		[
			{"assessment_type": each.type, "assessment_name": each.name, "grade_group": mapping[each.row]}
			for each in assessments_of(batch)
			if mapping.get(each.row)
		],
	)
	_save(grading)


@frappe.whitelist(methods=["POST"])
def save_grading(
	batch: str,
	grades: list[dict],
	scale_method: str | None = None,
	scale_inputs: str | None = None,
	finalize: bool = False,
) -> None:
	"""The grade list and, with a `scale_method`, its cutoffs. `finalize` finalizes or reopens."""
	check_editor(batch)
	grading = grading_of(batch)
	grading.set(
		"grades",
		[
			{
				"grade": str(row.get("grade") or "").strip(),
				"grade_point": flt(row.get("grade_point")),
				"is_fail": cint(row.get("is_fail")),
				"min_marks": flt(row.get("min_marks")),
			}
			for row in grades
		],
	)
	grading.scale_method = scale_method or None
	grading.scale_inputs = scale_inputs or None
	grading.finalized = cint(finalize)
	grading.finalized_by = frappe.utils.get_fullname() if finalize else None
	grading.finalized_on = now_datetime() if finalize else None
	_save(grading)


@frappe.whitelist(methods=["POST"])
def freeze_batch(batch: str) -> None:
	"""Close the batch for good (lms/lms/frozen_batch.py), once its scale is finalized and all
	submitted work that counts is graded. Work never submitted is missed, not waiting."""
	check_editor(batch)
	grading = grading_of(batch)
	refuse_change(batch)
	if not grading.finalized:
		frappe.throw(_("Finalize the grade scale before you freeze the batch."))
	if _waits_for_grading(batch):
		frappe.throw(_("Every learner's work must be graded before the batch is frozen."))
	freeze(grading)


def _waits_for_grading(batch: str) -> bool:
	"""Whether an assessment in a group has work to grade, or hasn't been reached yet; or tests
	are still running on a submission."""
	gradebook = build_gradebook(batch, {user: user for user in learners_of(batch)})
	for each in gradebook["assessments"]:
		marks = gradebook["marks"][each["row"]].values()
		if each["group"] and (not each["in_play"] or any(mark["state"] == "not_graded" for mark in marks)):
			return True
	running = {"batch": batch, "auto_status": ["in", ["Queued", "Running"]]}
	return bool(frappe.db.exists("LMS Assignment Submission", running))


@frappe.whitelist(methods=["POST"])
def save_external_assessments(batch: str, exams: list[dict]) -> None:
	"""The batch's external assessments, as {name (none for a new one), title, max_marks}. One
	left out is deleted with its marks."""
	check_editor(batch)
	existing = set(frappe.get_all(EXTERNAL, {"batch": batch}, pluck="name"))
	kept = {exam["name"] for exam in exams if exam.get("name")}
	if kept - existing:
		frappe.throw(_("That assessment is not part of this batch."))
	for name in existing - kept:
		# nosemgrep: lms-unjustified-ignore-permissions - as _save
		frappe.delete_doc(EXTERNAL, name, ignore_permissions=True)
	for exam in exams:
		doc = (
			frappe.get_doc(EXTERNAL, exam["name"])
			if exam.get("name")
			else frappe.new_doc(EXTERNAL, batch=batch)
		)
		doc.title, doc.max_marks = exam.get("title"), exam.get("max_marks")
		_save(doc)


@frappe.whitelist(methods=["POST"])
def upload_external_marks(batch: str, exam: str, marks: dict[str, float | None]) -> None:
	"""`marks`: enrollment -> mark, or None to clear it. One bad mark refuses them all."""
	check_editor(batch)
	if frappe.db.get_value(EXTERNAL, exam, "batch") != batch:
		frappe.throw(_("That assessment is not part of this batch."))
	member_of = {enrollment: user for user, enrollment in learners_of(batch).items()}
	if set(marks) - set(member_of):
		frappe.throw(_("Some of these learners are no longer in this batch. Download the template again."))
	doc = frappe.get_doc(EXTERNAL, exam)
	stored = {row.member: row.marks for row in doc.marks}
	stored.update({member_of[enrollment]: mark for enrollment, mark in marks.items()})
	doc.set("marks", [{"member": user, "marks": mark} for user, mark in stored.items() if mark is not None])
	_save(doc)
