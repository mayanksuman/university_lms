"""Group work (spec-group-submissions.md): an assignment its learners hand in as groups.

A batch's instructors form the groups of each group-work assignment with a CSV
(roll_number, name, group, captain): every learner of the batch in one group, each
group with one captain. Only the captain submits. Every member keeps their own LMS
Assignment Submission, owned by them, for their own marks, so the gradebook, the
marks hold, at-risk signs and reminders read one submission per learner as before.

The group's work (answer, file or Assignment Kit archive, tests, PDF annotations) lives
on one of those submissions, the group's `submission`: the first submitter's. So the
archive review, the kit's tests, annotations and the grace period run once per group,
unchanged. The others read the work through `get_group_work`.

Marks: group marks, once per group (by a grader, a rubric, or the kit's tests), plus
individual marks per member. `apply_group_marks` makes each member's total and status.
Whoever submits declares each member's contribution: on the page, or in an Assignment
Kit's contribution.csv.
"""

import csv
import io

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from lms.lms.assessment_marks import CLEAR, GRADE, status_from_marks
from lms.lms.quiz_marks import format_marks, round_marks
from lms.lms.utils import PRIVILEGED_ROLES

ASSIGNMENT = "LMS Assignment"
SUBMISSION = "LMS Assignment Submission"
GROUP = "LMS Assignment Group"
MEMBER = "LMS Assignment Group Member"
MIXED = "Manual + Automatic"
CONTRIBUTION_FILE = "contribution.csv"
CONTRIBUTION_HEADER = ["roll_number", "name", "contribution"]
GROUPS_HEADER = ["roll_number", "name", "group", "captain"]
YES = {"yes", "y", "1", "true", "x"}


# --- The assignment's settings ------------------------------------------------------


def graded_max(doc) -> float:
	"""What a grader, a rubric or the tests grade out of: the group marks on group work."""
	return round_marks(doc.get("max_group_marks") if doc.get("group_work") else doc.get("max_marks"))


def validate_group_settings(doc) -> None:
	"""LMS Assignment validate: group marks above 0, individual marks 0 or more, max
	marks their sum; none of it changes once someone has submitted."""
	stored = None if doc.is_new() else doc.get_doc_before_save()
	fields = ("group_work", "max_group_marks", "max_individual_marks")
	if (
		stored
		and any(flt(stored.get(f)) != flt(doc.get(f)) for f in fields)
		and frappe.db.exists(SUBMISSION, {"assignment": doc.name})
	):
		frappe.throw(_("Group work and its marks can't change once someone has submitted."))
	if not doc.group_work:
		return
	if flt(doc.max_group_marks) <= 0:
		frappe.throw(_("Group work needs Max Group Marks above 0."))
	if flt(doc.max_individual_marks) < 0:
		frappe.throw(_("Max Individual Marks can't be negative."))
	doc.grade_assignment = 1
	doc.max_marks = round_marks(flt(doc.max_group_marks) + flt(doc.max_individual_marks))


def _assignment(name: str):
	return frappe.db.get_value(
		ASSIGNMENT,
		name,
		[
			"name",
			"title",
			"type",
			"group_work",
			"grading_method",
			"max_marks",
			"max_group_marks",
			"max_individual_marks",
			"test_marks",
			"passing_percentage",
		],
		as_dict=True,
	)


def is_group_work(assignment: str) -> bool:
	return bool(cint(frappe.db.get_value(ASSIGNMENT, assignment, "group_work")))


# --- Groups -------------------------------------------------------------------------


def group_of(assignment: str, user: str):
	"""The user's group for the assignment in their current batch, or None: a group from
	an earlier batch is never theirs again (lms/lms/submission_batch.py)."""
	from lms.lms.submission_batch import current_batch

	batch = current_batch(ASSIGNMENT, assignment, user)
	if not batch:
		return None
	names = frappe.get_all(
		GROUP,
		filters=[
			[GROUP, "assignment", "=", assignment],
			[GROUP, "batch", "=", batch],
			[MEMBER, "member", "=", user],
		],
		pluck="name",
	)
	return frappe.get_doc(GROUP, names[0]) if names else None


def _row(group, member: str):
	return next((row for row in group.members if row.member == member), None)


def _captain(group):
	return next((row for row in group.members if row.captain), None)


