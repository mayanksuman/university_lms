"""Fork: the Markdown pages in a frozen batch's archive (lms/lms/batch_archive.py): what learners
were given, what they answered, and how each submission was graded."""

import re

import frappe
from frappe import _
from frappe.core.utils import html2text
from frappe.model.document import Document
from frappe.utils import flt, format_datetime

from lms.lms.quizzes.marks import format_marks

CODE_SUFFIXES = {"python": ".py", "javascript": ".js", "rust": ".rs", "go": ".go"}


def page(title: str, facts: dict[str, object], *sections: tuple[str, str]) -> bytes:
	"""A heading, a list of facts, then the sections as (heading, text). Empty ones are left out."""
	blocks = [f"# {title}"]
	if known := [f"- {label}: {value}" for label, value in facts.items() if value not in (None, "")]:
		blocks.append("\n".join(known))
	blocks += [f"## {heading}\n\n{text}" for heading, text in sections if text]
	return ("\n\n".join(blocks) + "\n").encode()


def plain(html: str | None) -> str:
	return html2text(re.sub(r"<img\b[^>]*>", "[image]", html or "", flags=re.I), wrap=False).strip()


def fence(text: str | None) -> str:
	"""A code block no run of backticks inside `text` can close."""
	text = (text or "").rstrip("\n")
	ticks = "`" * max([3, *(len(run) + 1 for run in re.findall("`+", text))])
	return f"{ticks}text\n{text}\n{ticks}"


def table(header: list[str], rows: list[list[object]]) -> str:
	def line(cells: list) -> str:
		return "| " + " | ".join(str(c or "").replace("|", "\\|").replace("\n", " ") for c in cells) + " |"

	return "\n".join([line(header), "|---" * len(header) + "|", *map(line, rows)]) if rows else ""


def time_of(value: object) -> str:
	return format_datetime(value, "yyyy-MM-dd HH:mm") if value else ""


def out_of(marks: float | None, maximum: float | None) -> str:
	return f"{format_marks(marks)} / {format_marks(maximum)}" if flt(maximum) else ""


# --- What learners were given ------------------------------------------------------


def assignment_instruction(doc: Document) -> bytes:
	group = doc.group_work
	return page(
		doc.title,
		{
			_("Type"): doc.type,
			_("Maximum marks"): format_marks(doc.max_marks) if flt(doc.max_marks) else "",
			_("Passing percentage"): doc.passing_percentage,
			_("Group marks"): format_marks(doc.max_group_marks) if group else "",
			_("Individual marks"): format_marks(doc.max_individual_marks) if group else "",
			_("Grading"): doc.grading_method if doc.type == "Assignment Kit" else "",
		},
		(_("Instructions"), plain(doc.question)),
		(_("Model answer"), plain(doc.answer)),
	)


def rubric_page(rubric: dict) -> bytes:
	header = [_("Level"), _("Marks"), _("Description")]
	return page(
		_("Rubric"),
		{},
		*(
			(
				f"{number}. {criterion['question']}",
				"\n\n".join(
					filter(
						None,
						[
							criterion["description"],
							table(
								header,
								[
									[level["label"], format_marks(level["marks"]), level["description"]]
									for level in criterion["levels"]
								],
							),
						],
					)
				),
			)
			for number, criterion in enumerate(rubric["criteria"], 1)
		),
	)


def quiz_instruction(doc: Document) -> bytes:
	"""The quiz's rules, then each question with its answer key."""
	questions = [(row, frappe.get_doc("LMS Question", row.question)) for row in doc.questions]
	return page(
		doc.title,
		{
			_("Questions"): len(doc.questions),
			_("Questions drawn per attempt"): doc.limit_questions_to or "",
			_("Total marks"): format_marks(doc.total_marks),
			_("Passing percentage"): doc.passing_percentage,
			_("Attempts"): doc.max_attempts or _("unlimited"),
			_("Duration in minutes"): doc.duration or "",
			_("Marks cut per wrong answer"): format_marks(doc.marks_to_cut)
			if doc.enable_negative_marking
			else "",
		},
		*(
			(
				_("Question {0} ({1}), {2} marks").format(number, question.type, format_marks(row.marks)),
				f"{plain(question.question)}\n\n{_answer_key(question)}",
			)
			for number, (row, question) in enumerate(questions, 1)
		),
	)


def _answer_key(question: Document) -> str:
	if question.type == "Choices":
		lines = []
		for i in range(1, 11):
			if option := question.get(f"option_{i}"):
				lines.append(f"- [{'x' if question.get(f'is_correct_{i}') else ' '}] {plain(option)}")
				if why := plain(question.get(f"explanation_{i}")):
					lines.append("  - " + _("Explanation: {0}").format(why))
		return "\n".join(lines)
	if question.type == "User Input":
		accepted = [question.get(f"possibility_{i}") for i in range(1, 11)]
		return _("Accepted answers: {0}").format(", ".join(filter(None, accepted)))
	return _("Key idea: {0}").format(plain(question.key_idea)) if question.key_idea else ""


