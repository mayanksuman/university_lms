"""Which batch a quiz, assignment or programming exercise submission belongs to.

Every submission carries the batch it was made in (its `batch` field), set once, by the
server, when it is created: the learner's current batch for the assessment. A batch is
a candidate if the learner is enrolled in it, it lists the assessment and it isn't
frozen (lms.lms.gradebook). With several candidates (a learner in two running batches
that share an assessment) the request's `batch` must name one of them: the pages ask the
learner (AskBatch.vue), and work sent without it is refused, never filed by a guess
(`told_batch`). What a page only shows falls back to the one an instructor reopened it in
for the learner, else the one whose window is open now, else the one running today that
started last, else the one that started last (`current_batch`). A learner who takes the
course without a batch, or whose batches don't list the assessment, submits with no batch;
one whose batches listing it are all frozen can't submit it until enrolled in a current
batch that lists it.

Everything that reads submissions reads them by (assessment, batch, member): a repeater's
work from a frozen batch never shows, counts or opens in their new batch, and staff see
a batch's submissions through that batch. lms.lms.permissions' submission rules call
`narrow_query` and `narrow_permission` below: a TA sees only work they have a role in.
"""

import frappe
from frappe import _
from frappe.utils import get_datetime, getdate, nowdate

from lms.lms.schedule_utils import get_schedule_block_reason

GRADING = "LMS Batch Grading"
ASSIGNMENT, QUIZ, EXERCISE = "LMS Assignment", "LMS Quiz", "LMS Programming Exercise"
# submission doctype -> (assessment doctype, field naming the assessment)
SUBMISSIONS = {
	"LMS Assignment Submission": (ASSIGNMENT, "assignment"),
	"LMS Quiz Submission": (QUIZ, "quiz"),
	"LMS Programming Exercise Submission": (EXERCISE, "exercise"),
}
SUBMISSION_OF = {assessment: doctype for doctype, (assessment, _field) in SUBMISSIONS.items()}
# Stands for "the learner's current batch" where a caller doesn't name one.
CURRENT = object()


class DuplicateSubmissionError(frappe.ValidationError):
	"""A second assignment submission by the learner in the same batch. Two saves at once
	(submit.py run twice, two tabs) can both find none and both create one: the check
	runs as a locking read while the new submission holds the ASG-SUB naming series
	row, which every new assignment submission takes first, so the later save waits for
	the earlier one's commit, sees its submission and is refused with this."""


# --- Which batch ---------------------------------------------------------------------


def frozen_batches() -> set[str]:
	return set(frappe.get_all(GRADING, {"frozen": 1}, pluck="batch"))


def is_frozen(batch: str | None) -> bool:
	return bool(batch) and bool(frappe.db.get_value(GRADING, {"batch": batch}, "frozen"))


def candidates(doctype: str, name: str, member: str) -> list[str]:
	"""The learner's batches that list the assessment and aren't frozen."""
	from lms.lms.batch_assessment import batches_using

	if not name or not member:
		return []
	batches = batches_using(doctype, name, member)
	if not batches:
		return []
	frozen = frozen_batches()
	return [batch for batch in batches if batch not in frozen]


def _request_hint() -> str | None:
	"""The `batch` the page sent with the request, if any."""
	hint = getattr(frappe.local, "form_dict", None) and frappe.local.form_dict.get("batch")
	return hint if isinstance(hint, str) and hint else None


def current_batch(doctype: str, name: str, member: str, hint: str | None = None) -> str | None:
	"""The batch the learner works on the assessment in now, or None (see the module doc)."""
	found = candidates(doctype, name, member)
	if not found:
		return None
	hint = hint or _request_hint()
	if hint in found:
		return hint
	if len(found) == 1:
		return found[0]
	return _pick(doctype, name, member, found)


def told_batch(doctype: str, name: str, member: str) -> str | None:
	"""current_batch for work about to be made, a quiz about to start or a kit about to be
	downloaded: with several candidates the request must name one."""
	found = candidates(doctype, name, member)
	if len(found) > 1 and _request_hint() not in found:
		frappe.throw(
			_("This is in more than one of your batches. Open it from the batch you are doing it for."),
			title=_("Which Batch?"),
		)
	return current_batch(doctype, name, member)


@frappe.whitelist(methods=["POST"])
def get_batches_to_choose(doctype: str, name: str) -> list[dict]:
	"""The session user's batches to choose between before they work on the assessment;
	none when there is nothing to choose."""
	found = candidates(doctype, name, frappe.session.user)
	if len(found) < 2:
		return []
	return frappe.get_all("LMS Batch", {"name": ["in", found]}, ["name", "title"], order_by="start_date desc")