def _learners(batch: str) -> dict:
	"""member -> {full_name, roll_number} for the batch's learners, in roll-number order."""
	from lms.lms.result_release import _members

	members = _members(batch)
	rows = frappe.get_all(
		"User", {"name": ["in", members or [""]]}, ["name", "full_name", "roll_number"], order_by="name"
	)
	rows.sort(key=lambda r: ((r.roll_number or "").zfill(20), r.full_name or r.name))
	return {r.name: r for r in rows}


def _check_assignment_in_batch(batch: str, assignment: str) -> None:
	from lms.lms.batch_assessment import _batch_assessments, _check_instructor

	_check_instructor(batch)
	if not is_group_work(assignment):
		frappe.throw(_("That is not a group-work assignment."))
	if (ASSIGNMENT, assignment) not in _batch_assessments(batch):
		# Groups are uploaded from the assignment's settings, so it must be in the batch first.
		frappe.throw(
			_(
				"Add this assignment to the batch first, then upload its groups from the assignment's settings."
			)
		)


def _groups(batch: str, assignment: str) -> list:
	return [
		frappe.get_doc(GROUP, name)
		for name in frappe.get_all(GROUP, {"batch": batch, "assignment": assignment}, pluck="name")
	]


def ungrouped(batch: str, assignment: str) -> list[str]:
	"""The batch's learners without a group for the assignment, by name."""
	grouped = {row.member for group in _groups(batch, assignment) for row in group.members}
	return [r.full_name or r.name for m, r in _learners(batch).items() if m not in grouped]


def setting_summary(batch: str, doctype: str, name: str) -> dict:
	"""For the batch settings' Assessments list (batch_assessment.get_batch_assessment_settings)."""
	if doctype != ASSIGNMENT or not is_group_work(name):
		return {"group_work": False}
	return {"group_work": True, "ungrouped": ungrouped(batch, name)}


def check_everyone_grouped(batch: str, doctype: str, name: str) -> None:
	"""save_batch_assessment_setting: a group-work assignment is saved in a batch only
	once every learner has a group."""
	if doctype == ASSIGNMENT and is_group_work(name):
		missing = ungrouped(batch, name)
		if missing:
			frappe.throw(
				_("{0} learners have no group: {1}. Upload the groups CSV first.").format(
					len(missing), ", ".join(missing[:10]) + ("…" if len(missing) > 10 else "")
				)
			)


@frappe.whitelist(methods=["POST"])
def download_groups_csv(batch: str, assignment: str) -> dict:
	"""Every learner of the batch with their group and captain as last uploaded (empty
	the first time, and for anyone enrolled since)."""
	_check_assignment_in_batch(batch, assignment)
	return {"filename": f"{batch}-{assignment}-groups.csv", "content": groups_csv(batch, assignment)}


def groups_csv(batch: str, assignment: str) -> str:
	"""The groups CSV's text; the caller has checked who asks (also the frozen batch's archive)."""
	placed = {
		row.member: (group.group_name, row.captain)
		for group in _groups(batch, assignment)
		for row in group.members
	}
	out = io.StringIO()
	writer = csv.writer(out)
	writer.writerow(GROUPS_HEADER)
	for member, user in _learners(batch).items():
		group, captain = placed.get(member, ("", 0))
		writer.writerow([user.roll_number or "", user.full_name or member, group, "yes" if captain else ""])
	return out.getvalue()


