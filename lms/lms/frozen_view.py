"""A frozen batch is over: only its instructors still see it.

Freezing a batch (LMS Batch Grading.frozen, gradebook.py) closes it for good. From then
on its learners and TAs -- everyone but its instructors -- no longer see it: not in the
batch lists, not its page or marks, not the submissions made in it, their own included
(submission_batch.narrow_permission / narrow_query). Its instructors (owner and
Editors, permissions.can_instruct_batch), Moderators and admins keep it; its Graders,
like the rest of its People, lose it.

Upstream reaches this through one-line hooks: utils.can_view_batch and
update_batch_filters, and lms_batch.has_permission / get_permission_query_conditions.
"""

import frappe

from lms.lms.submission_batch import frozen_batches, is_frozen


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


def query_condition(user: str | None = None) -> str:
	"""hides() as a condition on `tabLMS Batch`, ANDed to its list conditions."""
	hidden = hidden_batches(user)
	if not hidden:
		return ""
	return f"`tabLMS Batch`.`name` not in ({', '.join(frappe.db.escape(b) for b in sorted(hidden))})"