def _pick(doctype: str, name: str, member: str, batches: list[str]) -> str:
	from lms.lms.batch_assessment import ROW, batch_window, own_window
	from lms.lms.deadline_exemption import reopened

	# An instructor reopened it for this learner in a batch (deadline_exemption.py): that one.
	reopened_in = [batch for batch in batches if reopened(doctype, name, member, batch)]
	if len(reopened_in) == 1:
		return reopened_in[0]
	batches = reopened_in or batches

	own = own_window(doctype, name)
	rows = {
		row.batch: row
		for row in frappe.get_all(
			ROW,
			{"assessment_type": doctype, "assessment_name": name, "batch": ["in", batches]},
			["batch", "schedule_start", "schedule_end"],
		)
	}
	open_now = []
	for batch in batches:
		window = batch_window(rows.get(batch), own)
		if not window or get_schedule_block_reason(1, window.schedule_start, window.schedule_end) is None:
			open_now.append(batch)
	if len(open_now) == 1:
		return open_now[0]
	pool = open_now or batches
	dates = {
		row.name: row
		for row in frappe.get_all(
			"LMS Batch", {"name": ["in", pool]}, ["name", "start_date", "end_date", "creation"]
		)
	}
	today = getdate(nowdate())

	def running(batch):
		row = dates.get(batch)
		return (
			bool(row)
			and (not row.start_date or getdate(row.start_date) <= today)
			and (not row.end_date or getdate(row.end_date) >= today)
		)

	def started(batch):
		row = dates.get(batch)
		return getdate(row.start_date) if row and row.start_date else get_datetime(row.creation).date()

	running_now = [batch for batch in pool if running(batch)]
	return max(running_now or pool, key=started)


def resolve(doctype: str, name: str, member: str, batch=CURRENT) -> str | None:
	"""`batch` as given, or the learner's current batch for CURRENT."""
	return current_batch(doctype, name, member) if batch is CURRENT else batch


def batch_filter(batch: str | None) -> dict:
	"""A frappe filter for submissions of `batch` (None: those made without one)."""
	return {"batch": batch} if batch else {"batch": ["is", "not set"]}


def mine(doctype: str, name: str, member: str, batch=CURRENT) -> dict:
	"""Filters for the learner's submissions to the assessment in `batch` (default: the
	current one): {"assignment": ..., "member": ..., "batch": ...}."""
	field = SUBMISSIONS[SUBMISSION_OF[doctype]][1]
	return {field: name, "member": member} | batch_filter(resolve(doctype, name, member, batch))


# --- On a new submission ------------------------------------------------------------------


def assign_batch(doc) -> None:
	"""Submission validate: a new submission gets its batch; a saved one keeps it. A batch
	sent with the new submission is taken only if it is one of the learner's candidates.
	A learner whose batches listing the assessment are all frozen is refused."""
	doctype, field = SUBMISSIONS[doc.doctype]
	if not doc.is_new():
		before = doc.get_doc_before_save()
		stored = before.get("batch") if before else frappe.db.get_value(doc.doctype, doc.name, "batch")
		if (doc.get("batch") or None) != (stored or None):
			frappe.throw(_("A submission's batch can't change."))
		return
	name, member = doc.get(field), doc.get("member")
	given = doc.get("batch")
	if given:
		if given not in candidates(doctype, name, member):
			frappe.throw(_("{0} can't submit this in batch {1}.").format(member, given))
		return
	doc.batch = told_batch(doctype, name, member)
	if not doc.batch and _only_frozen(doctype, name, member):
		frappe.throw(
			_("Your batch for this is closed. Ask your instructor to enroll you in the current one."),
			frappe.PermissionError,
		)


def _only_frozen(doctype: str, name: str, member: str) -> bool:
	"""Whether the learner has batches listing the assessment, all frozen: their work on it
	ended with those batches, so nothing is made outside one."""
	from lms.lms.batch_assessment import batches_using

	return bool(name and member and batches_using(doctype, name, member))


# --- Staff reach -------------------------------------------------------------------------


def _staff_batches(user: str) -> tuple[set[str], set[str]]:
	"""(batches `user` instructs, batches `user` is a Grader of that aren't frozen)."""
	from lms.lms.people import GRADER
	from lms.lms.permissions import _role_parents, _taught, is_record_owner

	instructs = set(_taught("LMS Batch", user).run(pluck=True))
	instructs |= {
		batch
		for batch in frappe.get_all("LMS Batch", {"owner": user}, pluck="name")
		if is_record_owner("LMS Batch", batch, user=user)
	}
	frozen = frozen_batches()
	grades = set(_role_parents("LMS Batch", GRADER, user).run(pluck=True)) - frozen
	return instructs, grades


def reaches_batch(batch: str, user: str) -> bool:
	"""Whether `user` may see `batch`'s submissions at all: its instructors always, its
	Graders while it isn't frozen."""
	instructs, grades = _staff_batches(user)
	return batch in instructs or batch in grades


# A TA (a Grader, not an instructor) reads every submission of their batch while it isn't
# frozen, to answer learners' questions about it; they change only work a person must grade.
INSTRUCTOR_SITE_ROLES = {"Course Creator", "Moderator", "System Manager"}