def parse_groups_csv(content: str, learners: dict) -> dict:
	"""{group name: [(member, captain)]} from the groups CSV, or a throw listing every problem."""
	reader = csv.DictReader(io.StringIO((content or "").lstrip("﻿")))
	if not {"roll_number", "group", "captain"} <= set(reader.fieldnames or []):
		frappe.throw(_("The CSV needs the columns {0}.").format(", ".join(GROUPS_HEADER)))
	by_roll = {(u.roll_number or "").strip(): m for m, u in learners.items() if u.roll_number}
	errors, seen, groups, spelling = [], set(), {}, {}
	for line, row in enumerate(reader, start=2):
		roll = (row.get("roll_number") or "").strip()
		group = (row.get("group") or "").strip()
		member = by_roll.get(roll)
		if not member:
			errors.append(
				_("Row {0}: {1} is not a roll number of this batch's learners.").format(line, roll or "—")
			)
			continue
		if member in seen:
			errors.append(_("Row {0}: roll number {1} appears more than once.").format(line, roll))
			continue
		seen.add(member)
		if not group:
			errors.append(_("Row {0}: roll number {1} has no group.").format(line, roll))
			continue
		first = spelling.setdefault(group.lower(), group)
		if first != group:
			errors.append(
				_("Row {0}: groups {1} and {2} differ only in letter case.").format(line, first, group)
			)
			continue
		groups.setdefault(group, []).append((member, (row.get("captain") or "").strip().lower() in YES))
	missing = [learners[m].roll_number or learners[m].full_name or m for m in learners if m not in seen]
	if missing:
		errors.append(_("Learners missing from the CSV: {0}.").format(", ".join(missing)))
	for group, rows in groups.items():
		captains = sum(captain for _m, captain in rows)
		if captains != 1:
			errors.append(_("Group {0} needs exactly one captain; it has {1}.").format(group, captains))
	if errors:
		frappe.throw("\n".join(errors), title=_("The groups CSV wasn't uploaded"))
	return groups


@frappe.whitelist(methods=["POST"])
def upload_groups_csv(batch: str, assignment: str, content: str) -> dict:
	"""Replace the assignment's groups in the batch with the CSV's, in one go. A member
	added to a group that has submitted gets their submission; a member who leaves keeps
	theirs and its marks, but no longer sees the group's work."""
	_check_assignment_in_batch(batch, assignment)
	groups = parse_groups_csv(content, _learners(batch))
	existing = {g.group_name: g for g in _groups(batch, assignment)}
	new_home = {m: name for name, rows in groups.items() for m, _c in rows}
	for group in existing.values():
		holder = group.submission and frappe.db.get_value(SUBMISSION, group.submission, "member")
		# shortcut: the work's holder stays in their group; moving the work to another member's submission is not built
		if holder and new_home.get(holder) != group.group_name:
			frappe.throw(
				_("{0}'s submission holds group {1}'s work, so they must stay in {1}.").format(
					frappe.db.get_value("User", holder, "full_name") or holder, group.group_name
				)
			)
	for name, rows in groups.items():
		group = existing.pop(name, None) or frappe.new_doc(GROUP).update(
			{"batch": batch, "assignment": assignment, "group_name": name}
		)
		kept = {row.member: row for row in group.members}
		group.set("members", [])
		for member, captain in rows:
			old = kept.get(member)
			group.append(
				"members",
				{
					"member": member,
					"captain": captain,
					"contribution": old.contribution if old else None,
					"individual_marks": old.individual_marks if old else 0,
					"individual_graded": old.individual_graded if old else 0,
				},
			)
		# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; the batch's instructor was checked above
		group.save(ignore_permissions=True)
		if group.submission:
			_ensure_member_submissions(group)
	for group in existing.values():  # no one left in it
		if group.submission:
			group.set("members", [])
			group.save(ignore_permissions=True)
		else:
			frappe.delete_doc(GROUP, group.name, ignore_permissions=True)
	return {"groups": len(groups)}


def _ensure_member_submissions(group) -> None:
	"""Every member of a group that has submitted has a submission in it, owned by them."""
	for row in group.members:
		name = frappe.db.get_value(
			SUBMISSION, {"assignment": group.assignment, "member": row.member, "batch": group.batch}
		)
		if name:
			if frappe.db.get_value(SUBMISSION, name, "assignment_group") != group.name:
				frappe.db.set_value(SUBMISSION, name, "assignment_group", group.name)
			continue
		doc = frappe.new_doc(SUBMISSION)
		# The work is on the group's submission; "" keeps upstream's answer parsing happy.
		doc.update(
			{
				"assignment": group.assignment,
				"member": row.member,
				"batch": group.batch,
				"assignment_group": group.name,
				"answer": "",
			}
		)
		doc.flags.group_save = True
		# nosemgrep: lms-unjustified-ignore-permissions - a group member's own submission, made when their group submits
		doc.insert(ignore_permissions=True)
		frappe.db.set_value(SUBMISSION, doc.name, "owner", row.member, update_modified=False)


# --- Submitting ---------------------------------------------------------------------


