"""Fork: the archive a frozen batch is downloaded as: one .zip or .tar.zst, built in a background job.

It holds one Excel workbook, made in the browser where the marks are worked out (the gradebook,
then the sheets of lms/lms/batch_record.py), and a folder per assessment with what was handed in,
`instruction/` (what learners were given, with the rubric, kits, groups and answer key) and
`evaluation/` (a page per submission).

Whoever built it is emailed the link. It is kept KEEP_HOURS, and can be built again."""

import base64
import csv
import io
import os
import time
from collections.abc import Iterator
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document
from frappe.utils import add_to_date, escape_html, format_datetime, get_datetime, get_url, now_datetime
from frappe.utils.background_jobs import is_job_enqueued
from frappe.utils.response import send_private_file
from frappe.website.utils import cleanup_page_name as scrub
from werkzeug.wrappers import Response

from lms.lms import archive_pages as pages
from lms.lms.analytics_report import sheet_cell
from lms.lms.assignment_files import reference_files
from lms.lms.code_runner import BOILERPLATE
from lms.lms.files import get_upload, read_file_bytes
from lms.lms.frozen_batch import is_frozen
from lms.lms.gradebook import EXERCISE, GRADING, assessments_of, check_editor, grading_of, learners_of
from lms.lms.group_work.roster import group_rows
from lms.lms.rubric import active_rubric
from lms.lms.submission_archive import ArchiveFormat, file_part, submitted_files, write_archive
from lms.lms.utils import get_lms_route

KEEP_HOURS = 24
BUILD_TIMEOUT = 4 * 3600
# Under private/ but outside private/files, which Frappe serves and lists as File records.
FOLDER = "batch_archives"
SUBMISSION = "LMS Assignment Submission"

Files = Iterator[tuple[str, bytes]]


def archive_path(name: str) -> str:
	return frappe.get_site_path("private", FOLDER, os.path.basename(name))


def _job(batch: str) -> str:
	return f"batch_archive::{batch}"


def _is_ready(grading: Document) -> bool:
	return bool(
		grading.archive
		and get_datetime(grading.archive_expires_on) > now_datetime()
		and os.path.exists(archive_path(grading.archive))
	)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_archive(batch: str) -> dict:
	"""For the batch's editors: whether there is an archive to download, or one being built."""
	check_editor(batch)
	grading = grading_of(batch)
	ready = _is_ready(grading)
	return {
		"building": is_job_enqueued(_job(batch)),
		"ready": ready,
		"expires_on": grading.archive_expires_on if ready else None,
		"error": grading.archive_error,
	}


@frappe.whitelist(methods=["POST"])
def build_archive(batch: str, fmt: ArchiveFormat, workbook: str) -> None:
	"""`workbook`: the .xlsx file, in base64."""
	check_editor(batch)
	if not is_frozen(batch):
		frappe.throw(_("Freeze the batch before you build its archive."))
	if is_job_enqueued(_job(batch)):
		frappe.throw(_("The archive is being built."))
	frappe.enqueue(
		write_batch_archive,
		queue="long",
		timeout=BUILD_TIMEOUT,
		job_id=_job(batch),
		enqueue_after_commit=True,
		batch=batch,
		fmt=fmt,
		workbook=workbook,
	)


@frappe.whitelist(methods=["GET"])  # the link in the email
@frappe.read_only()
def download_archive(batch: str) -> Response:
	"""The file, for the batch's editors."""
	check_editor(batch)
	grading = grading_of(batch)
	if not _is_ready(grading):
		frappe.throw(
			_("The archive is no longer there. Build it again from the batch's gradebook."),
			frappe.DoesNotExistError,
		)
	suffix = grading.archive.split(".", 1)[1]
	response = send_private_file(f"{FOLDER}/{grading.archive}")
	response.headers.set("Content-Disposition", "attachment", filename=f"{scrub(batch)}_frozen.{suffix}")
	response.headers["Cache-Control"] = "no-store"  # the next one has the same address
	return response


