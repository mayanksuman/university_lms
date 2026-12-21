"""The batch gradebook (spec-batch-gradebook.md).

The server only checks who may see what, returns raw marks and stores settings: the
groups and weights, the grade list and scale, and the freeze. Every percentage,
group mark, final mark and grade is worked out in the browser (frontend/src/utils/
gradebook.ts and gradeScales.ts). Grades are for the batch's instructors only.
"""

import base64
import json
import os

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime

from lms.lms.permissions import can_instruct_batch

GRADING = "LMS Batch Grading"
EXTERNAL = "LMS External Assessment"
SUBMISSIONS = {
	"LMS Assignment": ("LMS Assignment Submission", "assignment"),
	"LMS Quiz": ("LMS Quiz Submission", "quiz"),
	"LMS Programming Exercise": ("LMS Programming Exercise Submission", "exercise"),
}
DEFAULT_GRADES = [
	("A", 10, 0),
	("A-", 9, 0),
	("B", 8, 0),
	("B-", 7, 0),
	("C", 6, 0),
	("C-", 5, 0),
	("D", 4, 0),
	("E", 3, 0),
	("F", 0, 1),
]
ARCHIVE_FOLDER = ("private", "files", "batch_archives")
ARCHIVE_KEEP_HOURS = 24  # from when it is built; the email says so (batch_archive.py)


# --- Access ------------------------------------------------------------------


# The gradebook (marks included) is its instructors' alone: no Batch Evaluator sees it,
# tagged on the batch or not. A TA still grades each submission they review.
def _check_instructor(batch: str) -> None:
	if not isinstance(batch, str) or not can_instruct_batch(batch):
		frappe.throw(_("Only the batch's instructors can do this."), frappe.PermissionError)


def _grading(batch: str, create: bool = False):
	if frappe.db.exists(GRADING, batch):
		return frappe.get_doc(GRADING, batch)
	return frappe.get_doc({"doctype": GRADING, "batch": batch}) if create else None


def _check_not_frozen(grading) -> None:
	if grading and grading.frozen:
		frappe.throw(_("This batch is frozen: its gradebook can't change any more."))


def _save(grading) -> None:
	# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; every caller checked the batch's staff first
	grading.save(ignore_permissions=True)


# --- Raw marks -----------------------------------------------------------------


def _students(batch: str) -> dict:
	"""member (User) -> enrollment name. Rows are keyed by enrollment, so no email leaves the server."""
	rows = frappe.get_all("LMS Batch Enrollment", {"batch": batch}, ["name", "member"], order_by="creation")
	return {row.member: row.name for row in rows}


def _assessments(batch: str) -> list:
	"""The batch's assessments in order, then its external (offline) ones."""
	rows = frappe.get_all(
		"LMS Assessment",
		{"parent": batch, "parenttype": "LMS Batch"},
		["name", "assessment_type", "assessment_name"],
		order_by="idx",
	)
	return rows + [
		frappe._dict(name=name, assessment_type=EXTERNAL, assessment_name=name)
		for name in frappe.get_all(EXTERNAL, {"batch": batch}, pluck="name", order_by="creation")
	]


def best_quiz_attempts(quiz: str, members: list, batch: str) -> dict:
	"""member -> their best attempt in `batch` (by score / score_out_of, latest on a tie),
	the one that counts."""
	rows = frappe.get_all(
		"LMS Quiz Submission",
		{"quiz": quiz, "member": ["in", members or [""]], "batch": batch},
		["name", "member", "score", "score_out_of", "evaluated_on", "creation"],
		order_by="creation",
	)
	best = {}
	for row in rows:
		ratio = flt(row.score) / flt(row.score_out_of) if flt(row.score_out_of) else 0
		if row.member not in best or ratio >= best[row.member][0]:
			best[row.member] = (ratio, row)
	return {member: row for member, (_ratio, row) in best.items()}