def _rolls(group) -> dict:
	"""member -> roll number, or the member's ID when they have none."""
	rolls = dict(
		frappe.get_all(
			"User", {"name": ["in", [r.member for r in group.members]]}, ["name", "roll_number"], as_list=True
		)
	)
	return {r.member: rolls.get(r.member) or r.member for r in group.members}


def _who(group, members) -> str:
	""" "Name (roll), ..." for these members of the group."""
	rolls, names = _rolls(group), {r.member: r.member_name or r.member for r in group.members}
	return ", ".join(f"{names[m]} ({rolls[m]})" for m in members)


def _check_contributions(group, contributions: dict, where: str | None = None) -> None:
	empty = [r.member for r in group.members if not (contributions.get(r.member) or "").strip()]
	if not empty:
		return
	if where:
		frappe.throw(
			_("Fill in {0}: no contribution yet for {1}. Then run submit.py again.").format(
				where, _who(group, empty)
			)
		)
	frappe.throw(_("Write what each member did. No contribution yet for: {0}.").format(_who(group, empty)))


def _captain_group(assignment: str):
	from lms.lms.submission_batch import told_batch

	user = frappe.session.user
	told_batch(ASSIGNMENT, assignment, user)
	group = group_of(assignment, user)
	if not group:
		frappe.throw(_("You haven't been put in a group yet. Ask your instructor."), frappe.PermissionError)
	captain = _captain(group)
	if not captain or captain.member != user:
		frappe.throw(
			_("Only your group's captain, {0}, can submit its work.").format(
				captain.member_name or captain.member if captain else _("not chosen yet")
			),
			frappe.PermissionError,
		)
	return group


def _hand_in(group, contributions: dict, content: dict, flags: dict | None = None) -> str:
	"""Save the work on the group's submission (the first submitter's), the contributions,
	and every member's submission. Returns the group's submission."""
	from lms.lms.batch_assessment import check_batch_window

	_check_contributions(group, contributions)
	user = frappe.session.user
	# Once, here: saving the captain's submission ends their deadline exemption, and
	# the saves below skip the window (validate_batch_window), judged by the captain's.
	check_batch_window(ASSIGNMENT, group.assignment, user, group.batch)
	doc = (
		frappe.get_doc(SUBMISSION, group.submission)
		if group.submission
		else frappe.new_doc(SUBMISSION).update(
			{
				"assignment": group.assignment,
				"member": user,
				"batch": group.batch,
				"assignment_group": group.name,
			}
		)
	)
	doc.update(content)
	doc.flags.group_save = True
	doc.flags.update(flags or {})
	# nosemgrep: lms-unjustified-ignore-permissions - the captain changes the group's work, which may sit on a group-mate's submission; _captain_group checked them
	doc.save(ignore_permissions=True)
	for row in group.members:
		row.contribution = contributions[row.member].strip()
	group.update({"submission": doc.name, "submitted_by": user, "submitted_on": now_datetime()})
	# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype, written for the captain
	group.save(ignore_permissions=True)
	_ensure_member_submissions(group)
	return doc.name


@frappe.whitelist(methods=["POST"])
def submit_group_work(
	assignment: str, contributions: dict | str, answer: str | None = None, attachment: str | None = None
) -> str:
	"""The captain hands in (or changes) the group's work, with every member's contribution."""
	group = _captain_group(assignment)
	if frappe.db.get_value(ASSIGNMENT, assignment, "type") == "Assignment Kit":
		frappe.throw(_("Submit an Assignment Kit by running submit.py inside the kit folder."))
	if isinstance(contributions, str):
		contributions = frappe.parse_json(contributions) or {}
	if not isinstance(contributions, dict):
		frappe.throw(_("Invalid contributions."))
	if not (answer or attachment):
		frappe.throw(_("Please provide an answer or upload a file before submitting."))
	return _hand_in(group, contributions, {"answer": answer, "assignment_attachment": attachment})


