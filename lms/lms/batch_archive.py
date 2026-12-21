"""The archive a frozen batch leaves behind (spec-batch-gradebook.md §8.10).

One zip or .tar.zst, written straight to disk by ArchiveWriter: the batch's workbook
(Excel, built in the browser: the finalized gradebook's sheets, then the batch's record
from batch_record.py: people, enrollment, classes, attendance and analytics), and a
folder per assessment, named by its title. It holds what was handed in: every
assignment submission as the assignment download names it and a typed answer as
Markdown, every quiz attempt's questions and answers, each programming submission's
code exactly as it ran; instruction/, what learners were given (instructions,
reference files, rubric; an Assignment Kit's base and test kits; the groups CSV; a
quiz's questions with the answer key; an exercise's tests and starter code); and
evaluation/, a Markdown file per student and submission with its status, marks,
grader, rubric and comments, or the attempt's marks, or the test results.
"""

import base64
import os
import re
import shutil
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.core.utils import html2text
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import add_to_date, flt, format_datetime, get_url, now_datetime

from lms.lms.assignment_attachment import FORMATS
from lms.lms.code_runner import BOILERPLATE
from lms.lms.gradebook import (
	ARCHIVE_KEEP_HOURS,
	GRADING,
	_assessments,
	_students,
	archive_path,
	best_quiz_attempts,
)
from lms.lms.quiz_marks import format_marks
from lms.lms.submission_archive import ArchiveWriter, _file_part, _stored_source, assignment_entries
from lms.lms.utils import get_lms_route

CODE_EXTENSIONS = {"python": "py", "javascript": "js", "rust": "rs", "go": "go"}


def build_batch_archive(batch: str, fmt: str, workbook: str, user: str) -> None:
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
		_write(batch, partial, fmt, base64.b64decode(workbook), f"{_file_part(batch)}_frozen_{stamp.date()}/")
		os.replace(partial, final)
	except Exception as e:
		frappe.db.rollback()
		if os.path.exists(partial):
			os.remove(partial)
		frappe.log_error(title=f"Batch archive failed: {batch}")
		frappe.db.set_value(GRADING, batch, {"archive_status": "Failed", "archive_error": str(e)[:1000]})
		_notify(batch, user, _("The archive of batch {0} could not be built: {1}").format(batch, e))
		return
	expires = add_to_date(now_datetime(), hours=ARCHIVE_KEEP_HOURS)
	frappe.db.set_value(
		GRADING,
		batch,
		{
			"archive": name,
			"archive_status": "Ready",
			"archive_error": None,
			"archive_expires_on": expires,
		},
	)
	try:
		_email_ready(batch, user, name, expires)
	except Exception:
		frappe.log_error(title=f"Batch archive email failed: {batch}")  # the archive itself is ready
	_notify(batch, user, _("The archive of frozen batch {0} is ready to download.").format(batch))


def _email_ready(batch: str, user: str, archive: str, expires) -> None:
	"""Tell who froze the batch, or built its archive again, that it is ready: for how long,
	and the link that downloads it (gradebook.download_batch_archive)."""
	recipient = frappe.db.get_value("User", user, ["email", "full_name"], as_dict=True)
	if not recipient or not recipient.email:
		return
	title = frappe.db.get_value("LMS Batch", batch, "title") or batch
	size = os.path.getsize(archive_path(archive))
	frappe.sendmail(
		recipients=recipient.email,
		subject=_("Archive of {0} ready: download it within {1} hours").format(title, ARCHIVE_KEEP_HOURS),
		template="batch_archive_ready",
		args={
			"recipient_name": recipient.full_name or user,
			"batch_title": title,
			"archive": archive,
			"size": f"{size / (1 << 20):.1f} MB",
			"hours": ARCHIVE_KEEP_HOURS,
			"expires": format_datetime(expires, "EEE d MMM yyyy, h:mm a"),
			"download_url": get_url(
				"/api/method/lms.lms.gradebook.download_batch_archive?" + urlencode({"batch": batch})
			),
			"batch_url": get_url(get_lms_route(f"batches/{batch}#gradebook")),
		},
		reference_doctype="LMS Batch",
		reference_name=batch,
	)