def assessment_marks(assessment_type: str, assessment_name: str, members: list, batch: str) -> dict:
	"""member -> {state, obtained, maximum, passed} for one assessment in `batch`: by
	(assessment, batch, member), so work from another batch never counts. Raw: nothing
	is calculated."""
	if assessment_type == EXTERNAL:
		return _external_marks(assessment_name, members)
	if assessment_type not in SUBMISSIONS:
		return {}
	doctype, field = SUBMISSIONS[assessment_type]
	out = {}
	if assessment_type == "LMS Quiz":
		maximum = flt(frappe.db.get_value("LMS Quiz", assessment_name, "total_marks"))
		best = best_quiz_attempts(assessment_name, members, batch)
		open_ended = set(
			frappe.get_all(
				"LMS Quiz Result",
				{
					"parent": ["in", [row.name for row in best.values()] or [""]],
					"parenttype": doctype,
					"question_type": "Open Ended",
				},
				pluck="parent",
			)
		)
		for member, row in best.items():
			ungraded = row.name in open_ended and not row.evaluated_on
			out[member] = {
				"state": "not_graded" if ungraded else "graded",
				"obtained": None if ungraded else flt(row.score),
				"maximum": flt(row.score_out_of),
				"passed": None,
			}
	else:
		maximum = flt(frappe.db.get_value(assessment_type, assessment_name, "max_marks"))
		passed, ungraded = (
			("Pass", ("", "Not Graded", "Not Applicable", None))
			if assessment_type == "LMS Assignment"
			else ("Passed", ("", None))
		)
		rows = frappe.get_all(
			doctype,
			{field: assessment_name, "member": ["in", members or [""]], "batch": batch},
			["member", "status", "obtained_marks"],
			order_by="modified",
		)
		for row in rows:
			graded = row.status not in ungraded
			out[row.member] = {
				"state": "graded" if graded else "not_graded",
				"obtained": flt(row.obtained_marks) if graded and maximum else None,
				"maximum": maximum,
				"passed": row.status == passed if graded else None,
			}
	for member in members:
		out.setdefault(member, {"state": "none", "obtained": None, "maximum": maximum, "passed": None})
	return out


def _external_marks(name: str, members: list) -> dict:
	"""A mark uploaded is graded. A learner with none was absent: not submitted, which counts 0
	once anyone has a mark (in play) and never holds up freezing; none for anyone is not reached."""
	maximum = flt(frappe.db.get_value(EXTERNAL, name, "max_marks"))
	uploaded = {
		m.member: flt(m.marks)
		for m in frappe.get_all(
			"LMS External Mark", {"parent": name, "parenttype": EXTERNAL}, ["member", "marks"]
		)
	}
	return {
		member: {
			"state": "graded" if member in uploaded else "none",
			"obtained": uploaded.get(member),
			"maximum": maximum,
			"passed": None,
		}
		for member in members
	}


def _assessment_row(batch: str, row: str):
	found = frappe.db.get_value(
		"LMS Assessment",
		{"name": row, "parent": batch, "parenttype": "LMS Batch"},
		["name", "assessment_type", "assessment_name"],
		as_dict=True,
	)
	if not found and frappe.db.get_value(EXTERNAL, row, "batch") == batch:
		found = frappe._dict(name=row, assessment_type=EXTERNAL, assessment_name=row)
	if not found:
		frappe.throw(_("That assessment is not part of this batch."), frappe.DoesNotExistError)
	return found


def _setup(batch: str) -> dict:
	grading = _grading(batch)
	group_of = {
		(i.assessment_type, i.assessment_name): i.grade_group
		for i in (grading.group_items if grading else [])
	}
	assessments = []
	for row in _assessments(batch):
		if row.assessment_type not in SUBMISSIONS and row.assessment_type != EXTERNAL:
			continue
		values = frappe.db.get_value(row.assessment_type, row.assessment_name, ["title"], as_dict=True) or {}
		max_marks = (
			None
			if row.assessment_type == "LMS Quiz"
			else flt(frappe.db.get_value(row.assessment_type, row.assessment_name, "max_marks"))
		)
		assessments.append(
			{
				"row": row.name,
				"type": row.assessment_type,
				"name": row.assessment_name,
				"title": values.get("title") or row.assessment_name,
				"group": group_of.get((row.assessment_type, row.assessment_name)),
				"pass_fail": max_marks == 0,
				"window_closed": window_closed(batch, row.assessment_type, row.assessment_name),
			}
		)
	groups = [
		{"name": g.group_name, "weight": flt(g.weight), "best_of": cint(g.best_of)}
		for g in (grading.groups if grading else [])
	]
	return {"groups": groups, "assessments": assessments, "frozen": bool(grading and grading.frozen)}