@frappe.whitelist(methods=["POST"])
def get_group_work(assignment: str) -> dict:
	"""A member's view of their group: members and contributions, the work, and once
	their marks are released, the group's marks and feedback and their own."""
	from lms.lms.result_release import is_held

	user = frappe.session.user
	group = group_of(assignment, user)
	if not group:
		return {"group": None}
	a = _assignment(assignment)
	work = (
		frappe.db.get_value(
			SUBMISSION,
			group.submission,
			["answer", "assignment_attachment", "evaluator_annotations"],
			as_dict=True,
		)
		if group.submission
		else None
	) or frappe._dict()
	own = frappe.db.get_value(
		SUBMISSION,
		{"assignment": assignment, "member": user, "batch": group.batch},
		["name", "status", "obtained_marks", "max_marks", "comments"],
		as_dict=True,
	)
	released = bool(
		own and own.status in ("Pass", "Fail") and not is_held(ASSIGNMENT, assignment, user, group.batch)
	)
	row = _row(group, user)
	rolls = dict(
		frappe.get_all(
			"User", {"name": ["in", [r.member for r in group.members]]}, ["name", "roll_number"], as_list=True
		)
	)
	captain = _captain(group)
	return {
		"group": group.group_name,
		"is_captain": bool(captain and captain.member == user),
		"captain_name": captain.member_name if captain else None,
		"members": [
			{
				"member": r.member,
				"member_name": r.member_name or r.member,
				"roll_number": rolls.get(r.member) or "",
				"captain": bool(r.captain),
				"contribution": r.contribution or "",
			}
			for r in group.members
		],
		"submitted_by": frappe.db.get_value("User", group.submitted_by, "full_name")
		if group.submitted_by
		else None,
		"submitted_on": group.submitted_on,
		"answer": work.get("answer"),
		"attachment": work.get("assignment_attachment"),
		"evaluator_annotations": work.get("evaluator_annotations") if released else None,
		"submission": own.name if own else None,
		"work_submission": group.submission,  # holds the work; a kit's archive review opens it
		"graded": bool(own and own.status in ("Pass", "Fail")),
		"max_group_marks": a.max_group_marks,
		"max_individual_marks": a.max_individual_marks,
		"result": {
			"group_marks": group_marks(group, a),
			"individual_marks": row.individual_marks if row and row.individual_graded else None,
			"group_comments": group.group_comments,
			"comments": own.comments,
			"status": own.status,
			"obtained_marks": own.obtained_marks,
			"max_marks": own.max_marks,
		}
		if released
		else None,
	}


# --- Marks --------------------------------------------------------------------------


def group_marks(group, a, work=None) -> float | None:
	"""The group's marks, or None while they wait for a grader or the tests. `work`: the
	group's submission when it is being saved, else read."""
	if work is None and group.submission:
		work = frappe.db.get_value(SUBMISSION, group.submission, ["auto_status", "auto_score"], as_dict=True)
	method = a.grading_method if a.type == "Assignment Kit" else "Manual"
	tests = flt(work.auto_score) if work and work.auto_status == "Done" else None
	manual = flt(group.group_marks) if group.group_graded else None
	if method == "Automatic":
		return manual if manual is not None else tests  # a grader's mark stands over the tests'
	if method == MIXED:
		return None if manual is None or tests is None else round_marks(manual + tests)
	return manual


def apply_group_marks(doc) -> None:
	"""assessment_marks.apply_assignment_marks for a group member's submission: the
	total is group marks plus individual marks, graded once both are in. Only a grading
	action recomputes it; any other save keeps it."""
	previous = None if doc.is_new() else doc.get_doc_before_save()
	if not doc.flags.grading_action:
		doc.status = previous.status if previous else "Not Graded"
		doc.obtained_marks = previous.obtained_marks if previous else 0
		return
	group = frappe.get_doc(GROUP, doc.assignment_group)
	a = _assignment(doc.assignment)
	row = _row(group, doc.member)
	if not row:  # left the group: keeps the marks they had
		doc.status = previous.status if previous else "Not Graded"
		doc.obtained_marks = previous.obtained_marks if previous else 0
		return
	marks = group_marks(group, a, doc if doc.name == group.submission else None)
	individual = flt(row.individual_marks) if row.individual_graded else None
	done = marks is not None and (individual is not None or flt(a.max_individual_marks) <= 0)
	doc.obtained_marks = round_marks(flt(marks) + flt(individual))
	doc.status = (
		status_from_marks(a.max_marks, doc.obtained_marks, a.passing_percentage) if done else "Not Graded"
	)
	doc.rubric_scores = group.group_rubric_scores if group.group_graded else None


