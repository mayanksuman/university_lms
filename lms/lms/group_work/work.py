"""Handing in a group's work, and showing it to the group's members."""

from urllib.parse import quote, unquote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import get_fullname, now_datetime
from werkzeug.wrappers import Response

from lms.lms.assignment_files import serve_attached
from lms.lms.group_work import (
	ASSIGNMENT,
	GROUP,
	SUBMISSION,
	captain_of,
	group_of,
	is_group_work,
	row_of,
	work_of,
)
from lms.lms.learner_access import can_read
from lms.lms.learner_methods import allow_learners
from lms.lms.private_media import restore_private_media_links, rewrite_private_media_links
from lms.lms.submission_batch import told_batch

GRADED = ("Pass", "Fail")
NO_GRADE = {
	"status": "Not Graded",
	"obtained_marks": 0,
	"manual_graded": 0,
	"graded_by": None,
	"rubric_scores": None,
	"evaluator": None,
	"evaluator_name": None,
	"evaluated_on": None,
}


# --- A submission's own hooks ---------------------------------------------------------


def place_in_group(doc: Document) -> None:
	"""From before_insert: the group and its batch, never taken from the request."""
	group = doc.flags.group
	doc.assignment_group = group.name if group else None
	if group:
		doc.batch = group.batch


def refuse_outside_group(doc: Document) -> None:
	"""From validate: group work is handed in through `hand_in` only."""
	if doc.flags.group or not (doc.is_new() or doc.changed(("answer", "assignment_attachment"))):
		return
	if is_group_work(doc.assignment):
		frappe.throw(_("Your group's captain hands in group work, for the whole group."))


# --- Handing in -----------------------------------------------------------------------


def captains_group(assignment: str) -> Document:
	"""The session user's group, whose captain they are, else a refusal. Locked: a captain's
	two tries at once make one submission."""
	user = frappe.session.user
	told_batch(ASSIGNMENT, assignment, user)
	group = group_of(assignment, user)
	if not group:
		frappe.throw(_("You haven't been put in a group yet. Ask your instructor."), frappe.PermissionError)
	captain = captain_of(group)
	if not captain or captain.member != user:
		frappe.throw(
			_("Only your group's captain, {0}, can submit its work.").format(
				captain.member_name if captain else "—"
			),
			frappe.PermissionError,
		)
	return frappe.get_doc(GROUP, group.name, for_update=True)


def hand_in(group: Document, contributions: dict[str, str | None], flags: dict, **content: object) -> str:
	"""Save the work on the group's submission, the contributions, and a submission for every
	member. `contributions` is by member. Returns the captain's own submission."""
	from lms.lms.submission_grace import assert_open

	empty = [row.member_name for row in group.members if not (contributions.get(row.member) or "").strip()]
	if empty:
		frappe.throw(_("Write what each member did. No contribution yet for: {0}.").format(", ".join(empty)))
	if group.group_graded or any(row.individual_graded for row in group.members):
		frappe.throw(_("This submission is graded, so its answer cannot change."))
	# The captain's window counts, also when the work is on a group-mate's submission.
	assert_open(group.assignment)
	user = frappe.session.user
	name = group.submission or _submission_in(group, user)
	doc = (
		frappe.get_doc(SUBMISSION, name)
		if name
		else frappe.new_doc(SUBMISSION, assignment=group.assignment, member=user)
	)
	doc.update(content)
	doc.flags.update({**flags, "group": group})
	# nosemgrep: lms-unjustified-ignore-permissions - the group's work, changed by its captain (captains_group)
	doc.save(ignore_permissions=True)
	for row in group.members:
		row.contribution = contributions[row.member].strip()
	group.update({"submission": doc.name, "submitted_by": user, "submitted_on": now_datetime()})
	# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype, written for the group's captain
	group.save(ignore_permissions=True)
	give_members_submissions(group)
	return _submission_in(group, user)


def give_members_submissions(group: Document) -> None:
	"""Every member of a group that has handed in has a submission in it, owned by them."""
	for row in group.members:
		if _submission_in(group, row.member):
			continue
		doc = frappe.new_doc(SUBMISSION, assignment=group.assignment, member=row.member)
		doc.flags.update({"group": group, "holds_no_work": True})
		# nosemgrep: lms-unjustified-ignore-permissions - a member's own submission, made when their group hands in
		doc.insert(ignore_permissions=True)
		frappe.db.set_value(SUBMISSION, doc.name, "owner", row.member, update_modified=False)


def _submission_in(group: Document, member: str) -> str | None:
	"""The member's submission in the group's batch. One made in another group moves to this
	one, without that group's grade."""
	found = frappe.db.get_value(
		SUBMISSION,
		{"assignment": group.assignment, "member": member, "batch": group.batch},
		["name", "assignment_group"],
		as_dict=True,
	)
	if found and found.assignment_group != group.name:
		frappe.db.set_value(SUBMISSION, found.name, {**NO_GRADE, "assignment_group": group.name})
	return found and found.name