def _notify(batch: str, user: str, subject: str) -> None:
	make_notification_logs(
		{"subject": subject, "type": "Alert", "document_type": "LMS Batch", "document_name": batch},
		[user],
	)
	frappe.db.commit()  # the outcome must stick even when the job's own transaction rolled back


TITLE_FIELD = {
	"LMS Assignment": "title",
	"LMS Quiz": "title",
	"LMS Programming Exercise": "title",
	"LMS External Assessment": "title",
}


def _folders(assessments: list) -> dict:
	"""assessment name -> its folder: its title, then its name where two titles meet."""
	titles = {
		row.assessment_name: frappe.db.get_value(
			row.assessment_type, row.assessment_name, TITLE_FIELD.get(row.assessment_type, "name")
		)
		or row.assessment_name
		for row in assessments
	}
	taken = {}
	for title in titles.values():
		taken[_file_part(title)] = taken.get(_file_part(title), 0) + 1
	return {
		name: _file_part(title) if taken[_file_part(title)] == 1 else _file_part(f"{title}_{name}")
		for name, title in titles.items()
	}


def _write(batch: str, path: str, fmt: str, workbook: bytes, root: str) -> None:
	"""The workbook, then a folder per assessment named by its title: what was handed in,
	and an evaluation/ folder with a Markdown file per student and submission."""
	members = list(_students(batch))
	users = {
		u.name: u
		for u in frappe.get_all(
			"User", {"name": ["in", members or [""]]}, ["name", "full_name", "username", "roll_number"]
		)
	}
	assessments = [row for row in _assessments(batch) if row.assessment_type in ARCHIVED]
	folders = _folders(assessments)
	assignments = []
	for row in assessments:
		if row.assessment_type != "LMS Assignment":
			continue
		doc = frappe.get_doc("LMS Assignment", row.assessment_name)
		submissions = frappe.get_all(
			"LMS Assignment Submission",
			{"assignment": doc.name, "member": ["in", members or [""]], "batch": batch},
			["name", "member", "assignment_attachment"],
			order_by="creation",
		)
		assignments.append((doc, submissions))
	_check_disk_space(path, assignments)

	errors = []
	with ArchiveWriter(path, fmt) as archive:
		archive.add_bytes(f"{root}{_file_part(batch)}.xlsx", workbook)
		for row in assessments:
			folder = f"{root}{folders[row.assessment_name]}/{INSTRUCTION}"
			for arcname, source in instruction_files(row.assessment_type, row.assessment_name, batch, errors):
				if isinstance(source, str):
					archive.add_file(folder + arcname, source)
				else:
					archive.add_bytes(folder + arcname, source)
		for doc, submissions in assignments:
			folder = f"{root}{folders[doc.name]}/"
			files = [sub for sub in submissions if sub.assignment_attachment]
			if doc.type in FORMATS:
				for arcname, source in assignment_entries(doc, files, users, errors):
					if isinstance(source, str):
						archive.add_file(folder + arcname, source)
					else:
						archive.add_bytes(folder + arcname, source)
			for arcname, text in assignment_files(doc, submissions, users):
				archive.add_bytes(folder + arcname, text.encode())
		for row in assessments:
			folder = f"{root}{folders[row.assessment_name]}/"
			if row.assessment_type == "LMS Quiz":
				files = quiz_files(row.assessment_name, members, users, batch)
			elif row.assessment_type == "LMS Programming Exercise":
				files = exercise_files(row.assessment_name, members, users, batch)
			else:
				continue
			for arcname, text in files:
				archive.add_bytes(folder + arcname, text.encode())
		if errors:
			archive.add_bytes(root + "_errors.txt", ("\n".join(errors) + "\n").encode())


ARCHIVED = ("LMS Assignment", "LMS Quiz", "LMS Programming Exercise")
EVALUATION = "evaluation/"
INSTRUCTION = "instruction/"