def _regrade(group, action=GRADE, skip: str | None = None, comments: dict | None = None, **flags) -> None:
	"""Recompute every member's submission from the group's marks."""
	for name, member in frappe.get_all(
		SUBMISSION, {"assignment_group": group.name}, ["name", "member"], as_list=True
	):
		if name == skip or not _row(group, member):
			continue
		doc = frappe.get_doc(SUBMISSION, name)
		if comments and member in comments:
			doc.comments = comments[member]
		doc.flags.grading_action = action
		doc.flags.update(flags)
		# nosemgrep: lms-unjustified-ignore-permissions - a grader (checked by the caller) or the tests' finish grades the whole group
		doc.save(ignore_permissions=True)


def tests_finished(doc) -> dict:
	"""assignment_kit.grading.apply_result, on a group's submission: the flags its save
	and the group-mates' take (always a grading; automatic when no grader marked it)."""
	group = frappe.get_doc(GROUP, doc.assignment_group)
	flags = {"tests_part": True} if _assignment(doc.assignment).grading_method == MIXED else {}
	if not flags and not group.group_graded:
		flags = {"automatic_grade": True}
	doc.flags.grading_action = GRADE
	doc.flags.update(flags)
	return flags


def after_tests(doc, flags: dict) -> None:
	_regrade(frappe.get_doc(GROUP, doc.assignment_group), skip=doc.name, **flags)


def _group_for_grading(submission: str):
	if not PRIVILEGED_ROLES & set(frappe.get_roles()):
		frappe.throw(_("Only evaluators and instructors can grade submissions."), frappe.PermissionError)
	doc = frappe.get_doc(SUBMISSION, submission)
	doc.check_permission("write")
	if not doc.assignment_group:
		frappe.throw(_("This submission isn't group work."))
	return frappe.get_doc(GROUP, doc.assignment_group)


@frappe.whitelist(methods=["POST"])
def get_group_grading(submission: str) -> dict:
	"""For the grading panel: the group, its work's submission, its marks and its members'."""
	group = _group_for_grading(submission)
	a = _assignment(group.assignment)
	statuses = dict(
		frappe.get_all(SUBMISSION, {"assignment_group": group.name}, ["member", "status"], as_list=True)
	)
	comments = dict(
		frappe.get_all(SUBMISSION, {"assignment_group": group.name}, ["member", "comments"], as_list=True)
	)
	manual_max = graded_max(a) - (
		flt(a.test_marks) if a.type == "Assignment Kit" and a.grading_method == MIXED else 0
	)
	return {
		"name": group.name,
		"group_name": group.group_name,
		"submission": group.submission,
		"group_marks": group.group_marks if group.group_graded else None,
		"group_total": group_marks(group, a),
		"group_rubric_scores": group.group_rubric_scores,
		"group_comments": group.group_comments,
		"max_group_marks": a.max_group_marks,
		"manual_max": round_marks(manual_max),
		"max_individual_marks": a.max_individual_marks,
		"members": [
			{
				"member": r.member,
				"member_name": r.member_name or r.member,
				"captain": bool(r.captain),
				"contribution": r.contribution or "",
				"individual_marks": r.individual_marks if r.individual_graded else None,
				"comments": comments.get(r.member) or "",
				"status": statuses.get(r.member) or "Not Graded",
			}
			for r in group.members
		],
	}


@frappe.whitelist(methods=["POST"])
def grade_group(
	submission: str,
	group_marks: float | None = None,
	rubric_scores: list | str | None = None,
	group_comments: str | None = None,
	members: list | str | None = None,
) -> dict:
	"""Grade a group: its marks (from the rubric when the assignment has one), feedback to
	the group, and per member individual marks and a comment. A member without
	individual marks stays Not Graded while the assignment has them."""
	from lms.lms.rubric import active_rubric, score_rubric

	group = _group_for_grading(submission)
	a = _assignment(group.assignment)
	rubric = active_rubric(group.assignment)
	ceiling = get_group_grading(submission)["manual_max"]
	if rubric and rubric_scores:
		rows = score_rubric(rubric, rubric_scores)
		group.group_rubric_scores = frappe.as_json(rows)
		group.group_marks, group.group_graded = round_marks(sum(r["marks"] for r in rows)), 1
	elif group_marks is not None and str(group_marks) != "":
		if not 0 <= flt(group_marks) <= ceiling:
			frappe.throw(_("Group marks must be between 0 and {0}.").format(format_marks(ceiling)))
		group.group_marks, group.group_graded, group.group_rubric_scores = round_marks(group_marks), 1, None
	if group_comments is not None:
		group.group_comments = group_comments
	if isinstance(members, str):
		members = frappe.parse_json(members)
	comments = {}
	for given in members or []:
		row = _row(group, given.get("member"))
		if not row:
			frappe.throw(_("{0} is not in this group.").format(given.get("member")))
		value = given.get("individual_marks")
		if value is None or str(value) == "":
			row.individual_marks, row.individual_graded = 0, 0
		elif not 0 <= flt(value) <= flt(a.max_individual_marks):
			frappe.throw(
				_("Individual marks must be between 0 and {0}.").format(format_marks(a.max_individual_marks))
			)
		else:
			row.individual_marks, row.individual_graded = round_marks(value), 1
		if "comments" in given:
			comments[row.member] = given.get("comments")
	# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; the grader was checked above
	group.save(ignore_permissions=True)
	_regrade(group, comments=comments)
	return get_group_grading(submission)