def exercise_instruction(doc: Document) -> bytes:
	return page(
		doc.title,
		{
			_("Language"): doc.language,
			_("Maximum marks"): format_marks(doc.max_marks) if flt(doc.max_marks) else "",
			_("Passing percentage"): doc.passing_percentage,
		},
		(_("Problem"), plain(doc.problem_statement)),
		*(
			(
				_("Test case {0} (hidden from learners)" if case.hidden else "Test case {0}").format(
					case.idx
				),
				_case({_("Input"): case.input, _("Expected"): case.expected_output}),
			)
			for case in doc.test_cases
		),
	)


def _case(parts: dict[str, str | None]) -> str:
	return "\n\n".join(f"{label}:\n\n{fence(text)}" for label, text in parts.items())


# --- What they handed in, and how it was graded ------------------------------------


def answer_page(title: str, submission: Document, student: str) -> bytes:
	"""A typed answer."""
	return page(
		title,
		{_("Student"): student, _("Submitted"): time_of(submission.creation)},
		(_("Answer"), plain(submission.answer)),
	)


def assignment_evaluation(title: str, submission: Document, student: str) -> bytes:
	"""Status, marks and who gave them, the rubric and the comments; for group work the group's too."""
	facts = {
		_("Student"): student,
		_("Submission"): submission.name,
		_("Submitted"): time_of(submission.creation),
		_("Status"): submission.status,
		_("Marks"): out_of(submission.obtained_marks, submission.max_marks),
		_("Graded by"): f"{submission.evaluator_name or ''} {time_of(submission.evaluated_on)}".strip(),
		_("Automatic tests"): submission.auto_status,
	}
	if submission.auto_status:
		facts[_("Marks from the tests")] = format_marks(submission.auto_score)
	group, group_sections = _group_part(submission)
	return page(
		title,
		facts | group,
		(_("Rubric"), _rubric_scores(submission.rubric_scores)),
		(_("Comments"), plain(submission.comments)),
		*group_sections,
		(_("Automatic test report"), fence(submission.auto_report) if submission.auto_report else ""),
	)


def _group_part(submission: Document) -> tuple[dict, list[tuple[str, str]]]:
	if not submission.assignment_group:
		return {}, []
	group = frappe.get_doc("LMS Assignment Group", submission.assignment_group)
	own = next((row for row in group.members if row.member == submission.member), frappe._dict())
	facts = {
		_("Group"): group.group_name,
		_("Group marks"): format_marks(group.group_marks),
		_("Individual marks"): format_marks(own.individual_marks),
		_("Contribution"): " ".join((own.contribution or "").split()),
	}
	return facts, [
		(_("Group rubric"), _rubric_scores(group.group_rubric_scores)),
		(_("Group comments"), plain(group.group_comments)),
	]


def _rubric_scores(scores: str | None) -> str:
	return table(
		[_("Criterion"), _("Level"), _("Marks"), _("Comment")],
		[
			[row["criterion_question"], row["level_label"], format_marks(row["marks"]), row.get("comment")]
			for row in frappe.parse_json(scores or "[]")
		],
	)


def attempt_page(title: str, attempt: Document, student: str, number: str, *, marked: bool) -> bytes:
	"""A quiz attempt's questions and answers; `marked`: with its marks, which are its evaluation."""
	facts = {_("Student"): student, _("Submitted"): time_of(attempt.creation), _("Attempt"): number}
	if marked:
		facts[_("Score")] = out_of(attempt.score, attempt.score_out_of)
		facts[_("Marked by")] = attempt.evaluator_name
	sections = []
	for row in attempt.result:
		heading = _("Question {0} ({1})").format(row.idx, row.question_type)
		if marked:
			heading += f", {format_marks(row.marks)} / {format_marks(row.marks_out_of)}"
			if row.question_type != "Open Ended":
				heading += ", " + (_("Correct") if row.is_correct else _("Incorrect"))
		answer = plain(row.answer) if row.question_type == "Open Ended" else row.answer
		sections.append((heading, f"{plain(row.question)}\n\n{_('Answer')}:\n\n{fence(answer)}"))
	return page(title, facts, *sections)


def exercise_evaluation(exercise: Document, submission: Document, student: str) -> bytes:
	return page(
		exercise.title,
		{
			_("Student"): student,
			_("Submitted"): time_of(submission.creation),
			_("Status"): submission.status,
			_("Marks"): out_of(submission.obtained_marks, exercise.max_marks) or _("Pass/Fail only"),
		},
		*(
			(
				_("Test case {0}, {1}").format(row.idx, row.status),
				_case(
					{
						_("Input"): row.input,
						_("Expected"): row.expected_output,
						_("Output"): row.output,
					}
				),
			)
			for row in submission.test_cases
		),
	)