@frappe.whitelist(methods=["POST"])
def get_gradebook_setup(batch: str) -> dict:
	_check_instructor(batch)
	students = _students(batch)
	users = {
		u.name: u
		for u in frappe.get_all(
			"User",
			{"name": ["in", list(students) or [""]]},
			["name", "full_name", "username", "roll_number"],
		)
	}
	setup = _setup(batch)
	setup["title"] = frappe.db.get_value("LMS Batch", batch, "title")
	setup["students"] = [
		{
			"student": enrollment,
			"full_name": (users.get(member) or {}).get("full_name") or "",
			"roll": (users.get(member) or {}).get("roll_number")
			or (users.get(member) or {}).get("username")
			or "",
		}
		for member, enrollment in students.items()
	]
	setup["can_edit"] = setup["is_instructor"] = can_instruct_batch(batch)
	if setup["is_instructor"]:  # the grade-scale panel's first read, in this same call
		setup["grading"] = _grading_dict(batch, _grading(batch))
	return setup


@frappe.whitelist(methods=["POST"])
def get_assessment_marks(batch: str, row: str) -> list:
	_check_instructor(batch)
	row = _assessment_row(batch, row)
	students = _students(batch)
	marks = assessment_marks(row.assessment_type, row.assessment_name, list(students), batch)
	return [{"student": students[member], **entry} for member, entry in marks.items()]


@frappe.whitelist(methods=["POST"])
def get_my_marks(batch: str) -> dict:
	member = frappe.session.user
	if not isinstance(batch, str) or not frappe.db.exists(
		"LMS Batch Enrollment", {"batch": batch, "member": member}
	):
		frappe.throw(_("You are not enrolled in this batch."), frappe.PermissionError)
	from lms.lms.frozen_view import hides

	if hides(batch):  # the batch is over (frozen_view.py)
		frappe.throw(_("This batch has closed."), frappe.PermissionError)
	from lms.lms.result_release import held_in_batch

	setup = _setup(batch)
	members = list(_students(batch))
	marks = {}
	for assessment in setup["assessments"]:
		every = assessment_marks(assessment["type"], assessment["name"], members, batch)
		# Whether the class has reached an item depends on others; only the yes / no leaves.
		assessment["in_play"] = in_play(batch, assessment["type"], assessment["name"], every)
		# Marks wait until the batch's submissions are all graded (result_release.py).
		assessment["held"] = assessment["type"] in SUBMISSIONS and held_in_batch(
			assessment["type"], assessment["name"], batch
		)
		marks[assessment["row"]] = every[member] | (
			{"obtained": None, "passed": None} if assessment["held"] else {}
		)
	setup["marks"] = marks
	return setup


# --- Groups and weights --------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def save_grade_groups(batch: str, groups: list | str, mapping: dict | str) -> dict:
	"""`groups`: [{name, weight, best_of}]; `mapping`: assessment row -> group name (or empty)."""
	_check_instructor(batch)
	groups = json.loads(groups) if isinstance(groups, str) else groups
	mapping = json.loads(mapping) if isinstance(mapping, str) else mapping
	if not isinstance(groups, list) or not isinstance(mapping, dict):
		frappe.throw(_("Invalid groups."))
	grading = _grading(batch, create=True)
	_check_not_frozen(grading)
	grading.set(
		"groups",
		[
			{"group_name": g.get("name"), "weight": flt(g.get("weight")), "best_of": cint(g.get("best_of"))}
			for g in groups
		],
	)
	rows = {row.name: row for row in _assessments(batch)}
	grading.set(
		"group_items",
		[
			{
				"assessment_type": rows[row].assessment_type,
				"assessment_name": rows[row].assessment_name,
				"grade_group": group,
			}
			for row, group in mapping.items()
			if group and row in rows
		],
	)
	_save(grading)
	return _setup(batch)


# --- External (offline) assessments -----------------------------------------


def _external_dict(doc) -> dict:
	return {"name": doc.name, "title": doc.title, "max_marks": flt(doc.max_marks)}


