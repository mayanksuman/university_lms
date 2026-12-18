"""The grading lock and the grader of an assignment submission (spec-grading-lock.md).

`evaluator` is the submission's grader: set from the session on its first grading
(ungraded to Pass or Fail), kept by every later save, an instructor's included,
and emptied by a clear (back to Not Graded). A client's value is never used.

Once graded, only its grader or an instructor may change its evaluation fields.
An evaluation an instructor graded is open to every TA while the submission's
batch has evaluators for the assignment (lms/lms/batch_assessment.py). Both grading paths count: Grade and Clear evaluation on
an assignment with max marks, and the status dropdown on one without.

Nobody grades while learners can still change their work: a grade, marks or
rubric pick change is refused until the learner's batch window has closed.

The same call records `evaluator_name`, `evaluated_on` (the latest evaluation
change) and the submission's `max_marks` (the assignment's while Not Graded,
frozen at each grading), and `notify_grading` tells the learner when a grade is
given or withdrawn (spec-assignment-rubric.md §5.4-§5.7), a grade only once the
batch is graded (lms/lms/result_release.py).

`enforce_grading_lock` is one call in the submission controller's validate,
after the rules that settle the evaluation fields, so it compares final values.
"""

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, now_datetime

from lms.lms.batch_assessment import ASSIGNMENT, evaluators_for, full_names, window_for
from lms.lms.rubric import parse_scores
from lms.lms.submission_grace import GRACE
from lms.lms.utils import PRIVILEGED_ROLES, get_lms_route

GRADED = ("Pass", "Fail")
INSTRUCTOR_ROLES = {"Course Creator", "Moderator", "System Manager"}
SUBMISSION = "LMS Assignment Submission"


def _evaluation(doc) -> tuple:
	"""The evaluation fields. The first three are the grade, which waits for `schedule_end`;
	the last, the PDF annotations, doesn't move `evaluated_on`."""
	rows = [row for row in parse_scores(doc.get("rubric_scores")) if isinstance(row, dict)]
	return (
		doc.get("status") or "Not Graded",
		flt(doc.get("obtained_marks"), 2),
		tuple((row.get("criterion"), row.get("level")) for row in rows),
		doc.get("comments") or "",
		tuple(row.get("comment") or "" for row in rows),
		doc.get("evaluator_annotations") or "",
	)


NOT_GRADED = ("Not Graded", 0.0, ())


def _is_instructor(user: str) -> bool:
	return bool(INSTRUCTOR_ROLES & set(frappe.get_roles(user)))


def locked_grader(stored, user: str) -> str | None:
	"""The grader who locks `stored`'s evaluation against `user`, or None if `user` may change it."""
	grader = stored.get("evaluator")
	if stored.get("status") not in GRADED or not grader or grader == user or _is_instructor(user):
		return None
	if _is_instructor(grader) and evaluators_for(
		ASSIGNMENT, stored.get("assignment"), stored.get("member"), stored.get("batch")
	):
		return None
	return grader


def grading_opens_on(submission) -> str | None:
	"""When grading opens, formatted, while the learner's batch window is still open; else None."""
	window = window_for(
		ASSIGNMENT, submission.get("assignment"), submission.get("member"), batch=submission.get("batch")
	)
	end = window.schedule_end if window else None
	if end and frappe.db.get_value(ASSIGNMENT, submission.get("assignment"), "type") == "Assignment Kit":
		end = get_datetime(end) + GRACE  # a submit.py archive may still arrive (submission_grace.py)
	if not end or now_datetime() > get_datetime(end):
		return None
	return frappe.format(end, {"fieldtype": "Datetime"})


def _grader_name(grader: str) -> str:
	return frappe.db.get_value("User", grader, "full_name") or grader


def enforce_grading_lock(doc) -> None:
	"""Refuse a locked change to the evaluation, then record it. A learner's evaluation
	fields are already reverted, so for them only the recording runs."""
	stored = None if doc.is_new() else doc.get_doc_before_save()
	user = frappe.session.user
	before, after = (_evaluation(stored) if stored else NOT_GRADED), _evaluation(doc)
	if PRIVILEGED_ROLES & set(frappe.get_roles()):
		if before[:3] != after[:3]:
			opens_on = grading_opens_on(doc)
			if opens_on:
				frappe.throw(_("Grading opens when submissions close on {0}.").format(opens_on))
		if stored and before != after:
			grader = locked_grader(stored, user)
			if grader:
				frappe.throw(
					_("This submission was graded by {0}.").format(_grader_name(grader)),
					frappe.PermissionError,
				)
	_record_evaluation(doc, stored, user, before, after)


