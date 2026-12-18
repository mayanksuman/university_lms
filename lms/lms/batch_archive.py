"""The archive a frozen batch leaves behind (spec-batch-gradebook.md §8.10).

One zip or .tar.zst, written straight to disk by ArchiveWriter: the finalized
gradebook (ODS, built in the browser), every assignment submission as the assignment
download names it, every quiz attempt and every programming submission as plain
Markdown, and each programming submission's code exactly as it ran.
"""

import base64
import os
import re
import shutil

import frappe
from frappe import _
from frappe.core.utils import html2text
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import flt, format_datetime, now_datetime

from lms.lms.assignment_attachment import FORMATS
from lms.lms.code_runner import BOILERPLATE
from lms.lms.gradebook import GRADING, _assessments, _students, archive_path, best_quiz_attempts
from lms.lms.quiz_marks import format_marks
from lms.lms.submission_archive import ArchiveWriter, _file_part, _stored_source, assignment_entries

CODE_EXTENSIONS = {"python": "py", "javascript": "js", "rust": "rs", "go": "go"}


def build_batch_archive(batch: str, fmt: str, ods: str, user: str) -> None:
	stamp = now_datetime()
	name = f"{_file_part(batch)}_frozen_{stamp.strftime('%Y-%m-%d-%H%M')}." + (
		"zip" if fmt == "zip" else "tar.zst"
	)
	final = archive_path(name)
	partial = final + ".partial"
	os.makedirs(os.path.dirname(final), exist_ok=True)
	frappe.db.set_value(GRADING, batch, {"archive_status": "Building", "archive_error": None})
	frappe.db.commit()  # an hours-long job: the page shows "Building" meanwhile
	try:
		_write(batch, partial, fmt, base64.b64decode(ods), f"{_file_part(batch)}_frozen_{stamp.date()}/")
		os.replace(partial, final)
	except Exception as e:
		frappe.db.rollback()
		if os.path.exists(partial):
			os.remove(partial)
		frappe.log_error(title=f"Batch archive failed: {batch}")
		frappe.db.set_value(GRADING, batch, {"archive_status": "Failed", "archive_error": str(e)[:1000]})
		_notify(batch, user, _("The archive of batch {0} could not be built: {1}").format(batch, e))
		return
	frappe.db.set_value(
		GRADING,
		batch,
		{"archive": name, "archive_status": "Ready", "archive_error": None, "archive_downloaded_on": None},
	)
	_notify(batch, user, _("The archive of frozen batch {0} is ready to download.").format(batch))


def _notify(batch: str, user: str, subject: str) -> None:
	make_notification_logs(
		{"subject": subject, "type": "Alert", "document_type": "LMS Batch", "document_name": batch},
		[user],
	)
	frappe.db.commit()  # the outcome must stick even when the job's own transaction rolled back


def _write(batch: str, path: str, fmt: str, spreadsheet: bytes, root: str) -> None:
	members = list(_students(batch))
	users = {
		u.name: u
		for u in frappe.get_all(
			"User", {"name": ["in", members or [""]]}, ["name", "full_name", "username", "roll_number"]
		)
	}
	assessments = _assessments(batch)
	assignments = []
	for row in assessments:
		if row.assessment_type != "LMS Assignment":
			continue
		doc = frappe.get_doc("LMS Assignment", row.assessment_name)
		if doc.type not in FORMATS:
			continue
		submissions = frappe.get_all(
			"LMS Assignment Submission",
			{
				"assignment": doc.name,
				"member": ["in", members or [""]],
				"batch": batch,
				"assignment_attachment": ["is", "set"],
			},
			["member", "assignment_attachment"],
		)
		assignments.append((doc, submissions))
	_check_disk_space(path, assignments)

	errors = []
	with ArchiveWriter(path, fmt) as archive:
		archive.add_bytes(root + "gradebook.ods", spreadsheet)
		for doc, submissions in assignments:
			folder = f"{root}assignments/{_file_part(doc.name)}/"
			for arcname, source in assignment_entries(doc, submissions, users, errors):
				if isinstance(source, str):
					archive.add_file(folder + arcname, source)
				else:
					archive.add_bytes(folder + arcname, source)
		for row in assessments:
			if row.assessment_type == "LMS Quiz":
				for arcname, text in quiz_files(row.assessment_name, members, users, batch):
					archive.add_bytes(
						f"{root}quizzes/{_file_part(row.assessment_name)}/{arcname}", text.encode()
					)
			elif row.assessment_type == "LMS Programming Exercise":
				for arcname, text in exercise_files(row.assessment_name, members, users, batch):
					archive.add_bytes(
						f"{root}programming/{_file_part(row.assessment_name)}/{arcname}", text.encode()
					)
		if errors:
			archive.add_bytes(root + "_errors.txt", ("\n".join(errors) + "\n").encode())


def _check_disk_space(path: str, assignments: list) -> None:
	needed = 0
	for _doc, submissions in assignments:
		for sub in submissions:
			source = _stored_source(sub.assignment_attachment.split("?", 1)[0])
			needed += os.path.getsize(source) if isinstance(source, str) else len(source or b"")
	free = shutil.disk_usage(os.path.dirname(path)).free
	if free < needed * 1.1:
		gb = 1024**3
		frappe.throw(
			_("Not enough disk space: needs {0} GB, {1} GB free.").format(
				round(needed * 1.1 / gb, 2), round(free / gb, 2)
			)
		)


def _student(users: dict, member: str) -> tuple[str, str]:
	"""(base of the file name, the "Student:" line) for a member."""
	user = users.get(member)
	roll = (user and (user.roll_number or user.username)) or member
	name = (user and user.full_name) or roll
	return _file_part(roll), f"{name} (roll {roll})"


