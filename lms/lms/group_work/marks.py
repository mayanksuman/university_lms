"""Marks on group work: the group's, once for everyone, plus each member's own."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from lms.lms.access.submission import require_grader
from lms.lms.group_work import ASSIGNMENT, GROUP, SUBMISSION, row_of
from lms.lms.quizzes.marks import format_marks, round_marks


def _method(assignment: Document) -> str:
	return (assignment.grading_method or "Manual") if assignment.type == "Assignment Kit" else "Manual"


def group_marks(group: Document, assignment: Document, work: Document | None = None) -> float | None:
	"""The group's marks, None while they wait for a grader or the tests. `work`: the group's
	submission while it is being saved."""
	manual = flt(group.group_marks) if group.group_graded else None
	method = _method(assignment)
	if method == "Manual" or not group.submission:
		return manual
	tested = work or frappe.db.get_value(
		SUBMISSION, group.submission, ["auto_status", "auto_score"], as_dict=True
	)
	tests = flt(tested.auto_score) if tested.auto_status == "Done" else None
	if method == "Automatic":  # a grader's marks stand over the tests'
		return tests if manual is None else manual
	return None if manual is None or tests is None else round_marks(manual + tests)


def settle(doc: Document) -> bool:
	"""From grade_assignment_by_marks: a group member's marks and status, graded once the group's
	marks and their own are in. False for any other submission, which is graded as usual."""
	if not doc.assignment_group:
		return False
	from lms.lms.assessment_marks import passes

	if not (doc.flags.regrade or doc.flags.graded_by_tests):
		frappe.throw(_("Grade group work for the whole group."))
	group = frappe.get_doc(GROUP, doc.assignment_group)
	row = row_of(group, doc.member)
	if not row:  # left the group: keeps the marks they had
		return True
	assignment = frappe.get_cached_doc(ASSIGNMENT, doc.assignment)
	shared = group_marks(group, assignment, doc if doc.name == group.submission else None)
	needs_own = flt(assignment.max_individual_marks) > 0
	graded = shared is not None and bool(row.individual_graded or not needs_own)
	doc.max_marks = round_marks(assignment.max_marks)
	doc.obtained_marks = round_marks(flt(shared) + flt(row.individual_marks)) if graded else 0
	doc.rubric_scores = group.group_rubric_scores if group.group_graded else None
	passed = passes(doc.obtained_marks, doc.max_marks, assignment.passing_percentage or 0)
	doc.status = ("Pass" if passed else "Fail") if graded else "Not Graded"
	doc.manual_graded = _has_graders_part(group, row, assignment, needs_own)
	return True


def _has_graders_part(group: Document, row: Document, assignment: Document, needs_own: bool) -> bool:
	"""Whether a grader has given all that one gives, though the tests may still be due."""
	if not (group.group_graded or row.individual_graded):
		return False
	by_tests = _method(assignment) == "Automatic"
	return bool((group.group_graded or by_tests) and (row.individual_graded or not needs_own))


def _regrade(
	group: Document, comments: dict[str, str | None] | None = None, skip: str | None = None, **flags: bool
) -> None:
	"""Settle every member's submission again. `comments` is by member."""
	for name in frappe.get_all(SUBMISSION, {"assignment_group": group.name}, pluck="name"):
		doc = frappe.get_doc(SUBMISSION, name)
		if name == skip or not row_of(group, doc.member):
			continue
		if comments and (comments.get(doc.member) or "") != (doc.comments or ""):
			doc.comments = comments.get(doc.member)
		doc.flags.update(flags)
		# nosemgrep: lms-unjustified-ignore-permissions - validate_grading allows only a grader of each submission, or the tests
		doc.save(ignore_permissions=True)


def after_tests(doc: Document) -> None:
	"""From apply_result, once the submission holding the group's work has its tests' result."""
	if doc.assignment_group:
		_regrade(frappe.get_doc(GROUP, doc.assignment_group), skip=doc.name, graded_by_tests=True)


def _group_for(submission: str, *, lock: bool = False) -> tuple[Document, Document]:
	"""The group of a submission the caller may grade, and the submission holding its work."""
	doc = frappe.get_doc(SUBMISSION, submission)
	require_grader(doc)
	if not doc.assignment_group:
		frappe.throw(_("This submission isn't group work."))
	group = frappe.get_doc(GROUP, doc.assignment_group, for_update=lock)
	return group, frappe.get_doc(SUBMISSION, group.submission)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_group_grading(submission: str) -> dict:
	"""For the grading panel: the group, its marks, and its members with theirs."""
	group, work = _group_for(submission)
	return _grading(group, work)