def _record_evaluation(doc, stored, user: str, before: tuple, after: tuple) -> None:
	from lms.lms.assignment_kit.mixed import record_grader

	was_graded = bool(stored) and stored.get("status") in GRADED
	regrade = before[:3] != after[:3]
	if record_grader(doc, stored, user, before, after):  # Manual + Automatic: its own grader record
		pass
	elif doc.status not in GRADED:
		doc.evaluator = doc.evaluator_name = doc.evaluated_on = doc.graded_by = None
	elif doc.flags.automatic_grade:
		# Assignment Kit tests (assignment_kit/grading.py): no grader, so no one is locked out.
		doc.evaluator = doc.evaluator_name = None
		doc.evaluated_on, doc.graded_by = now_datetime(), "Automatic"
	elif not was_graded or (regrade and stored.get("graded_by") == "Automatic"):
		doc.evaluator, doc.evaluator_name, doc.evaluated_on = user, _grader_name(user), now_datetime()
		doc.graded_by = "Person"
	else:
		doc.evaluator, doc.evaluator_name = stored.get("evaluator"), stored.get("evaluator_name")
		changed = before[:5] != after[:5]
		doc.evaluated_on = now_datetime() if changed else stored.get("evaluated_on")
	regraded = (
		doc.flags.grading_action or doc.status not in GRADED or not was_graded or before[:3] != after[:3]
	)
	doc.max_marks = (
		frappe.db.get_value("LMS Assignment", doc.assignment, "max_marks")
		if regraded
		else stored.get("max_marks")
	)


def notify_grading(doc) -> None:
	"""Tell the learner their assignment was graded (or re-graded), or the grade withdrawn.
	Comment edits notify nothing. Worked out here, in validate, and sent from on_update
	(send_grading_notice), once the save stands and the batch's hold can be read."""
	stored = None if doc.is_new() else doc.get_doc_before_save()
	if not stored:
		return
	if doc.status in GRADED and _evaluation(stored)[:3] != _evaluation(doc)[:3]:
		subject = _("Your assignment {0} has been graded")
	elif stored.get("status") in GRADED and doc.status not in GRADED:
		subject = _("Your grade on {0} has been withdrawn")
	else:
		return
	doc.flags.grading_notice = (
		frappe._dict(
			{
				"subject": subject.format(frappe.bold(doc.assignment_title)),
				"email_content": doc.comments,
				"document_type": doc.doctype,
				"document_name": doc.name,
				"from_user": frappe.session.user,
				"type": "Alert",
				"link": get_lms_route(f"assignment-submission/{doc.assignment}/{doc.name}"),
			}
		),
		doc.status not in GRADED,
	)


def send_grading_notice(doc) -> None:
	"""on_update: notify_grading's notice, held while the batch has ungraded work
	(lms/lms/result_release.py)."""
	if not doc.flags.grading_notice:
		return
	from lms.lms.result_release import hold_or_send

	notification, withdrawn = doc.flags.pop("grading_notice")
	hold_or_send(doc, notification, withdrawn)


@frappe.whitelist(methods=["POST"])
def get_grading_lock(submission: str) -> dict:
	"""For the grading panel: is the submission's evaluation locked for the session
	user, who graded it if someone else did, and its batch's assigned evaluator.
	The server rule is the real gate."""
	if not isinstance(submission, str) or not submission:
		frappe.throw(_("Invalid submission."))
	frappe.only_for(list(PRIVILEGED_ROLES))
	doc = frappe.get_doc(SUBMISSION, submission)
	doc.check_permission("read")
	user = frappe.session.user
	grader = doc.evaluator if doc.status in GRADED and doc.evaluator != user else None
	assigned = evaluators_for(ASSIGNMENT, doc.assignment, doc.member, doc.batch)
	return {
		"locked": bool(locked_grader(doc, user)),
		"grader_name": _grader_name(grader) if grader else None,
		"opens_on": grading_opens_on(doc),
		"assigned_evaluator_name": full_names(assigned),
	}