@frappe.whitelist(methods=["POST"])
def get_external_assessments(batch: str) -> list:
	_check_instructor(batch)
	return [
		_external_dict(frappe.get_doc(EXTERNAL, name))
		for name in frappe.get_all(EXTERNAL, {"batch": batch}, pluck="name", order_by="creation")
	]


@frappe.whitelist(methods=["POST"])
def save_external_assessments(batch: str, components: list | str) -> list:
	"""`components`: [{name (absent for a new one), title, max_marks}]. Any of the batch's
	components not listed is deleted, with its marks."""
	_check_instructor(batch)
	_check_not_frozen(_grading(batch))
	components = json.loads(components) if isinstance(components, str) else components
	if not isinstance(components, list):
		frappe.throw(_("Invalid external assessments."))
	existing = set(frappe.get_all(EXTERNAL, {"batch": batch}, pluck="name"))
	kept = set()
	for c in components:
		name = c.get("name")
		if name and name not in existing:
			frappe.throw(_("That external assessment is not part of this batch."))
		doc = frappe.get_doc(EXTERNAL, name) if name else frappe.new_doc(EXTERNAL)
		doc.update({"batch": batch, "title": c.get("title"), "max_marks": c.get("max_marks")})
		# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; the batch's instructor was checked above
		doc.save(ignore_permissions=True)
		kept.add(doc.name)
	for name in existing - kept:
		# nosemgrep: lms-unjustified-ignore-permissions - as above; its marks go with it
		frappe.delete_doc(EXTERNAL, name, ignore_permissions=True)
	return get_external_assessments(batch)


@frappe.whitelist(methods=["POST"])
def upload_external_marks(batch: str, component: str, marks: dict | str) -> dict:
	"""`marks` maps a learner's enrollment to a mark, or "" to clear it. Everything is
	checked before anything is saved; one bad row refuses the whole upload."""
	_check_instructor(batch)
	_check_not_frozen(_grading(batch))
	if frappe.db.get_value(EXTERNAL, component, "batch") != batch:
		frappe.throw(_("That external assessment is not part of this batch."))
	marks = json.loads(marks) if isinstance(marks, str) else marks
	if not isinstance(marks, dict):
		frappe.throw(_("Invalid marks."))
	doc = frappe.get_doc(EXTERNAL, component)
	member_of = {enrollment: member for member, enrollment in _students(batch).items()}
	# Errors name learners, never their login email.
	names = dict(
		frappe.get_all(
			"User", {"name": ["in", list(member_of.values()) or [""]]}, ["name", "full_name"], as_list=True
		)
	)
	errors, values = [], {}
	for enrollment, value in marks.items():
		member = member_of.get(enrollment)
		if not member:
			errors.append(_("{0} is not a learner of this batch.").format(enrollment))
			continue
		if value in ("", None):
			values[member] = None
			continue
		try:
			mark = flt(float(value), 2)
		except (TypeError, ValueError):
			errors.append(_("{0}: {1} is not a number.").format(names.get(member), value))
			continue
		if not 0 <= mark <= flt(doc.max_marks):
			errors.append(
				_("{0}: {1} is not between 0 and {2}.").format(names.get(member), value, flt(doc.max_marks))
			)
			continue
		values[member] = mark
	if errors:
		frappe.throw("<br>".join(errors), title=_("Nothing was saved"))
	stored = {row.member: row.marks for row in doc.marks}
	stored.update(values)
	doc.set("marks", [{"member": m, "marks": v} for m, v in stored.items() if v is not None])
	# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; the batch's instructor was checked above
	doc.save(ignore_permissions=True)
	return {
		"saved": sum(v is not None for v in values.values()),
		"cleared": sum(v is None for v in values.values()),
	}


# --- Grades and scale (instructors only) -------------------------------------