def instruction_files(doctype: str, name: str, batch: str, errors: list):
	"""(file name, disk path or bytes) for the instruction/ folder: what learners
	were given, the rubric, an Assignment Kit's base and test kits, the groups CSV; for a
	quiz its questions with the answer key; for an exercise its tests and starter code."""
	doc = frappe.get_doc(doctype, name)
	if doctype == "LMS Assignment":
		yield "instruction.md", assignment_instruction(doc).encode()
		from lms.lms.assignment_files import reference_files

		for ref in reference_files(doc):
			yield from _stored(
				f"reference/{_file_part(ref.get('file_name') or ref['file_url'].rsplit('/', 1)[-1])}",
				ref.get("file_url"),
				errors,
			)
		from lms.lms.rubric import active_rubric

		rubric = active_rubric(doc.name)
		if rubric:
			yield "rubric.md", rubric_markdown(rubric).encode()
		if doc.type == "Assignment Kit":
			for label, url in (("base_kit", doc.kit_source), ("test_kit", doc.test_kit)):
				if url:
					yield from _stored(label + _suffix(url), url, errors)
		if doc.group_work:
			from lms.lms.group_work import groups_csv

			yield "groups.csv", groups_csv(batch, doc.name).encode()
	elif doctype == "LMS Quiz":
		yield "instruction.md", quiz_instruction(doc).encode()
	elif doctype == "LMS Programming Exercise":
		yield "instruction.md", exercise_instruction(doc).encode()
		if doc.starter_code:
			yield (
				f"starter.{CODE_EXTENSIONS.get((doc.language or '').lower(), 'txt')}",
				doc.starter_code.encode(),
			)


def _suffix(url: str) -> str:
	tail = url.split("?", 1)[0].rsplit("/", 1)[-1]
	for ext in (".tar.gz", ".tar.zst"):
		if tail.endswith(ext):
			return ext
	return os.path.splitext(tail)[1]


def _stored(arcname: str, url: str | None, errors: list):
	source = _stored_source(url.split("?", 1)[0]) if url else None
	if source is None:
		errors.append(f"{INSTRUCTION}{arcname}: file not found ({url})")
		return
	yield arcname, source


def assignment_instruction(doc) -> str:
	lines = [f"# {doc.title or doc.name}", "", f"- Type: {doc.type}"]
	if doc.grade_assignment and flt(doc.max_marks) > 0:
		lines.append(
			f"- Maximum marks: {format_marks(doc.max_marks)}, passing {doc.passing_percentage or 0}%"
		)
	if doc.group_work:
		lines.append(
			f"- Group work: group marks {format_marks(doc.max_group_marks)}, "
			f"individual marks {format_marks(doc.max_individual_marks)}"
		)
	if doc.type == "Assignment Kit":
		lines.append(
			f"- Grading: {doc.grading_method or ''}; instruction file `{doc.kit_instruction_file or ''}`"
		)
	lines += ["", "## Instructions", "", _plain(doc.question)]
	if _plain(doc.answer):
		lines += ["", "## Model answer", "", _plain(doc.answer)]
	return "\n".join(lines) + "\n"


def rubric_markdown(rubric: dict) -> str:
	lines = ["# Rubric"]
	for n, criterion in enumerate(rubric["criteria"], 1):
		lines += ["", f"## {n}. {criterion.get('question') or ''}"]
		if criterion.get("description"):
			lines += ["", criterion["description"]]
		lines += ["", "| Level | Marks | Description |", "|---|---|---|"]
		for level in criterion["levels"]:
			cells = (level.get("label"), format_marks(level.get("marks")), level.get("description") or "")
			lines.append("| " + " | ".join(_cell(cell) for cell in cells) + " |")
	return "\n".join(lines) + "\n"