@allow_learners
@frappe.whitelist(methods=["POST"])
def submit_group_work(
	assignment: str,
	contributions: dict[str, str],
	answer: str | None = None,
	assignment_attachment: str | None = None,
) -> str:
	"""The captain hands in, or changes, the group's work, with every member's contribution by
	their `key` in get_my_group. Returns the captain's own submission."""
	group = captains_group(assignment)
	# The page got its private files under serve_work_file.
	endpoint = _file_endpoint(_submission_in(group, frappe.session.user) or "")
	if (assignment_attachment or "").startswith(endpoint):
		assignment_attachment = unquote(assignment_attachment.removeprefix(endpoint))
	return hand_in(
		group,
		{row.member: contributions.get(row.name) for row in group.members},
		{},
		answer=restore_private_media_links(answer, endpoint),
		assignment_attachment=assignment_attachment,
	)


# --- Showing it -----------------------------------------------------------------------


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_my_group(assignment: str) -> dict | None:
	"""The caller's group for an assignment: its members and what each did, and the group's
	marks and feedback once the caller's result is out. None without a group."""
	user = frappe.session.user
	group = group_of(assignment, user)
	if not group:
		return None
	rolls = roll_numbers(group)
	captain = captain_of(group)
	return {
		"group": group.group_name,
		"is_captain": bool(captain and captain.member == user),
		"captain_name": captain.member_name if captain else None,
		"members": [
			{
				"key": row.name,
				"member_name": row.member_name,
				"roll_number": rolls.get(row.member) or "",
				"captain": bool(row.captain),
				"contribution": row.contribution or "",
			}
			for row in group.members
		],
		"submitted_by": get_fullname(group.submitted_by) if group.submitted_by else None,
		"submitted_on": group.submitted_on,
		"result": _result(group, user),
	}


def _result(group: Document, user: str) -> dict | None:
	from lms.lms.group_work.marks import group_marks
	from lms.lms.result_release import is_held

	own = {"assignment": group.assignment, "member": user, "batch": group.batch, "status": ["in", GRADED]}
	if not frappe.db.exists(SUBMISSION, own) or is_held(group.batch, ASSIGNMENT, group.assignment, user):
		return None
	assignment = frappe.get_cached_doc(ASSIGNMENT, group.assignment)
	return {
		"group_marks": group_marks(group, assignment),
		"max_group_marks": assignment.max_group_marks,
		"individual_marks": row_of(group, user).individual_marks,
		"max_individual_marks": assignment.max_individual_marks,
		"group_comments": group.group_comments,
	}


def roll_numbers(group: Document) -> dict[str, str | None]:
	members = [row.member for row in group.members]
	return dict(frappe.get_all("User", {"name": ["in", members]}, ["name", "roll_number"], as_list=True))


def show_group_work(submission: dict) -> None:
	"""From get_submission: a group member's submission shows the group's work, its private
	files under `serve_work_file`, since Frappe opens them to who uploaded them only."""
	from lms.lms.submission_access import is_learner_view

	if not submission.assignment_group:
		return
	work = work_of(submission)
	for field in ("answer", "assignment_attachment", "evaluator_annotations"):
		submission[field] = work.get(field)
	if not is_learner_view(submission):
		return
	if submission.status not in GRADED:  # a group-mate's own grade may be out already
		submission.evaluator_annotations = None
	endpoint = _file_endpoint(submission.name)
	submission.answer = rewrite_private_media_links(submission.answer, endpoint)
	if (submission.assignment_attachment or "").startswith("/private/"):
		submission.assignment_attachment = endpoint + quote(submission.assignment_attachment)


def _file_endpoint(submission: str) -> str:
	"""One parameter: an "&" would not survive the answer's editor."""
	return f"/api/method/lms.lms.group_work.work.serve_work_file?file={quote(submission)}:"


@allow_learners
@frappe.whitelist(methods=["GET"])
@rate_limit(limit=20000, seconds=60 * 60, user_based=True)
def serve_work_file(file: str) -> Response:
	"""Stream a file of a group's work: `<a member's submission>:<its private URL>`. An
	Assignment Kit's archive is read through lms.lms.archive_review instead."""
	from lms.lms.submission_access import files_closed_to

	submission, _colon, file_url = unquote(file).partition(":")
	if not frappe.db.exists(SUBMISSION, submission) or not can_read(SUBMISSION, submission):
		raise frappe.PermissionError
	doc = frappe.get_doc(SUBMISSION, submission)
	is_kit = frappe.db.get_value(ASSIGNMENT, doc.assignment, "type") == "Assignment Kit"
	if is_kit or files_closed_to(doc):
		raise frappe.PermissionError
	return serve_attached(file_url, SUBMISSION, work_of(doc).name, ("answer", "assignment_attachment"))