def fence(text: str | None, lang: str = "text") -> str:
	"""A fenced block one backtick longer than any backtick run in `text`, so nothing inside closes it."""
	text = text or ""
	ticks = "`" * max(3, max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
	return f"{ticks}{lang}\n{text.rstrip(chr(10))}\n{ticks}"


def _plain(html: str | None) -> str:
	html = re.sub(r"<img\b[^>]*>", "[image]", html or "", flags=re.I)
	return html2text(html, wrap=False).strip()


def quiz_files(quiz: str, members: list, users: dict, batch: str):
	"""(file name, Markdown) for every attempt of every member in `batch`, numbered in submission order."""
	title = frappe.db.get_value("LMS Quiz", quiz, "title") or quiz
	best = {member: row.name for member, row in best_quiz_attempts(quiz, members, batch).items()}
	attempts = frappe.get_all(
		"LMS Quiz Submission",
		{"quiz": quiz, "member": ["in", members or [""]], "batch": batch},
		["name", "member"],
		order_by="creation",
	)
	by_member = {}
	for row in attempts:
		by_member.setdefault(row.member, []).append(row.name)
	for member, names in by_member.items():
		base, student = _student(users, member)
		for n, name in enumerate(names, 1):
			doc = frappe.get_doc("LMS Quiz Submission", name)
			text = quiz_markdown(doc, title, student, n, len(names), counted=name == best.get(member))
			yield f"{base}_{_file_part(quiz)}_attempt-{n}.md", text


def quiz_markdown(doc, title: str, student: str, n: int, total: int, counted: bool) -> str:
	percent = flt(doc.score) / flt(doc.score_out_of) * 100 if flt(doc.score_out_of) else 0
	lines = [
		f"# {title}",
		"",
		f"- Student: {student}",
		f"- Submitted: {format_datetime(doc.creation, 'yyyy-MM-dd HH:mm')}",
		f"- Score: {format_marks(doc.score)} / {format_marks(doc.score_out_of)} ({round(percent, 2)}%)",
		f"- Attempt: {n} of {total}" + (", **counted** (best attempt)" if counted else ""),
	]
	open_ended = any(row.question_type == "Open Ended" for row in doc.result)
	if open_ended and doc.evaluated_on:
		lines.append(
			f"- Marked by: {doc.evaluator_name or doc.evaluator}, "
			f"{format_datetime(doc.evaluated_on, 'yyyy-MM-dd')} (open-ended answers)"
		)
	for i, row in enumerate(doc.result, 1):
		if row.question_type == "Open Ended":
			verdict = "Marked" if doc.evaluated_on else "NG"
		else:
			verdict = "Correct" if row.is_correct else "Incorrect"
		lines += [
			"",
			f"## Question {i} ({row.question_type or 'Question'}), "
			f"{format_marks(row.marks)} / {format_marks(row.marks_out_of)}, {verdict}",
			"",
			_plain(row.question),
			"",
			"**Answer:**",
			"",
			fence(_plain(row.answer) if row.question_type == "Open Ended" else row.answer),
		]
	return "\n".join(lines) + "\n"


def exercise_files(exercise: str, members: list, users: dict, batch: str):
	"""(file name, text): the results as Markdown and the code exactly as it ran, per submission."""
	ex = frappe.get_doc("LMS Programming Exercise", exercise)
	ext = CODE_EXTENSIONS.get((ex.language or "").lower(), "txt")
	hidden = [bool(row.hidden) for row in ex.test_cases]
	for name in frappe.get_all(
		"LMS Programming Exercise Submission",
		{"exercise": exercise, "member": ["in", members or [""]], "batch": batch},
		pluck="name",
		order_by="creation",
	):
		doc = frappe.get_doc("LMS Programming Exercise Submission", name)
		base, student = _student(users, doc.member)
		code_name = f"{base}_{_file_part(exercise)}.{ext}"
		yield f"{base}_{_file_part(exercise)}.md", exercise_markdown(doc, ex, student, hidden, code_name)
		yield code_name, submitted_code(doc, ex.language)


def submitted_code(doc, language: str | None) -> str:
	"""The code as it ran: code_to_store drops the language's preamble unless full_code says it was kept."""
	code = doc.code or ""
	if not doc.full_code:
		code = BOILERPLATE.get((language or "").lower(), "") + code
	return code.replace("\r\n", "\n")


def exercise_markdown(doc, ex, student: str, hidden: list, code_name: str) -> str:
	cases = doc.test_cases
	passed = sum(1 for row in cases if row.status == "Passed")
	max_marks = flt(ex.max_marks)
	if max_marks > 0 and cases:
		marks = (
			f"{format_marks(doc.obtained_marks)} / {format_marks(max_marks)} "
			f"({passed} of {len(cases)} test cases passed, each worth {format_marks(max_marks / len(cases))})"
		)
	else:
		marks = f"Pass/Fail only ({passed} of {len(cases)} test cases passed)"
	lines = [
		f"# Exercise: {ex.title or ex.name}",
		"",
		f"- Student: {student}",
		f"- Language: {ex.language or ''}",
		f"- Status: {doc.status or 'Not graded'}",
		f"- Marks: {marks}",
		"",
		"## Test cases",
	]
	for i, row in enumerate(cases, 1):
		label = " (hidden)" if i <= len(hidden) and hidden[i - 1] else ""
		lines += [
			"",
			f"### Test case {i}{label}, {row.status or 'Failed'}",
			"",
			"Input:",
			"",
			fence(row.input),
			"",
			"Expected:",
			"",
			fence(row.expected_output),
			"",
			"Output:",
			"",
			fence(row.output),
		]
	lines += ["", "## Code", "", f"Submitted code: `{code_name}` (in this folder)"]
	return "\n".join(lines) + "\n"