def quiz_instruction(doc) -> str:
	"""The quiz as set: its rules, then each question with its options, the answer key
	and the explanations."""
	from lms.lms.doctype.lms_question.lms_question import QUESTION_POSSIBILITY_FIELDS

	lines = [
		f"# {doc.title or doc.name}",
		"",
		f"- Questions: {len(doc.questions)}"
		+ (f", {doc.limit_questions_to} drawn per attempt" if doc.limit_questions_to else ""),
		f"- Total marks: {format_marks(doc.total_marks)}, passing {doc.passing_percentage or 0}%",
		f"- Attempts: {doc.max_attempts or 'unlimited'}",
	]
	if doc.duration:
		lines.append(f"- Duration: {doc.duration} minutes")
	if doc.enable_negative_marking:
		lines.append(f"- Negative marking: {format_marks(doc.marks_to_cut)} per wrong answer")
	for n, row in enumerate(doc.questions, 1):
		question = frappe.get_doc("LMS Question", row.question)
		lines += [
			"",
			f"## Question {n} ({question.type}), {format_marks(row.marks)} marks",
			"",
			_plain(question.question),
		]
		if question.type == "Choices":
			lines.append("")
			for i in range(1, 11):
				option = question.get(f"option_{i}")
				if not option:
					continue
				mark = "x" if question.get(f"is_correct_{i}") else " "
				lines.append(f"- [{mark}] {_plain(option)}")
				if _plain(question.get(f"explanation_{i}")):
					lines.append(f"  - Explanation: {_plain(question.get(f'explanation_{i}'))}")
		elif question.type == "User Input":
			accepted = [question.get(f) for f in QUESTION_POSSIBILITY_FIELDS if question.get(f)]
			lines += ["", "Accepted answers: " + ", ".join(accepted)]
		elif _plain(question.key_idea):
			lines += ["", "Key idea for grading: " + _plain(question.key_idea)]
	return "\n".join(lines) + "\n"


def exercise_instruction(doc) -> str:
	lines = [
		f"# {doc.title or doc.name}",
		"",
		f"- Language: {doc.language or ''}",
		f"- Maximum marks: {format_marks(doc.max_marks)}, passing {doc.passing_percentage or 0}%",
		"",
		"## Problem",
		"",
		_plain(doc.problem_statement),
		"",
		"## Test cases",
	]
	for i, case in enumerate(doc.test_cases, 1):
		lines += [
			"",
			f"### Test case {i}" + (" (hidden from learners)" if case.hidden else ""),
			"",
			"Input:",
			"",
			fence(case.input),
			"",
			"Expected:",
			"",
			fence(case.expected_output),
		]
	return "\n".join(lines) + "\n"


def assignment_files(doc, submissions: list, users: dict):
	"""(file name, Markdown): a typed answer beside the files, and each submission's evaluation."""
	for row in submissions:
		sub = frappe.get_doc("LMS Assignment Submission", row.name)
		base, student = _student(users, sub.member)
		if _plain(sub.answer):
			yield f"{base}_{_file_part(doc.name)}_answer.md", answer_markdown(doc, sub, student)
		yield f"{EVALUATION}{base}_{sub.name}.md", assignment_evaluation(doc, sub, student)


def answer_markdown(doc, sub, student: str) -> str:
	return (
		"\n".join(
			[
				f"# {doc.title or doc.name}",
				"",
				f"- Student: {student}",
				f"- Submitted: {format_datetime(sub.creation, 'yyyy-MM-dd HH:mm')}",
				"",
				"## Question",
				"",
				_plain(doc.question),
				"",
				"## Answer",
				"",
				_plain(sub.answer),
			]
		)
		+ "\n"
	)


def _rubric_lines(rows) -> list:
	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	if not rows:
		return []
	lines = ["", "## Rubric", "", "| Criterion | Level | Marks | Comment |", "|---|---|---|---|"]
	for row in rows:
		cells = (
			row.get("criterion_question") or row.get("criterion"),
			row.get("level_label") or row.get("level"),
			format_marks(row.get("marks")),
			row.get("comment") or "",
		)
		lines.append("| " + " | ".join(_cell(cell) for cell in cells) + " |")
	return lines


def _cell(text) -> str:
	return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