def write_batch_archive(batch: str, fmt: ArchiveFormat, workbook: str) -> None:
	"""The background job, as whoever asked for it."""
	name = f"{frappe.generate_hash(length=20)}.{'zip' if fmt == 'zip' else 'tar.zst'}"
	path = archive_path(name)
	os.makedirs(os.path.dirname(path), exist_ok=True)
	title = frappe.db.get_value("LMS Batch", batch, "title")
	try:
		write_archive(path, batch_files(batch, base64.b64decode(workbook)), fmt)
	except Exception as error:
		frappe.db.rollback()
		if os.path.exists(path):
			os.remove(path)
		frappe.log_error(title="Batch archive failed", reference_doctype="LMS Batch", reference_name=batch)
		frappe.db.set_value(GRADING, batch, "archive_error", str(error)[:500] or type(error).__name__)
		_notify(batch, _("The archive of {0} could not be built").format(escape_html(title)))
		return
	delete_archive(grading_of(batch))
	expires = add_to_date(now_datetime(), hours=KEEP_HOURS)
	frappe.db.set_value(
		GRADING, batch, {"archive": name, "archive_error": None, "archive_expires_on": expires}
	)
	_notify(batch, _("The archive of {0} is ready").format(escape_html(title)))
	try:
		_email(batch, title, expires)
	except Exception:  # such as no outgoing account: the archive is there all the same
		frappe.log_error(
			title="Batch archive email failed", reference_doctype="LMS Batch", reference_name=batch
		)


def _gradebook_route(batch: str) -> str:
	return get_lms_route(f"batches/{quote(batch)}#gradebook")


def _notify(batch: str, subject: str) -> None:
	notification = {
		"subject": subject,
		"type": "Alert",
		"document_type": "LMS Batch",
		"document_name": batch,
		"link": _gradebook_route(batch),
	}
	make_notification_logs(frappe._dict(notification), [frappe.session.user])


def _email(batch: str, title: str, expires: object) -> None:
	query = urlencode({"batch": batch})
	frappe.sendmail(
		recipients=frappe.utils.get_email_address(frappe.session.user),
		subject=_("The archive of {0} is ready: download it within {1} hours").format(title, KEEP_HOURS),
		template="batch_archive_ready",
		args={
			"title": title,
			"hours": KEEP_HOURS,
			"expires": format_datetime(expires),
			"download_url": get_url(f"/api/method/lms.lms.batch_archive.download_archive?{query}"),
			"batch_url": get_url(_gradebook_route(batch)),
		},
	)


def delete_archive(grading: Document) -> None:
	if grading.archive and os.path.exists(path := archive_path(grading.archive)):
		os.remove(path)


def delete_expired_archives() -> None:
	"""Hourly. By the file's age, so what a killed job left behind goes too."""
	folder = frappe.get_site_path("private", FOLDER)
	if not os.path.isdir(folder):
		return
	for entry in os.scandir(folder):
		if entry.stat().st_mtime < time.time() - KEEP_HOURS * 3600:
			os.remove(entry.path)


# --- What it holds -----------------------------------------------------------------


def batch_files(batch: str, workbook: bytes) -> Files:
	"""Every file as (path, content). Files that are gone are named in _errors.txt."""
	root = f"{file_part(batch)}_frozen"
	yield f"{root}/{file_part(batch)}.xlsx", workbook
	errors: list[str] = []
	students = _students(batch)
	folders = set()
	for each in assessments_of(batch):
		if each.type not in HANDED_IN:
			continue  # an exam held outside the LMS: its marks are in the workbook
		doc = frappe.get_doc(each.type, each.name)
		folder = file_part(doc.title or doc.name)
		if folder.lower() in folders:
			folder = file_part(f"{folder}_{doc.name}")
		folders.add(folder.lower())
		instruction, handed_in = HANDED_IN[each.type]
		for name, content in instruction(doc, batch, errors):
			yield f"{root}/{folder}/instruction/{name}", content
		for name, content in handed_in(doc, batch, students, errors):
			yield f"{root}/{folder}/{name}", content
	if errors:
		yield f"{root}/_errors.txt", "\n".join(errors).encode()


def _students(batch: str) -> dict[str, tuple[str, str]]:
	"""User -> how their files are named, and how a page names them."""
	users = frappe.get_all(
		"User",
		{"name": ["in", list(learners_of(batch))]},
		["name", "full_name", "username", "roll_number"],
	)
	rolls = {user.name: user.roll_number or user.username or user.name for user in users}
	return {
		user.name: (file_part(rolls[user.name]), f"{user.full_name} ({rolls[user.name]})") for user in users
	}


