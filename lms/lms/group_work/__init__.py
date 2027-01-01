"""Fork: group work, an assignment its learners hand in as groups.

A batch's editors form the groups of each such assignment (roster.py): every learner in one
group, each group with one captain. Only the captain hands in, saying what each member did
(work.py, and contributions.py for an Assignment Kit). Every member keeps an LMS Assignment
Submission of their own, for their own marks, so the gradebook, held results and reminders
still read one submission per learner.

The work itself is on one of them, the group's `submission`: the first captain's. So its
tests, archive review and annotations run once per group. The others show it (`work_of`).

Marks (marks.py) are the group's, given once by a grader, a rubric or the kit's tests, plus
each member's individual ones. Max marks is the sum of both."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from lms.lms.quizzes.marks import round_marks
from lms.lms.submission_batch import current_batch

ASSIGNMENT, SUBMISSION = "LMS Assignment", "LMS Assignment Submission"
GROUP, MEMBER = "LMS Assignment Group", "LMS Assignment Group Member"
GROUP_FIELDS = ("group_work", "max_group_marks", "max_individual_marks")


def group_max(assignment: Document) -> float:
	"""What a grader, a rubric or the tests grade out of: the group marks on group work."""
	return round_marks(
		assignment.get("max_group_marks") if assignment.get("group_work") else assignment.max_marks
	)


def validate_group_work(doc: Document) -> None:
	"""LMS Assignment validate."""
	before = doc.get_doc_before_save()
	if (
		before
		and any(flt(before.get(field)) != flt(doc.get(field)) for field in GROUP_FIELDS)
		and frappe.db.exists(SUBMISSION, {"assignment": doc.name})
	):
		frappe.throw(_("Group work and its marks can't change once someone has submitted."))
	if not doc.group_work:
		return
	if flt(doc.max_group_marks) <= 0:
		frappe.throw(_("Group work needs Max Group Marks above 0."))
	if flt(doc.max_individual_marks) < 0:
		frappe.throw(_("Max Individual Marks can't be negative."))
	doc.max_marks = round_marks(flt(doc.max_group_marks) + flt(doc.max_individual_marks))


def is_group_work(assignment: str) -> bool:
	return bool(cint(frappe.db.get_value(ASSIGNMENT, assignment, "group_work")))


def group_of(assignment: str, user: str) -> Document | None:
	"""The user's group for the assignment in the batch they take it in now."""
	batch = current_batch(ASSIGNMENT, assignment, user)
	names = batch and frappe.get_all(
		GROUP,
		[[GROUP, "assignment", "=", assignment], [GROUP, "batch", "=", batch], [MEMBER, "member", "=", user]],
		pluck="name",
	)
	return frappe.get_doc(GROUP, names[0]) if names else None


def row_of(group: Document, member: str) -> Document | None:
	return next((row for row in group.members if row.member == member), None)


def captain_of(group: Document) -> Document | None:
	return next((row for row in group.members if row.captain), None)


def work_of(doc: Document | dict) -> Document | dict:
	"""The submission holding the work that submission `doc` shows: itself, or its group's. Who
	has left the group has no part in its work."""
	if not doc.get("assignment_group"):
		return doc
	holder = frappe.db.get_value(GROUP, doc.get("assignment_group"), "submission")
	if not holder or holder == doc.get("name"):
		return doc
	member = {"parent": doc.get("assignment_group"), "parenttype": GROUP, "member": doc.get("member")}
	return frappe.get_doc(SUBMISSION, holder) if frappe.db.exists(MEMBER, member) else doc


def shares_work(doc: Document | dict, user: str) -> bool:
	"""Whether submission `doc` holds the work of a group that `user` is in."""
	group = doc.get("name") and frappe.db.get_value(GROUP, {"submission": doc.get("name")})
	return bool(group) and bool(
		frappe.db.exists(MEMBER, {"parent": group, "parenttype": GROUP, "member": user})
	)


def delete_groups(doc: Document, method: str | None = None) -> None:
	"""LMS Batch and LMS Assignment on_trash. Submitted work still blocks the deletion."""
	groups = frappe.get_all(
		GROUP, {"batch" if doc.doctype == "LMS Batch" else "assignment": doc.name}, pluck="name"
	)
	frappe.db.delete(MEMBER, {"parenttype": GROUP, "parent": ["in", groups]})
	frappe.db.delete(GROUP, {"name": ["in", groups]})