def assignment_evaluation(doc, sub, student: str) -> str:
	"""How the submission was graded: status, marks, who graded it and when, the rubric with
	its comments, the grader's comments, and for group work the group's marks."""
	lines = [
		f"# {doc.title or doc.name}: evaluation",
		"",
		f"- Student: {student}",
		f"- Submission: {sub.name}, submitted {format_datetime(sub.creation, 'yyyy-MM-dd HH:mm')}",
		f"- Status: {sub.status or 'Not Graded'}",
	]
	if flt(sub.max_marks or doc.max_marks) > 0:
		lines.append(
			f"- Marks: {format_marks(sub.obtained_marks)} / {format_marks(sub.max_marks or doc.max_marks)}"
		)
	if sub.evaluator or sub.evaluated_on:
		when = format_datetime(sub.evaluated_on, "yyyy-MM-dd HH:mm") if sub.evaluated_on else ""
		lines.append(f"- Graded by: {sub.evaluator_name or sub.evaluator or ''} {when}".rstrip())
	if sub.auto_status or sub.auto_score is not None and sub.auto_run:
		lines.append(f"- Automatic tests: {sub.auto_status or ''}, {format_marks(sub.auto_score)}")
		if sub.manual_marks is not None and sub.graded_by:
			lines.append(f"- Manual marks: {format_marks(sub.manual_marks)}")
	group = frappe.get_doc("LMS Assignment Group", sub.assignment_group) if sub.assignment_group else None
	if group:
		own = next((row for row in group.members if row.member == sub.member), None)
		lines += [
			f"- Group: {group.group_name}",
			f"- Group marks: {format_marks(group.group_marks)} / {format_marks(doc.max_group_marks)}",
		]
		if own:
			lines.append(
				f"- Individual marks: {format_marks(own.individual_marks)} / {format_marks(doc.max_individual_marks)}"
			)
			if own.contribution:
				lines.append(f"- Contribution: {own.contribution}")
	lines += _rubric_lines(sub.rubric_scores)
	if group:
		lines += [line for line in _rubric_lines(group.group_rubric_scores)]
	if _plain(sub.comments):
		lines += ["", "## Comments", "", _plain(sub.comments)]
	if group and _plain(group.group_comments):
		lines += ["", "## Group comments", "", _plain(group.group_comments)]
	if sub.auto_report:
		lines += [
			"",
			"## Automatic test report",
			"",
			fence(frappe.as_json(frappe.parse_json(sub.auto_report)), "json"),
		]
	return "\n".join(lines) + "\n"


def _check_disk_space(path: str, assignments: list) -> None:
	needed = 0
	for _doc, submissions in assignments:
		for sub in submissions:
			if not sub.assignment_attachment:
				continue  # a typed answer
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
			yield (
				f"{base}_{_file_part(quiz)}_attempt-{n}.md",
				quiz_answers(doc, title, student, n, len(names)),
			)
			text = quiz_markdown(doc, title, student, n, len(names), counted=name == best.get(member))
			yield f"{EVALUATION}{base}_{doc.name}.md", text


def quiz_answers(doc, title: str, student: str, n: int, total: int) -> str:
	"""The attempt's questions and answers, without marks (those are its evaluation)."""
	lines = [
		f"# {title}",
		"",
		f"- Student: {student}",
		f"- Submitted: {format_datetime(doc.creation, 'yyyy-MM-dd HH:mm')}",
		f"- Attempt: {n} of {total}",
	]
	for i, row in enumerate(doc.result, 1):
		lines += [
			"",
			f"## Question {i} ({row.question_type or 'Question'})",
			"",
			_plain(row.question),
			"",
			"**Answer:**",
			"",
			fence(_plain(row.answer) if row.question_type == "Open Ended" else row.answer),
		]
	return "\n".join(lines) + "\n"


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
		yield code_name, submitted_code(doc, ex.language)
		yield f"{EVALUATION}{base}_{doc.name}.md", exercise_markdown(doc, ex, student, hidden, code_name)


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
	lines += ["", "## Code", "", f"Submitted code: `../{code_name}`"]
	return "\n".join(lines) + "\n"
