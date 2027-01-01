"""Fork: a frozen batch is over. Its editors freeze it from the gradebook (lms/lms/gradebook.py)
once its grades are final, and it never unfreezes.

Nothing in it changes again, for anyone, Moderators included: `guard` refuses saving or deleting
any record it owns. Only its editors and Moderators still see it: not its learners or Graders,
who also lose the work made in it and the assessments it ran. All that is left to do is delete it,
which takes everything of it.

LMS Batch.frozen is the flag: an access check reads it from the cached batch."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Criterion
from frappe.utils import now_datetime
from pypika.queries import QueryBuilder
from pypika.terms import Term

GRADING = "LMS Batch Grading"
LIVE_CLASS = "LMS Live Class"
GROUP = "LMS Assignment Group"
SUBMISSIONS = {
	"LMS Assignment Submission": ("LMS Assignment", "assignment"),
	"LMS Quiz Submission": ("LMS Quiz", "quiz"),
	"LMS Programming Exercise Submission": ("LMS Programming Exercise", "exercise"),
}
# The records a batch owns, and the field naming it.
OWNED = {
	"LMS Batch": "name",
	"LMS Batch Enrollment": "batch",
	"LMS Batch Assessment Setting": "batch",
	"LMS Batch Feedback": "batch",
	"LMS External Assessment": "batch",
	GRADING: "batch",
	GROUP: "batch",
	LIVE_CLASS: "batch_name",
	**dict.fromkeys(SUBMISSIONS, "batch"),
}


class FrozenBatchError(frappe.ValidationError):
	pass


def is_frozen(batch: str | None) -> bool:
	return bool(batch) and bool(frappe.get_cached_value("LMS Batch", batch, "frozen"))


def frozen_batches() -> QueryBuilder:
	batch = frappe.qb.DocType("LMS Batch")
	return frappe.qb.from_(batch).select(batch.name).where(batch.frozen == 1)


def is_learner_in(batch: str | None, user: str | None = None) -> bool:
	"""Enrolled in the batch, which still runs."""
	member = user or frappe.session.user
	return not is_frozen(batch) and bool(
		frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member})
	)


def hides(batch: str | None, user: str | None = None) -> bool:
	"""Whether `user` has lost the batch and all that was made in it."""
	from lms.lms.access.batch import can_edit_batch

	return is_frozen(batch) and not can_edit_batch(batch, user=user)


def visible_work(batch: Term, user: str) -> Criterion:
	"""`hides` for a list: rows of no batch, of one that isn't frozen, or of one `user` edits."""
	from lms.lms.access.batch import taught_by

	return batch.isnull() | batch.notin(frozen_batches()) | batch.isin(taught_by("LMS Batch", user))


# --- Nothing changes ---------------------------------------------------------------


def refuse_change(batch: str | None) -> None:
	if is_frozen(batch) and batch != frappe.flags.deleting_batch:
		frappe.throw(
			_("This batch is frozen: nothing in it can change. It can only be deleted."), FrozenBatchError
		)


def guard(doc: Document, method: str | None = None) -> None:
	"""doc_events "*" validate and on_trash."""
	if doc.doctype == "LMS Batch":
		if method == "on_trash":
			return
		before = doc.get_doc_before_save()
		if doc.frozen and not (before and before.frozen):
			frappe.throw(_("Freeze a batch from its gradebook."), FrozenBatchError)
	for batch in {_batch_of(doc), _batch_of(doc.get_doc_before_save())}:
		refuse_change(batch)
	if doc.doctype in SUBMISSIONS and doc.is_new() and not doc.batch:
		_refuse_leftover(doc)


def _batch_of(doc: Document | None) -> str | None:
	if not doc:
		return None
	if field := OWNED.get(doc.doctype):
		return doc.get(field)
	if doc.doctype == "LMS Live Class Participant":
		return frappe.db.get_value(LIVE_CLASS, doc.live_class, "batch_name")
	if doc.doctype == "Discussion Topic":
		return doc.reference_docname if doc.reference_doctype == "LMS Batch" else None
	if doc.doctype == "Discussion Reply":
		return frappe.db.get_value(
			"Discussion Topic", {"name": doc.topic, "reference_doctype": "LMS Batch"}, "reference_docname"
		)
	return None


def _refuse_leftover(doc: Document) -> None:
	"""Work in no batch, by a learner who took the assessment in one that has frozen."""
	from lms.lms.access.assessment_placements import running_batches

	doctype, field = SUBMISSIONS[doc.doctype]
	frozen = [batch for batch in running_batches(doctype, doc.get(field)) if is_frozen(batch)]
	if frozen and frappe.db.exists("LMS Batch Enrollment", {"batch": ["in", frozen], "member": doc.member}):
		refuse_change(frozen[0])


# --- Freezing and deleting ---------------------------------------------------------


def freeze(grading: Document) -> None:
	"""For lms.lms.gradebook.freeze_batch, which checks who asks and that the grades are final."""
	grading.update({"frozen_by": frappe.utils.get_fullname(), "frozen_on": now_datetime()})
	# nosemgrep: lms-unjustified-ignore-permissions - the caller checked the batch's editor
	grading.save(ignore_permissions=True)
	frappe.db.set_value("LMS Batch", grading.batch, "frozen", 1)


def delete_work(batch: Document) -> None:
	"""LMSBatch.on_trash, first: a frozen batch's submissions, with their files, and groups go with
	it. Those of any other batch outlive it, as upstream."""
	if not is_frozen(batch.name):
		return
	frappe.flags.deleting_batch = batch.name  # lets guard pass what goes with the batch
	for doctype in (GROUP, *SUBMISSIONS):
		for name in frappe.get_all(doctype, {"batch": batch.name}, pluck="name"):
			# nosemgrep: lms-unjustified-ignore-permissions - the batch they belong to is being deleted
			frappe.delete_doc(doctype, name, ignore_permissions=True, force=True, delete_permanently=True)