def _grading(group: Document, work: Document) -> dict:
	from lms.lms.assignment_kit.mixed import is_mixed, manual_max

	assignment = frappe.get_cached_doc(ASSIGNMENT, group.assignment)
	own = {
		row.member: row
		for row in frappe.get_all(
			SUBMISSION, {"assignment_group": group.name}, ["member", "status", "comments"]
		)
	}
	members = []
	for row in group.members:
		submitted = own.get(row.member) or frappe._dict()
		members.append(
			{
				"key": row.name,
				"member_name": row.member_name,
				"captain": bool(row.captain),
				"contribution": row.contribution or "",
				"individual_marks": row.individual_marks if row.individual_graded else None,
				"comments": submitted.comments or "",
				"status": submitted.status or "Not Graded",
			}
		)
	return {
		"group_name": group.group_name,
		"submission": work.name,
		"group_marks": group.group_marks if group.group_graded else None,
		"group_total": group_marks(group, assignment),
		"group_rubric_scores": group.group_rubric_scores if group.group_graded else None,
		"group_comments": group.group_comments or "",
		"max_group_marks": assignment.max_group_marks,
		"manual_max": manual_max(assignment),
		"is_mixed": is_mixed(assignment.name),
		"max_individual_marks": assignment.max_individual_marks,
		"members": members,
	}


@frappe.whitelist(methods=["POST"])
def grade_group(
	submission: str,
	group_marks: float | None = None,
	rubric_scores: str | None = None,
	group_comments: str | None = None,
	members: list[dict] | None = None,
) -> dict:
	"""Set a group's grade as a whole: its marks (`rubric_scores` instead, with a rubric), the
	feedback to it, and its members' {key, individual_marks, comments}. Empty marks withdraw them."""
	from lms.lms.html_sanitizer import sanitize_rich_text

	group, work = _group_for(submission, lock=True)
	assignment = frappe.get_cached_doc(ASSIGNMENT, group.assignment)
	before = _marks_of(group)
	_set_group_marks(group, assignment, group_marks, rubric_scores)
	group.group_comments = sanitize_rich_text(group_comments)
	comments = _set_member_marks(group, assignment, members or [])
	if _marks_of(group) != before:
		_refuse_early(work)
	# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; the grader was checked above
	group.save(ignore_permissions=True)
	_regrade(group, comments, regrade=True)
	return _grading(group, work)


def _marks_of(group: Document) -> list:
	return [group.group_graded, flt(group.group_marks), group.group_rubric_scores] + [
		(row.individual_graded, flt(row.individual_marks)) for row in group.members
	]


def _refuse_early(work: Document) -> None:
	from lms.lms.grading_lock import grading_opens_on

	if opens_on := grading_opens_on(work):
		frappe.throw(_("Grading opens when submissions close on {0}.").format(opens_on))


def _read_marks(value: object, highest: float, refusal: str) -> tuple[float, int]:
	"""(marks, whether given)."""
	if value is None or value == "":
		return 0, 0
	marks = round_marks(value)
	if not 0 <= marks <= highest:
		frappe.throw(refusal.format(format_marks(highest)))
	return marks, 1


def _set_group_marks(
	group: Document, assignment: Document, marks: float | None, rubric_scores: str | None
) -> None:
	from lms.lms.assignment_kit.mixed import manual_max
	from lms.lms.rubric import active_rubric, score_rubric

	group.group_rubric_scores = None
	rubric = active_rubric(assignment.name)
	if rubric:
		picks = score_rubric(rubric, rubric_scores) if frappe.parse_json(rubric_scores or "[]") else []
		group.group_rubric_scores = frappe.as_json(picks) if picks else None
		marks = sum(pick["marks"] for pick in picks) if picks else None
	group.group_marks, group.group_graded = _read_marks(
		marks, manual_max(assignment), _("Give the group marks from 0 to {0}.")
	)


def _set_member_marks(group: Document, assignment: Document, given: list[dict]) -> dict[str, str | None]:
	"""Returns their comments, by member."""
	rows = {row.name: row for row in group.members}
	comments = {}
	for entry in given:
		row = rows.get(entry.get("key"))
		if not row:
			frappe.throw(_("This group's members have changed. Reload the page."))
		row.individual_marks, row.individual_graded = _read_marks(
			entry.get("individual_marks"),
			flt(assignment.max_individual_marks),
			_("Give individual marks from 0 to {0}."),
		)
		comments[row.member] = entry.get("comments")
	return comments
