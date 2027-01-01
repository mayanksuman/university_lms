# Copyright (c) 2021, Frappe and contributors
# For license information, please see license.txt

from collections.abc import Iterable

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import validate_url

from lms.lms.access.assessment import can_access_assessment
from lms.lms.access.submission import (
	assessment_submission_has_permission,
	can_grade_own,
	can_review_submission,
	require_grader,
	set_submission_scope,
	submission_query_conditions,
)
from lms.lms.assessment_marks import MARK_FIELDS, grade_assignment_by_marks
from lms.lms.assignment_attachment import ARCHIVES, delete_replaced_attachment, validate_file_content
from lms.lms.assignment_kit.mixed import manual_part, take_manual_part
from lms.lms.batch_assessment import apply_batch_window
from lms.lms.files import get_attachable_files, has_message, validate_attachable_file
from lms.lms.grading_lock import settle_grader
from lms.lms.group_work.work import place_in_group, refuse_outside_group, show_group_work
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.learner_access import can_read
from lms.lms.learner_methods import allow_learners
from lms.lms.lessons.completion import complete_lessons_after_grading
from lms.lms.result_release import hide_held_grade, send_or_hold
from lms.lms.schedule_utils import assert_within_schedule
from lms.lms.submission_batch import batch_filter, mine, told_batch
from lms.lms.utils import get_lms_route

# The files an Audio assignment's player can play, as frontend/src/utils/audio.ts lists them.
AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".m4a", ".aac", ".oga", ".opus", ".weba")
# The files each file assignment takes; the upload picker filters the same in the browser.
FILE_EXTENSIONS = {
	"Document": (".doc", ".docx", ".odt"),
	"PDF": (".pdf",),
	"Image": (
		*(".png", ".jpg", ".jpeg", ".jfif", ".gif", ".webp", ".svg", ".bmp"),
		*(".avif", ".heic", ".heif", ".tif", ".tiff"),
	),
	"Audio": AUDIO_EXTENSIONS,
	"Video": (".mp4", ".mov"),
	"Assignment Kit": tuple(ARCHIVES),  # fork
}
# What the member files, and what a reviewer sets.
ANSWER_FIELDS = ("answer", "assignment_attachment")
GRADE_FIELDS = (*MARK_FIELDS, "comments", "evaluator_annotations", "evaluator")
GRADES = ("Pass", "Fail", "Not Graded")