@frappe.whitelist(methods=["POST"])
def clear_group_grading(submission: str) -> dict:
	"""Withdraw the group's grade: no group marks, no individual marks, all Not Graded."""
	group = _group_for_grading(submission)
	group.update({"group_marks": 0, "group_graded": 0, "group_rubric_scores": None})
	for row in group.members:
		row.individual_marks, row.individual_graded = 0, 0
	group.save(ignore_permissions=True)
	_regrade(group, action=CLEAR)
	return get_group_grading(submission)


# --- Files --------------------------------------------------------------------------


def is_group_mate(doc, user: str) -> bool:
	"""Whether the user is in the group whose work this submission holds."""
	if not doc.get("assignment_group") or not doc.get("name"):
		return False
	group = frappe.db.get_value(GROUP, {"submission": doc.name}, "name")
	return bool(group) and bool(
		frappe.db.exists(MEMBER, {"parent": group, "parenttype": GROUP, "member": user})
	)


def can_read_group_file(file, user: str) -> bool:
	"""submission_access.SubmissionFile: a group member reads the files of the group's
	work while their files are open."""
	from lms.lms.submission_access import learner_files_open

	if file.attached_to_doctype != SUBMISSION or not file.attached_to_name:
		return False
	group = frappe.db.get_value(GROUP, {"submission": file.attached_to_name}, "name")
	if not group or not frappe.db.exists(MEMBER, {"parent": group, "parenttype": GROUP, "member": user}):
		return False
	own = frappe.db.get_value(
		SUBMISSION, {"assignment_group": group, "member": user}, ["assignment", "member"], as_dict=True
	)
	return bool(own) and learner_files_open(own)


# --- Assignment Kits: contribution.csv ------------------------------------------------


def contribution_csv(group) -> str:
	"""The group's contribution.csv: its members, with the declared text if any."""
	rolls = _rolls(group)
	out = io.StringIO()
	writer = csv.writer(out, lineterminator="\n")
	writer.writerow(CONTRIBUTION_HEADER)
	for row in group.members:
		writer.writerow([rolls[row.member], row.member_name or row.member, row.contribution or ""])
	return out.getvalue()


def _captain_only(group) -> None:
	captain = _captain(group)
	if not captain or captain.member != frappe.session.user:
		frappe.throw(
			_("Only your group's captain, {0}, can download the kit and submit it.").format(
				(captain.member_name or captain.member) if captain else _("not chosen yet")
			),
			frappe.PermissionError,
		)


