"""A frozen batch is over: only its instructors still see it, and nothing of it changes.

Freezing a batch (LMS Batch Grading.frozen, gradebook.py) closes it for good. From then
on its learners and TAs -- everyone but its instructors -- no longer see it: not in the
batch lists, not its page or marks, not the submissions made in it, their own included
(submission_batch.narrow_permission / narrow_query). Its instructors (owner and
Editors, permissions.can_instruct_batch), Moderators and admins keep it; its Graders,
like the rest of its People, lose it.

Nothing of a frozen batch changes, for anyone, Moderators and Administrator included:
not the batch, its People, enrollments, settings, groups, reopened windows, classes,
attendance or discussion. It never unfreezes. It can only be deleted. guard() refuses
the save of any record a batch owns, so every path is covered, the desk's included;
submissions and marks have their own check (gradebook.ensure_not_frozen).

A frozen batch no longer lends its quizzes, assignments and exercises to its Graders and
learners either, so a TA of last term's batch can't read a reused exercise's hidden tests.

Upstream reaches this through one-line hooks: utils.can_view_batch,
update_batch_filters, can_access_topic and validate_batch_access, lms_batch.has_permission /
get_permission_query_conditions, permissions._reaches_through_a_batch / _batch_condition,
and the "*" validate and on_trash doc_events.
"""

import frappe
from frappe import _

from lms.lms.submission_batch import GRADING, frozen_batches, is_frozen


class FrozenBatchError(frappe.ValidationError):
	pass


def _unrestricted(user: str) -> bool:
	from lms.lms.permissions import _is_unrestricted

	return _is_unrestricted(user)


def hidden_batches(user: str | None = None) -> set[str]:
	"""The frozen batches `user` no longer sees: all but those they instruct."""
	from lms.lms.permissions import can_instruct_batch

	user = user or frappe.session.user
	frozen = frozen_batches()
	if not frozen or _unrestricted(user):
		return set()
	return {batch for batch in frozen if not can_instruct_batch(batch, user=user)}


def hides(batch: str | None, user: str | None = None) -> bool:
	"""Whether `batch` is frozen and `user` doesn't instruct it."""
	from lms.lms.permissions import can_instruct_batch

	user = user or frappe.session.user
	return is_frozen(batch) and not _unrestricted(user) and not can_instruct_batch(batch, user=user)


def hide_in_filters(filters: dict) -> None:
	"""Leave the session user's hidden batches out of a batch-list `filters`, in place."""
	hidden = hidden_batches()
	if not hidden:
		return
	name = filters.get("name")
	if isinstance(name, list) and len(name) == 2 and name[0] == "in":
		filters["name"] = ["in", [b for b in name[1] if b not in hidden] or [""]]
	elif name is None:
		filters["name"] = ["not in", sorted(hidden)]
	elif isinstance(name, str) and name in hidden:
		filters["name"] = ""


def frozen_batch_query():
	"""The frozen batches as a subquery: they grant their assessments to their
	instructors alone (permissions._reaches_through_a_batch / _batch_condition)."""
	grading = frappe.qb.DocType(GRADING)
	return frappe.qb.from_(grading).select(grading.batch).where(grading.frozen == 1)


def query_condition(user: str | None = None) -> str:
	"""hides() as a condition on `tabLMS Batch`, ANDed to its list conditions."""
	hidden = hidden_batches(user)
	if not hidden:
		return ""
	return f"`tabLMS Batch`.`name` not in ({', '.join(frappe.db.escape(b) for b in sorted(hidden))})"


# --- Nothing changes ---------------------------------------------------------------

# A record a batch owns, and how to find its batch.
OWNED = {
	"LMS Batch": lambda doc: None if doc.is_new() else doc.name,
	"LMS Batch Enrollment": lambda doc: doc.get("batch"),
	"LMS Batch Assessment Setting": lambda doc: doc.get("batch"),
	"LMS Assignment Group": lambda doc: doc.get("batch"),
	"LMS Deadline Exemption": lambda doc: doc.get("batch"),
	"LMS Batch Feedback": lambda doc: doc.get("batch"),
	"LMS Live Class": lambda doc: doc.get("batch_name"),
	"LMS Live Class Participant": lambda doc: frappe.db.get_value(
		"LMS Live Class", doc.get("live_class"), "batch_name"
	),
	"Discussion Topic": lambda doc: _topic_batch(doc.get("reference_doctype"), doc.get("reference_docname")),
	"Discussion Reply": lambda doc: _topic_batch(
		*(
			frappe.db.get_value(
				"Discussion Topic", doc.get("topic"), ["reference_doctype", "reference_docname"]
			)
			or (None, None)
		)
	),
}
# Deleting a frozen batch is the one change it allows.
KEPT_ON_DELETE = {"LMS Batch"}


def _topic_batch(doctype: str | None, name: str | None) -> str | None:
	return name if doctype == "LMS Batch" else None


def refuse_change(batch: str | None) -> None:
	if is_frozen(batch):
		frappe.throw(
			_("This batch is frozen: nothing in it can change. It can only be deleted."), FrozenBatchError
		)


def guard(doc, method: str | None = None) -> None:
	"""doc_events "*" validate and on_trash: a frozen batch's records don't change, and its
	freeze isn't undone."""
	if doc.doctype == GRADING:
		before = doc.get_doc_before_save()
		if before and before.frozen and not doc.frozen:
			frappe.throw(_("A frozen batch can't be unfrozen."), FrozenBatchError)
		return
	batch_of = OWNED.get(doc.doctype)
	if not batch_of or (method == "on_trash" and doc.doctype in KEPT_ON_DELETE):
		return
	batch = batch_of(doc)
	if method == "on_trash" and batch and batch == frappe.flags.deleting_batch:
		return  # the frozen batch is being deleted, and takes this with it (batch_deletion.py)
	refuse_change(batch)