def _grading_dict(batch: str, grading) -> dict:
	grades = (
		[
			{
				"grade": g.grade,
				"grade_point": flt(g.grade_point),
				"is_fail": bool(g.is_fail),
				"min_marks": flt(g.min_marks),
			}
			for g in grading.grades
		]
		if grading and grading.grades
		else [
			{"grade": g, "grade_point": p, "is_fail": bool(f), "min_marks": 0} for g, p, f in DEFAULT_GRADES
		]
	)
	fields = (
		"scale_method",
		"scale_inputs",
		"finalized",
		"finalized_by",
		"finalized_on",
		"frozen",
		"frozen_by",
		"frozen_on",
		"archive_status",
		"archive_error",
		"archive_expires_on",
	)
	out = {field: (grading.get(field) if grading else None) for field in fields}
	out.update(
		{
			"batch": batch,
			"grades": grades,
			"saved": bool(grading and grading.grades),
			"finalized": bool(out["finalized"]),
			"frozen": bool(out["frozen"]),
		}
	)
	return out


@frappe.whitelist(methods=["POST"])
def get_grading(batch: str, external: int = 0) -> dict:
	"""The batch's grade list and scale; with `external`, its external assessments too
	(the batch form's Grades section shows both: one call)."""
	_check_instructor(batch)
	grading = _grading_dict(batch, _grading(batch))
	if cint(external):
		grading["external"] = get_external_assessments(batch)
	return grading


@frappe.whitelist(methods=["POST"])
def save_grading(
	batch: str,
	grades: list | str,
	scale_method: str | None = None,
	scale_inputs: str | None = None,
	finalize: bool | int | str = False,
) -> dict:
	"""Save the grade list and, when `scale_method` is set, its cutoffs. `finalize` finalizes or reopens."""
	_check_instructor(batch)
	grades = json.loads(grades) if isinstance(grades, str) else grades
	if not isinstance(grades, list):
		frappe.throw(_("Invalid grades."))
	grading = _grading(batch, create=True)
	_check_not_frozen(grading)
	grading.set(
		"grades",
		[
			{
				"grade": (g.get("grade") or "").strip(),
				"grade_point": flt(g.get("grade_point")),
				"is_fail": cint(g.get("is_fail")),
				"min_marks": flt(g.get("min_marks")),
			}
			for g in grades
		],
	)
	grading.scale_method = scale_method or None
	grading.scale_inputs = scale_inputs or None
	finalize = cint(finalize) if not isinstance(finalize, str) else finalize.lower() in ("1", "true")
	grading.finalized = 1 if finalize else 0
	grading.finalized_by = frappe.session.user if finalize else None
	grading.finalized_on = now_datetime() if finalize else None
	_save(grading)
	return _grading_dict(batch, grading)


# --- Freeze ------------------------------------------------------------------


def ensure_not_frozen(
	assessment_type: str, assessment_name: str, member: str, batch: str | None = None
) -> None:
	"""Refuse a submission or a grading change to work made in a frozen batch. The work's
	own batch decides (lms/lms/submission_batch.py): a repeater's new batch is open even
	though their earlier one is frozen."""
	from lms.lms.submission_batch import is_frozen

	if is_frozen(batch):
		frappe.throw(_("This batch is frozen: its submissions and marks can't change."))


def window_closed(batch: str, assessment_type: str, assessment_name: str) -> bool:
	"""Whether the assessment's submission window in `batch` has closed, so work not in by
	now is missed. External marks have no window."""
	if assessment_type not in SUBMISSIONS:
		return False
	from lms.lms.batch_assessment import ROW, _closed, batch_window, own_window

	rows = frappe.get_all(
		ROW,
		{"batch": batch, "assessment_type": assessment_type, "assessment_name": assessment_name},
		["schedule_start", "schedule_end"],
		order_by="creation",
		limit=1,
	)
	return _closed(batch_window(rows[0] if rows else None, own_window(assessment_type, assessment_name)))


def in_play(batch: str, assessment_type: str, assessment_name: str, marks: dict) -> bool:
	"""The class has reached an item once anyone is graded on it or its window has closed;
	from then on work not submitted counts 0%."""
	return any(entry["state"] == "graded" for entry in marks.values()) or window_closed(
		batch, assessment_type, assessment_name
	)