class LMSAssignmentSubmission(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		answer: DF.TextEditor | None
		assignment: DF.Link
		assignment_attachment: DF.Attach | None
		assignment_title: DF.Data | None
		batch: DF.Link | None
		comments: DF.TextEditor | None
		course: DF.Link | None
		evaluated_on: DF.Datetime | None
		evaluator: DF.Link | None
		evaluator_annotations: DF.LongText | None
		evaluator_name: DF.Data | None
		lesson: DF.Link | None
		max_marks: DF.Float
		member: DF.Link
		member_name: DF.Data | None
		obtained_marks: DF.Float
		question: DF.TextEditor | None
		rubric_scores: DF.JSON | None
		status: DF.Literal["Pass", "Fail", "Not Graded", "Not Applicable"]
		type: DF.Literal["Document", "PDF", "URL", "Image", "Text", "Audio"]
	# end: auto-generated types

	def before_insert(self) -> None:
		self.member = self.member or frappe.session.user
		set_submission_scope(self)
		place_in_group(self)
		# One member's submissions queue on their User row, so validate_duplicates sees them all.
		frappe.db.get_value("User", self.member, "name", for_update=True)

	def validate(self) -> None:
		self.validate_member()
		self.validate_grading()
		refuse_outside_group(self)
		self.validate_answer_change()
		self.sanitize_rich_text_fields()
		self.validate_schedule_window()
		self.validate_duplicates()
		self.validate_answer()
		validate_attachable_file(self, "assignment_attachment")
		self.validate_status()

	def validate_file(self) -> None:
		"""A file assignment is answered with a file of its type, through the API too."""
		kind = frappe.db.get_value("LMS Assignment", self.assignment, "type")
		extensions = FILE_EXTENSIONS.get(kind)
		path = (self.assignment_attachment or "").split("?", 1)[0].lower()
		if extensions and not path.endswith(extensions):
			frappe.throw(
				_("Upload a file of one of these types: {0}.").format(
					", ".join(ext.lstrip(".") for ext in extensions)
				),
				title=_("Wrong File Type"),
			)
		if extensions:
			validate_file_content(self, kind)

	def sanitize_rich_text_fields(self) -> None:
		"""Drop form controls the framework's allowlist keeps: `comments` is mailed as
		`email_content`, and both fields render outside the SPA where v-safe-html does not."""
		for field in ("comments", "answer"):
			self.set(field, sanitize_rich_text(self.get(field)))

	def changed(self, fields: tuple[str, ...]) -> bool:
		"""Whether any of `fields` differs from the stored row; on insert, whether any is set."""
		before = self.get_doc_before_save()
		if not before:
			return any(self.get(field) and self.get(field) != "Not Graded" for field in fields)
		return any(self.get(field) != before.get(field) for field in fields)

	def validate_grading(self) -> None:
		# fork: a score of 0 changes no field, nor do group marks that wait for individual ones
		tested = self.flags.graded_by_tests or self.flags.regrade
		if not (tested or self.changed(GRADE_FIELDS)):
			return
		require_grader(self)
		if self.changed(("status",)) and self.status not in GRADES:
			frappe.throw(_("Grade a submission Pass, Fail or Not Graded."))
		if tested or self.changed(MARK_FIELDS):
			grade_assignment_by_marks(self)
		settle_grader(self)

	def validate_answer_change(self) -> None:
		"""Only the member edits the answer, and not once it is graded."""
		before = self.get_doc_before_save()
		if not (before and self.changed(ANSWER_FIELDS)):
			return
		if before.member != frappe.session.user and not self.flags.group:
			frappe.throw(_("Only the member can change their answer."), frappe.PermissionError)
		if before.status != "Not Graded":
			frappe.throw(_("This submission is graded, so its answer cannot change."))
		if before.assignment_attachment != self.assignment_attachment:
			self.evaluator_annotations = None  # they mark the file it replaces

	def validate_answer(self) -> None:
		if not (self.is_new() or self.changed(ANSWER_FIELDS)) or self.flags.holds_no_work:
			return
		if not (has_message(self.answer) or self.assignment_attachment):
			frappe.throw(_("Add an answer before you submit."))
		self.validate_url()
		self.validate_file()

	def validate_schedule_window(self) -> None:
		"""The member files and edits the answer only inside the assignment's schedule.
		Reviewers grade outside it."""
		if self.member != frappe.session.user or not self.changed(ANSWER_FIELDS):
			return

		schedule = frappe.db.get_value(
			"LMS Assignment",
			self.assignment,
			["title", "enable_scheduling", "schedule_start", "schedule_end"],
			as_dict=True,
		)
		if not schedule:
			return
		apply_batch_window(schedule, "LMS Assignment", self.assignment, self.batch)

		assert_within_schedule(
			schedule.enable_scheduling,
			schedule.schedule_start,
			schedule.schedule_end,
			label=schedule.title or _("This assignment"),
		)

	def validate_member(self) -> None:
		"""A learner files and edits only their own answer to an assignment they can
		open; staff act for a learner only on a submission they review."""
		user = frappe.session.user
		if self.member == user or self.flags.group:
			if not can_access_assessment("LMS Assignment", self.assignment):
				frappe.throw(_("You do not have access to this assignment."), frappe.PermissionError)
		elif not can_review_submission(self.doctype, self.as_dict(), user=user):
			frappe.throw(_("You can only submit assignments for your own account."), frappe.PermissionError)

	def on_update(self) -> None:
		self.validate_private_attachments()
		delete_replaced_attachment(self)
		self.complete_lessons_on_pass()

	def complete_lessons_on_pass(self) -> None:
		if self.status != "Pass" or not self.has_value_changed("status"):
			return

		complete_lessons_after_grading(self.member, "LMS Assignment", self.assignment)

	def validate_duplicates(self) -> None:
		# A grade is no duplicate, and locking the others from a saved row can deadlock two graders.
		if not (self.is_new() or self.changed(("assignment", "member"))):
			return
		# A locking read: it sees a submission committed while before_insert waited.
		if frappe.db.get_value(
			"LMS Assignment Submission",
			{
				"assignment": self.assignment,
				"member": self.member,
				"name": ["!=", self.name],
				**batch_filter(self.batch),  # fork: one per batch
			},
			for_update=True,
		):
			title = (
				frappe.db.get_value("Course Lesson", self.lesson, "title")
				if self.lesson
				else frappe.db.get_value("LMS Assignment", self.assignment, "title")
			)
			frappe.throw(_("A submission for {0} by {1} already exists.").format(title, self.member_name))

	def validate_url(self) -> None:
		if self.type == "URL" and not validate_url(self.answer, True, ["http", "https"]):
			frappe.throw(_("Please enter a valid URL."))

	def validate_status(self) -> None:
		if self.is_new():
			return
		doc_before_save = self.get_doc_before_save()
		if not doc_before_save:
			return
		if doc_before_save.status != self.status or doc_before_save.comments != self.comments:
			self.trigger_update_notification()

	def validate_private_attachments(self) -> None:
		if self.type == "Text":
			from bs4 import BeautifulSoup

			soup = BeautifulSoup(self.answer or "", "html.parser")
			images = soup.find_all("img")
			self.attach_images_to_document(images)

	def attach_images_to_document(self, images: Iterable) -> None:
		sources = []
		for img in images:
			src = img.get("src", "")
			if src.startswith("/private/files/"):
				sources.append(src)

		files = get_attachable_files(sources, self, frappe.session.user)
		for src in sources:
			file = files.get(src)
			if file:
				frappe.db.set_value(
					"File",
					file.name,
					{
						"attached_to_doctype": self.doctype,
						"attached_to_name": self.name,
						"attached_to_field": "answer",
					},
				)

	def grade(
		self,
		status: str,
		comments: str | None = None,
		obtained_marks: float | None = None,
		rubric_scores: str | None = None,
	) -> None:
		"""Pass or fail the submission, with comments, as the caller. validate checks the caller."""
		require_grader(self)
		self.update({"status": status, "comments": comments, "rubric_scores": rubric_scores})
		if obtained_marks is not None:
			self.obtained_marks = obtained_marks
		take_manual_part(self)
		# nosemgrep: lms-unjustified-ignore-permissions - validate_grading allows only a grader of this submission
		self.save(ignore_permissions=True)

	def trigger_update_notification(self) -> None:
		notification = frappe._dict(
			{
				"subject": _("The instructor has left a comment on your assignment {0}").format(
					frappe.bold(self.assignment_title)
				),
				"email_content": self.comments,
				"document_type": self.doctype,
				"document_name": self.name,
				"from_user": frappe.session.user,
				"type": "Alert",
				"link": get_lms_route(f"assignment-submission/{self.assignment}/{self.name}"),
			}
		)
		graded = self.get_doc_before_save().status == "Not Graded" and self.status in ("Pass", "Fail")
		send_or_hold(self, notification, now_graded=graded)


# email-ids: learners may read and file submissions through REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_submission(name: str) -> dict:
	"""A submission the caller may read: their own, or one they review."""
	# A missing name answers as a forbidden one, so names cannot be probed.
	if not frappe.db.exists("LMS Assignment Submission", name) or not can_read(
		"LMS Assignment Submission", name
	):
		frappe.throw(_("You cannot read this submission."), frappe.PermissionError)
	submission = frappe.db.get_value(
		"LMS Assignment Submission",
		name,
		[
			"name",
			"assignment",
			"member",
			"member_name",
			"status",
			"obtained_marks",
			"max_marks",
			"rubric_scores",
			"answer",
			"assignment_attachment",
			"comments",
			"evaluator_annotations",
			"evaluator_name",
			"evaluated_on",
			"course",
			"batch",
			"assignment_group",
		],
		as_dict=True,
	)
	show_group_work(submission)
	# email-ids: reviewers may get `member` again once no user ID is an email.
	member = submission.pop("member")
	hide_held_grade(submission, member)
	scope = {
		"assignment": submission.assignment,
		"course": submission.pop("course"),
		"batch": submission.pop("batch"),
	}
	submission.manual_part = manual_part(submission, member)
	submission.username = frappe.db.get_value("User", member, "username")
	submission.can_grade_own = member == frappe.session.user and can_grade_own(
		"LMS Assignment Submission", scope
	)
	return submission


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_own_submission(assignment: str) -> str | None:
	"""The name of the caller's submission to `assignment`, if any."""
	return frappe.db.get_value("LMS Assignment Submission", mine("LMS Assignment", "assignment", assignment))


@allow_learners
@frappe.whitelist(methods=["POST"])
def save_own_submission(
	assignment: str, answer: str | None = None, assignment_attachment: str | None = None
) -> str:
	"""File or edit the caller's answer to `assignment`. validate checks access, the
	schedule and the attachment; grading fields stay with reviewers."""
	# As validate refuses a hidden one; the Link check would name a missing one.
	if not frappe.db.exists("LMS Assignment", assignment):
		frappe.throw(_("You do not have access to this assignment."), frappe.PermissionError)
	told_batch("LMS Assignment", assignment, frappe.session.user)  # fork: not another batch's answer
	name = frappe.db.get_value("LMS Assignment Submission", mine("LMS Assignment", "assignment", assignment))
	doc = (
		frappe.get_doc("LMS Assignment Submission", name)
		if name
		else frappe.new_doc("LMS Assignment Submission", assignment=assignment, member=frappe.session.user)
	)
	doc.update({"answer": answer, "assignment_attachment": assignment_attachment})
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own submission; validate checks it
	doc.save(ignore_permissions=True)
	return doc.name


@frappe.whitelist(methods=["POST"])
def grade_submission(
	name: str,
	status: str,
	comments: str | None = None,
	obtained_marks: float | None = None,
	rubric_scores: str | None = None,
) -> None:
	"""Grade an assignment submission Pass, Fail or Not Graded, with comments. For its
	reviewers."""
	frappe.get_doc("LMS Assignment Submission", name).grade(status, comments, obtained_marks, rubric_scores)


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_submission_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return submission_query_conditions("LMS Assignment Submission", user)
