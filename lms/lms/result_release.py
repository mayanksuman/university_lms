"""Fork: a learner's marks on a batch's assessment wait until everything its learners submitted
there is graded. Until then the learner gets their work without its marks, and no notice.
Learners who have not submitted hold nothing up; staff always see marks."""

from collections.abc import Iterable

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document

from lms.lms.batch_assessment import ASSIGNMENT, QUIZ
from lms.lms.gradebook import Marks, learners_of, marks_in, waits_for_others
from lms.lms.utils import get_lms_route

HELD_STATUS = "Awaiting results"
MARK_FIELDS = (
	"obtained_marks",
	"rubric_scores",
	"comments",
	"evaluator_annotations",
	"evaluator_name",
	"evaluated_on",
)
SUBMISSIONS = {
	"LMS Assignment Submission": (ASSIGNMENT, "assignment"),
	"LMS Quiz Submission": (QUIZ, "quiz"),
}


def is_held(batch: str | None, doctype: str, name: str, member: str) -> bool:
	return bool(batch) and waits_for_others(marks_in(batch, doctype, name, learners_of(batch)), member)


def hide_held_grade(submission: dict, member: str) -> None:
	"""A graded assignment submission as its member may see it."""
	if submission["status"] == "Not Graded":  # a kit's manual part is graded, its tests are not
		submission["rubric_scores"] = None if member == frappe.session.user else submission["rubric_scores"]
	if (
		member == frappe.session.user
		and submission["status"] in ("Pass", "Fail")
		and is_held(submission["batch"], ASSIGNMENT, submission["assignment"], member)
	):
		submission.update({**dict.fromkeys(MARK_FIELDS), "status": HELD_STATUS})


def hide_held_scores(quiz: str, attempts: list[dict]) -> list[dict]:
	"""The session user's attempts at `quiz`, without the scores their batch still waits for."""
	batches = {attempt.pop("batch") for attempt in attempts}
	if any(is_held(batch, QUIZ, quiz, frappe.session.user) for batch in batches):
		for attempt in attempts:
			attempt.update({"score": None, "percentage": None, "held": True})
	return attempts


def hide_held_statuses(batch: str, assessments: Iterable[dict]) -> None:
	"""The batch's assessments, each with the session user's own status."""
	member = frappe.session.user
	for row in assessments:
		if row.get("submission") and is_held(batch, row["assessment_type"], row["assessment_name"], member):
			row.update({"status": HELD_STATUS, "submission": {"name": row["submission"]["name"]}})


def send_or_hold(doc: Document, notification: dict, *, now_graded: bool) -> None:
	"""Tell the member of submission `doc`, unless its marks wait for others. The save that
	grades the batch's last waiting one (`now_graded`) tells everyone else their results are out."""
	doctype, field = SUBMISSIONS[doc.doctype]
	name = doc.get(field)
	marks = marks_in(doc.batch, doctype, name, learners_of(doc.batch)) if doc.batch else Marks(0, {})
	if waits_for_others(marks, doc.member):
		return
	make_notification_logs(notification, [doc.member])
	others = [user for user in marks.by_member if user != doc.member]
	if not (now_graded and others):
		return
	title = frappe.db.get_value(doctype, name, "title")
	page = f"quiz/{name}" if doctype == QUIZ else f"assignment-submission/{name}/new"
	make_notification_logs(
		frappe._dict(
			subject=_("The results of {0} are out").format(frappe.bold(title)),
			document_type=doctype,
			document_name=name,
			from_user=frappe.session.user,
			type="Alert",
			link=get_lms_route(page),
		),
		others,
	)