def with_contribution(content: bytes, assignment: str) -> bytes:
	"""kit.download_kit: a group kit for its captain, with the group's contribution.csv
	(also a submission file) and, in .assets/config.json, its digest as downloaded and
	the members' roll numbers. Staff get an empty one. Anyone else is refused."""
	import hashlib
	import json
	import zipfile

	from lms.lms.assignment_kit.kit import CONFIG, CONFIG_SUM

	if not is_group_work(assignment):
		return content
	group = group_of(assignment, frappe.session.user)
	if group:
		_captain_only(group)
	elif not PRIVILEGED_ROLES & set(frappe.get_roles()):
		frappe.throw(_("You haven't been put in a group yet. Ask your instructor."), frappe.PermissionError)
	text = contribution_csv(group) if group else ",".join(CONTRIBUTION_HEADER) + "\n"
	source, out = zipfile.ZipFile(io.BytesIO(content)), io.BytesIO()
	with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
		for item in source.infolist():
			data = source.read(item)
			if item.filename == f"{assignment}/{CONFIG}":
				config = json.loads(data)
				config["submission_files"].append(CONTRIBUTION_FILE)
				config["contribution_file"] = CONTRIBUTION_FILE
				config["contribution_digest"] = hashlib.sha256(text.encode()).hexdigest()
				members = list(csv.reader(io.StringIO(text)))[1:]
				config["group_members"] = [row[0] for row in members]
				config["group_member_names"] = {row[0]: row[1] for row in members}
				data = json.dumps(config, indent=2).encode()
				zf.writestr(f"{assignment}/{CONFIG_SUM}", hashlib.sha256(data).hexdigest() + "\n")
			elif item.filename == f"{assignment}/{CONFIG_SUM}":
				continue  # written with the config above
			zf.writestr(item, data)
		zf.writestr(f"{assignment}/{CONTRIBUTION_FILE}", text)
	return out.getvalue()


@frappe.whitelist(methods=["POST"])
def get_kit_access(assignment: str) -> dict:
	"""For the kit panel: whether the learner may download a group kit, and if not, who may."""
	group_work = is_group_work(assignment)
	group = group_of(assignment, frappe.session.user) if group_work else None
	captain = _captain(group) if group else None
	staff = bool(PRIVILEGED_ROLES & set(frappe.get_roles()))
	return {
		"group_work": group_work,
		"group": group.group_name if group else None,
		"can_download": not group_work or staff or bool(captain and captain.member == frappe.session.user),
		"captain_name": (captain.member_name or captain.member) if captain else None,
	}


@frappe.whitelist(methods=["POST"])
def get_contribution_state(assignment: str) -> dict:
	"""For submit.py, before it packs anything: the learner's group, whether they are its
	captain (else refused), and the contribution.csv rows the group last handed in."""
	group = _captain_group(assignment)
	return {
		"group": group.group_name,
		"members": [row.member_name or row.member for row in group.members],
		"rows": list(csv.reader(io.StringIO(contribution_csv(group))))[1:] if group.submission else None,
		"submitted_by": frappe.db.get_value("User", group.submitted_by, "full_name")
		if group.submitted_by
		else None,
		"submitted_on": str(group.submitted_on) if group.submitted_on else None,
	}


def read_contributions(group, file_url: str) -> dict:
	"""member -> contribution from an archive's contribution.csv, checked: present, the
	group's members exactly, every contribution written."""
	from lms.lms.assignment_kit.kit import read_archive

	files = dict(read_archive(file_url))
	data = files.get(CONTRIBUTION_FILE)
	if data is None:
		frappe.throw(_("The archive has no {0}: download the kit again.").format(CONTRIBUTION_FILE))
	rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))))
	if not rows or [c.strip() for c in rows[0]] != CONTRIBUTION_HEADER:
		frappe.throw(_("{0} is damaged: download the kit again.").format(CONTRIBUTION_FILE))
	members = {roll: member for member, roll in _rolls(group).items()}
	given = {members.get(row[0].strip()): (row[2] if len(row) > 2 else "") for row in rows[1:] if row}
	if None in given:
		frappe.throw(_("Your group's members have changed since you downloaded the kit: download it again."))
	missing = [r.member for r in group.members if r.member not in given]
	if missing:
		frappe.throw(
			_(
				"{0} has no line for: {1}. If you removed it, put it back saying what they did and run "
				"submit.py again; if your group changed, download the kit again."
			).format(CONTRIBUTION_FILE, _who(group, missing))
		)
	_check_contributions(group, given, CONTRIBUTION_FILE)
	return given


def attach_group_archive(assignment: str, file_url: str, ticket_at) -> str | None:
	"""submission_grace.attach_archive, for a group kit: the captain's archive becomes the
	group's work, and its contribution.csv the group's contributions. None for other kits."""
	from lms.lms.submission_grace import judged_at

	if not is_group_work(assignment):
		return None
	group = _captain_group(assignment)
	contributions = read_contributions(group, file_url)
	with judged_at(ticket_at):
		return _hand_in(
			group, contributions, {"assignment_attachment": file_url}, {"attached_by_submit_py": True}
		)