def needs_grading(doctype: str, assessment: str) -> bool:
	"""Whether a person grades submissions to the assessment: an assignment that is graded
	and isn't an Assignment Kit graded automatically, or a quiz with Open Ended questions.
	A programming exercise never: the server grades it."""
	if doctype == "LMS Assignment Submission":
		row = frappe.db.get_value(
			ASSIGNMENT, assessment, ["grade_assignment", "type", "grading_method"], as_dict=True
		)
		return (
			bool(row)
			and (row.grade_assignment is None or bool(row.grade_assignment))
			and not (row.type == "Assignment Kit" and row.grading_method == "Automatic")
		)
	if doctype == "LMS Quiz Submission":
		return bool(
			frappe.db.exists(
				"LMS Quiz Question", {"parent": assessment, "parenttype": QUIZ, "type": "Open Ended"}
			)
		)
	return False


def _needs_grading_sql(doctype: str) -> str:
	"""needs_grading as a condition on `tab{doctype}`."""
	table = f"`tab{doctype}`"
	if doctype == "LMS Assignment Submission":
		return (
			f"{table}.`assignment` in (select `name` from `tabLMS Assignment` where"
			" ifnull(`grade_assignment`, 1) = 1"
			" and not (`type` = 'Assignment Kit' and ifnull(`grading_method`, '') = 'Automatic'))"
		)
	if doctype == "LMS Quiz Submission":
		return (
			f"{table}.`quiz` in (select `parent` from `tabLMS Quiz Question`"
			" where `parenttype` = 'LMS Quiz' and `type` = 'Open Ended')"
		)
	return "1 = 0"


def _ta_outside_batches(user: str) -> bool:
	"""For work made in no batch: whether `user` reaches it only as a TA."""
	return not INSTRUCTOR_SITE_ROLES & set(frappe.get_roles(user))


def _unrestricted(user: str) -> bool:
	from lms.lms.permissions import _is_unrestricted

	return _is_unrestricted(user)


READ_PTYPES = {"read", "select", "print", "report"}


def narrow_permission(doc, user: str, ptype: str | None = None) -> bool:
	"""The batch half of a submission's doc permission, after upstream's: a TA sees only
	work they have a role in. Its member, unless it was made in a frozen batch. Work made in a batch: that batch's
	instructors; its Graders while it isn't frozen -- each of them, whoever the batch names
	as the assessment's evaluators (that only says whose job it is) -- who read all of it
	and change only what needs grading (no `ptype`: a change). Work made in no batch: a TA
	only if it needs grading."""
	if not doc.get("name") or doc.get("__islocal") or _unrestricted(user):
		return True
	_assessment, field = SUBMISSIONS[doc.doctype]
	stored = frappe.db.get_value(doc.doctype, doc.name, ["batch", "member", field], as_dict=True)
	if not stored:
		return True
	if stored.member == user:  # their own, unless its batch is over (frozen_view.py)
		return not is_frozen(stored.batch)
	if stored.batch:
		instructs, grades = _staff_batches(user)
		if stored.batch in instructs:
			return True
		return stored.batch in grades and (
			ptype in READ_PTYPES or needs_grading(doc.doctype, stored.get(field))
		)
	return not _ta_outside_batches(user) or needs_grading(doc.doctype, stored.get(field))


def narrow_query(doctype: str, user: str) -> str:
	"""narrow_permission as a condition, ANDed to upstream's list conditions."""
	if _unrestricted(user):
		return ""
	instructs, grades = _staff_batches(user)
	table = f"`tab{doctype}`"
	gradable = _needs_grading_sql(doctype)

	def within(batches):
		return f"{table}.`batch` in ({', '.join(frappe.db.escape(b) for b in sorted(batches))})"

	unbatched = f"ifnull({table}.`batch`, '') = ''"
	# A learner's own work from frozen batches is gone with the batch (frozen_view.py): a
	# repeater's earlier work never shows on the new term's pages, nor opens by its name.
	frozen = frozen_batches()
	own = f"{table}.`member` = {frappe.db.escape(user)}"
	if frozen:
		own = f"({own} and ({unbatched} or not {within(frozen)}))"
	from lms.lms.result_release import held_submissions

	if held := held_submissions(doctype, user):  # else a filter on their marks tells them
		own = f"({own} and {table}.`name` not in ({', '.join(frappe.db.escape(name) for name in held)}))"
	parts = [
		own,
		f"({unbatched} and {gradable})" if _ta_outside_batches(user) else unbatched,
	]
	if instructs:
		parts.append(within(instructs))
	if grades - instructs:
		parts.append(within(grades - instructs))  # a list is a read: all of their batches' work
	return "(" + " or ".join(parts) + ")"


def in_current_batch(doctype: str, submission: str) -> bool:
	"""Whether the session user's own `submission` is of their current batch. Someone
	else's answers True: the caller's own permission check handles it."""
	assessment, field = SUBMISSIONS[doctype]
	row = frappe.db.get_value(doctype, submission, ["member", field, "batch"], as_dict=True)
	if not row or row.member != frappe.session.user:
		return True
	return (row.batch or None) == current_batch(assessment, row.get(field), row.member)
