"""Marking a quiz submission, and who last did it and when (spec-quiz-evaluation.md).

Upstream blocks direct writes to a quiz submission, so a TA or instructor who
reviews the quiz marks its Open Ended answers through `mark_quiz_submission`,
which changes those marks and nothing else. `stamp_quiz_evaluation` (one call in
the submission controller's validate, after validate_marks has rounded the
marks) records who and when, only when some question's marks changed; any
other save, and any value a client sends, leaves the stored values.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from lms.lms.gradebook import ensure_not_frozen
from lms.lms.permissions import can_review_submission
from lms.lms.quiz_marks import round_marks
from lms.lms.submission_batch import narrow_permission
from lms.lms.utils import PRIVILEGED_ROLES

SUBMISSION = "LMS Quiz Submission"

FIELDS = ("evaluator", "evaluator_name", "evaluated_on")


def stamp_quiz_evaluation(doc) -> None:
	ensure_not_frozen("LMS Quiz", doc.quiz, doc.member, doc.batch)
	stored = None if doc.is_new() else doc.get_doc_before_save()
	for field in FIELDS:
		doc.set(field, stored.get(field) if stored else None)
	if not stored:
		return
	before = {row.name: round_marks(row.marks) for row in stored.result}
	changed = any(before.get(row.name) != round_marks(row.marks) for row in doc.result)
	# A first marking counts even when it leaves every mark at 0 (an answer worth nothing).
	first_marking = doc.flags.marking and not stored.get("evaluated_on")
	if changed or first_marking:
		doc.evaluator = frappe.session.user
		doc.evaluator_name = frappe.db.get_value("User", doc.evaluator, "full_name") or doc.evaluator
		doc.evaluated_on = now_datetime()


@frappe.whitelist(methods=["POST"])
def mark_quiz_submission(submission: str, marks: dict | str) -> dict:
	"""Set the marks of a submission's Open Ended answers: `marks` maps a result row's name to its marks."""
	frappe.only_for(list(PRIVILEGED_ROLES))
	if isinstance(marks, str):
		marks = json.loads(marks)
	if not isinstance(submission, str) or not isinstance(marks, dict):
		frappe.throw(_("Invalid marks."))
	doc = frappe.get_doc(SUBMISSION, submission)
	if not can_review_submission("LMS Quiz", doc.quiz, doc.member) or not narrow_permission(
		doc, frappe.session.user
	):
		frappe.throw(_("You can't mark this submission."), frappe.PermissionError)
	rows = {row.name: row for row in doc.result if row.question_type == "Open Ended"}
	for name, value in marks.items():
		if name not in rows or flt(value) < 0:
			frappe.throw(_("Only an Open Ended answer can be marked, with marks of 0 or more."))
		rows[name].marks = flt(value)
	doc.flags.marking = bool(marks)
	# nosemgrep: lms-unjustified-ignore-permissions - upstream blocks direct writes; this changes only Open Ended marks, after the review check above
	doc.save(ignore_permissions=True)
	return {"score": doc.score, "percentage": doc.percentage}