def _submissions(doctype: str, field: str, doc: Document, batch: str, students: dict) -> Iterator[Document]:
	filters = {field: doc.name, "batch": batch, "member": ["in", list(students)]}
	for name in frappe.get_all(doctype, filters, pluck="name", order_by="creation"):
		yield frappe.get_doc(doctype, name)


def _stored(name: str, url: str, errors: list[str]) -> Files:
	file = get_upload(url.split("?", 1)[0])
	if file and file.exists_on_disk():
		yield name, read_file_bytes(file)
	else:
		errors.append(f"{name}: file not found ({url})")


def _suffix(url: str) -> str:
	stem, suffix = os.path.splitext(url.split("?", 1)[0])
	return ".tar" + suffix if stem.endswith(".tar") else suffix


def assignment_given(doc: Document, batch: str, errors: list[str]) -> Files:
	yield "instruction.md", pages.assignment_instruction(doc)
	for row in reference_files(doc):
		name = file_part(row["file_name"] or os.path.basename(row["file_url"]))
		yield from _stored(f"reference/{name}", row["file_url"], errors)
	if rubric := active_rubric(doc.name):
		yield "rubric.md", pages.rubric_page(rubric)
	if doc.type == "Assignment Kit":
		for label, url in (("base_kit", doc.kit_source), ("test_kit", doc.test_kit)):
			if url:
				yield from _stored(label + _suffix(url), url, errors)
	if doc.group_work:
		text = io.StringIO()
		csv.writer(text).writerows([map(sheet_cell, row) for row in group_rows(batch, doc.name)])
		yield "groups.csv", text.getvalue().encode()


def assignment_handed_in(doc: Document, batch: str, students: dict, errors: list[str]) -> Files:
	for submission in _submissions(SUBMISSION, "assignment", doc, batch, students):
		base, student = students[submission.member]
		if submission.assignment_attachment:
			yield from submitted_files(doc.name, [submission], errors)
		if submission.answer:
			yield f"{base}_{file_part(doc.name)}.md", pages.answer_page(doc.title, submission, student)
		evaluation = pages.assignment_evaluation(doc.title, submission, student)
		yield f"evaluation/{base}_{submission.name}.md", evaluation


def quiz_given(doc: Document, batch: str, errors: list[str]) -> Files:
	yield "instruction.md", pages.quiz_instruction(doc)


def quiz_handed_in(doc: Document, batch: str, students: dict, errors: list[str]) -> Files:
	"""Every attempt; the gradebook counts the best."""
	attempts: dict[str, int] = {}
	for attempt in _submissions("LMS Quiz Submission", "quiz", doc, batch, students):
		base, student = students[attempt.member]
		number = attempts[attempt.member] = attempts.get(attempt.member, 0) + 1
		about = (doc.title, attempt, student, str(number))
		name = f"{base}_{file_part(doc.name)}_attempt-{number}.md"
		yield name, pages.attempt_page(*about, marked=False)
		yield f"evaluation/{name}", pages.attempt_page(*about, marked=True)


def exercise_given(doc: Document, batch: str, errors: list[str]) -> Files:
	yield "instruction.md", pages.exercise_instruction(doc)
	if doc.starter_code:
		yield f"starter{_code_suffix(doc)}", doc.starter_code.encode()


def exercise_handed_in(doc: Document, batch: str, students: dict, errors: list[str]) -> Files:
	"""The code as it ran: what the runner puts before it is stored only when the learner changed it."""
	preamble = BOILERPLATE.get((doc.language or "").lower(), "")
	for submission in _submissions(f"{EXERCISE} Submission", "exercise", doc, batch, students):
		base, student = students[submission.member]
		code = ("" if submission.full_code else preamble) + (submission.code or "")
		name = f"{base}_{submission.name}"
		yield f"{name}{_code_suffix(doc)}", code.replace("\r\n", "\n").encode()
		yield f"evaluation/{name}.md", pages.exercise_evaluation(doc, submission, student)


def _code_suffix(doc: Document) -> str:
	return pages.CODE_SUFFIXES.get((doc.language or "").lower(), ".txt")


HANDED_IN = {
	"LMS Assignment": (assignment_given, assignment_handed_in),
	"LMS Quiz": (quiz_given, quiz_handed_in),
	EXERCISE: (exercise_given, exercise_handed_in),
}