def incomplete_students(batch: str) -> int:
	"""How many students still have a grouped item that is NG (submitted, not graded) or that
	the class hasn't reached. Work not submitted is missed, not waiting."""
	grading = _grading(batch)
	members = list(_students(batch))
	waiting = set()
	for item in grading.group_items if grading else []:
		marks = assessment_marks(item.assessment_type, item.assessment_name, members, batch)
		if not in_play(batch, item.assessment_type, item.assessment_name, marks):
			return len(members)
		waiting |= {m for m, entry in marks.items() if entry["state"] == "not_graded"}
	return len(waiting)


@frappe.whitelist(methods=["POST"])
def freeze_batch(batch: str, fmt: str = "zip", workbook: str | None = None) -> dict:
	"""Lock the batch for good and queue its archive. `workbook` is the batch's Excel workbook, base64,
	built in the browser: the finalized gradebook and the batch's record (batch_record.py). A frozen
	batch never unfreezes; this only rebuilds an archive that failed or was deleted."""
	_check_instructor(batch)
	if fmt not in ("zip", "zst"):
		frappe.throw(_("Choose zip or zst."))
	grading = _grading(batch)
	if not grading or not grading.finalized:
		frappe.throw(_("Finalize a grade scale before freezing the batch."))
	if grading.frozen and grading.archive_status in ("Queued", "Building", "Ready"):
		frappe.throw(_("This batch is already frozen."))
	if not grading.frozen and incomplete_students(batch):
		frappe.throw(_("Every student's work must be graded before the batch is frozen."))
	spreadsheet = base64.b64decode(workbook or "", validate=True) if workbook else b""
	if not spreadsheet:
		frappe.throw(_("The batch's workbook is missing."))

	grading.frozen = 1
	if not grading.frozen_on:
		grading.frozen_by, grading.frozen_on = frappe.session.user, now_datetime()
	grading.archive_status, grading.archive_error = "Queued", None
	_save(grading)
	frappe.enqueue(
		"lms.lms.batch_archive.build_batch_archive",
		queue="long",
		timeout=cint(frappe.conf.get("lms_batch_archive_timeout")) or 4 * 3600,
		batch=batch,
		fmt=fmt,
		workbook=base64.b64encode(spreadsheet).decode(),
		user=frappe.session.user,
		enqueue_after_commit=True,
	)
	return _grading_dict(batch, grading)


def archive_path(name: str) -> str:
	return frappe.get_site_path(*ARCHIVE_FOLDER, name)


@frappe.whitelist(methods=["GET", "POST"])  # GET: the link in the archive-ready email
def download_batch_archive(batch: str):
	"""Send the archive. Served by Frappe's private-file response, so nginx streams it in production."""
	from frappe.utils.response import send_private_file

	from lms.lms.permissions import _is_unrestricted

	# The batch's instructors, Moderators and admins: who may also delete the frozen batch.
	if not (_is_unrestricted(frappe.session.user) or isinstance(batch, str) and can_instruct_batch(batch)):
		frappe.throw(_("Only the batch's instructors can do this."), frappe.PermissionError)
	grading = _grading(batch)
	if not grading or grading.archive_status != "Ready" or not grading.archive:
		frappe.throw(_("The archive isn't ready."), frappe.DoesNotExistError)
	if grading.archive_expires_on and get_datetime(grading.archive_expires_on) <= now_datetime():
		frappe.throw(
			_("The archive was available for {0} hours and has expired. Build it again.").format(
				ARCHIVE_KEEP_HOURS
			),
			frappe.DoesNotExistError,
		)
	if not os.path.exists(archive_path(grading.archive)):
		frappe.throw(_("The archive file is missing. Freeze the batch again to rebuild it."))
	return send_private_file("/".join(ARCHIVE_FOLDER[1:] + (grading.archive,)))


def delete_expired_archives() -> None:
	"""Scheduled: an archive goes ARCHIVE_KEEP_HOURS after it was built (archive_expires_on).
	On Linux a download already streaming keeps the deleted file open, so it still completes."""
	for row in frappe.get_all(
		GRADING,
		{"archive_status": "Ready", "archive_expires_on": ["<=", now_datetime()]},
		["name", "archive"],
	):
		path = archive_path(row.archive or "")
		if row.archive and os.path.exists(path):
			os.remove(path)
		frappe.db.set_value(
			GRADING, row.name, {"archive_status": "Deleted", "archive": None, "archive_expires_on": None}
		)
