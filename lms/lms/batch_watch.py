"""Students at risk, and the weekly batch report.

`risk_signs` is the one definition of a student at risk: the batch dashboard's
At risk filter and track, and the weekly email, all read it. A student is at
risk with any of four signs:
- missed work: an assessment whose window has closed with nothing submitted;
- low attendance: fewer than the batch's Minimum Attendance of its held classes;
- no recent activity: no lesson progress, quiz, assignment or exercise
  submission, or class joined for INACTIVE_AFTER_DAYS (left out once the
  student has finished the batch's courses, or before the batch and their
  enrollment are that old);
- falling scores: their last FALLING_RUN graded quizzes, assignments or
  programming exercises each lower than the one before, by FALLING_DROP
  percentage points in all.

Each week every instructor gets one email covering all their running batches
with Weekly Report on: for each batch, every student at risk, most signs first,
and the submissions not yet graded by assessment and grader. With Nudge Students
At Risk on, students with NUDGE_SIGNS signs or more also get a short, kind email.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime

from lms.lms.batch_assessment import ROW, batch_window, evaluators_of, full_names, own_window
from lms.lms.dashboard.common import INACTIVE_AFTER_DAYS
from lms.lms.result_release import ungraded_submissions

FALLING_RUN = 3
FALLING_DROP = 15
NUDGE_SIGNS = 2
TYPES = ("LMS Quiz", "LMS Assignment", "LMS Programming Exercise")
SUBMISSION = {
	"LMS Quiz": ("LMS Quiz Submission", "quiz"),
	"LMS Assignment": ("LMS Assignment Submission", "assignment"),
	"LMS Programming Exercise": ("LMS Programming Exercise Submission", "exercise"),
}
# Ties on the number of signs: the weightier sign first.
SEVERITY = {"missed": 4, "falling": 3, "attendance": 2, "inactive": 1}


# --- The signs ---------------------------------------------------------------


def learners(batch: str) -> list[str]:
	from lms.lms.student_view import batch_learners

	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	return frappe.qb.from_(enrollment).select(enrollment.member).where(batch_learners(batch)).run(pluck=True)


def _assessments(batch: str) -> list:
	rows = frappe.get_all(
		"LMS Assessment",
		{"parent": batch, "parenttype": "LMS Batch", "assessment_type": ["in", TYPES]},
		["assessment_type", "assessment_name"],
		order_by="idx",
	)
	for row in rows:
		row.batch = batch  # its submissions are read in this batch (submission_batch.py)
		row.title = (
			frappe.db.get_value(row.assessment_type, row.assessment_name, "title") or row.assessment_name
		)
		row.setting = frappe.db.get_value(
			ROW,
			{"batch": batch, "assessment_type": row.assessment_type, "assessment_name": row.assessment_name},
			["name", "schedule_start", "schedule_end"],
			as_dict=True,
		)
	settings = [row.setting.name for row in rows if row.setting]
	evaluators = evaluators_of(settings)
	for row in rows:
		row.evaluators = evaluators.get(row.setting.name, []) if row.setting else []
	return rows


def missed_work(assessments: list, members: list, now=None) -> dict:
	"""member -> titles of closed assessments they never submitted."""
	now = now or now_datetime()
	missed = {}
	for row in assessments:
		window = batch_window(row.setting, own_window(row.assessment_type, row.assessment_name))
		end = (window or {}).get("schedule_end")
		if not end or get_datetime(end) > now:
			continue
		doctype, field = SUBMISSION[row.assessment_type]
		done = set(
			frappe.get_all(
				doctype,
				{field: row.assessment_name, "member": ["in", members], "batch": row.batch},
				pluck="member",
			)
		)
		for member in members:
			if member not in done:
				missed.setdefault(member, []).append(row.title)
	return missed


def _attendance_and_activity(context, members: list) -> tuple[dict, dict]:
	"""member -> classes attended, and member -> last activity (the dashboard's own counts)."""
	from lms.lms.dashboard.batch import _batch_roster, _member_activity, _member_attendance

	roster = _batch_roster(context.name)
	attended, last_active = {}, {}
	if context.held:
		table = _member_attendance(context, roster)
		for row in frappe.qb.from_(table).select(table.member, table.attended).run(as_dict=True):
			attended[row.member] = cint(row.attended)
	table = _member_activity(context, roster)
	for row in frappe.qb.from_(table).select(table.member, table.last_active).run(as_dict=True):
		last_active[row.member] = row.last_active
	return attended, last_active


def _finished(context, members: list) -> set:
	"""Members who have finished every course in the batch."""
	if not context.course_names:
		return set()
	done = {}
	for row in frappe.get_all(
		"LMS Enrollment",
		{"course": ["in", context.course_names], "member": ["in", members]},
		["member", "progress"],
	):
		done[row.member] = done.get(row.member, 0) + (flt(row.progress) >= 100)
	return {m for m, n in done.items() if n >= len(context.course_names)}


def inactive_learners(context, members: list, last_active: dict) -> set:
	cutoff = get_datetime(add_days(context.now, -INACTIVE_AFTER_DAYS))
	if getdate(context.timeline["start_date"]) > getdate(cutoff):
		return set()
	enrolled_before = set(
		frappe.get_all(
			"LMS Batch Enrollment",
			{"batch": context.name, "member": ["in", members], "creation": ["<", cutoff]},
			pluck="member",
		)
	)
	finished = _finished(context, members)
	return {
		m
		for m in members
		if m in enrolled_before
		and m not in finished
		and (not last_active.get(m) or get_datetime(last_active[m]) < cutoff)
	}


def _unmarked_quiz_attempts(names: list) -> set:
	if not names:
		return set()
	return set(
		frappe.get_all(
			"LMS Quiz Result",
			{"parent": ["in", names], "parenttype": "LMS Quiz Submission", "question_type": "Open Ended"},
			pluck="parent",
			distinct=True,
		)
	)


def graded_scores(assessments: list, members: list) -> dict:
	"""member -> [(first submitted, percent)] per graded assessment. A quiz counts by
	its best marked attempt; an assignment or exercise by its graded marks, when it
	has a maximum."""
	scores = {}

	def add(member, assessment, at, percent):
		entry = scores.setdefault(member, {}).setdefault(assessment, [at, percent])
		entry[0] = min(entry[0], at)
		entry[1] = max(entry[1], percent)

	for row in assessments:
		doctype, field = SUBMISSION[row.assessment_type]
		key = (row.assessment_type, row.assessment_name)
		if row.assessment_type == "LMS Quiz":
			rows = frappe.get_all(
				doctype,
				{field: row.assessment_name, "member": ["in", members], "batch": row.batch},
				["name", "member", "percentage", "evaluated_on", "creation"],
			)
			unmarked = _unmarked_quiz_attempts([r.name for r in rows if not r.evaluated_on])
			for r in rows:
				if r.name not in unmarked:
					add(r.member, key, r.creation, flt(r.percentage))
			continue
		maximum = flt(frappe.db.get_value(row.assessment_type, row.assessment_name, "max_marks"))
		if not maximum:
			continue
		graded = ("Pass", "Fail") if row.assessment_type == "LMS Assignment" else ("Passed", "Failed")
		for r in frappe.get_all(
			doctype,
			{
				field: row.assessment_name,
				"member": ["in", members],
				"status": ["in", graded],
				"batch": row.batch,
			},
			["member", "obtained_marks", "creation"],
		):
			add(r.member, key, r.creation, flt(r.obtained_marks) * 100 / maximum)
	return {
		member: sorted((at, percent) for at, percent in by_assessment.values())
		for member, by_assessment in scores.items()
	}


def falling(scores: list) -> list | None:
	"""The last FALLING_RUN percentages, when each is lower than the one before and they drop
	FALLING_DROP points or more in all."""
	run = [percent for _at, percent in scores][-FALLING_RUN:]
	if (
		len(run) == FALLING_RUN
		and all(b < a for a, b in zip(run, run[1:], strict=False))
		and run[0] - run[-1] >= FALLING_DROP
	):
		return [round(p) for p in run]
	return None


def risk_signs(batch: str, context=None) -> dict:
	"""member -> their signs, for every learner at risk in the batch."""
	from lms.lms.dashboard.batch import _batch_dashboard_context

	context = context or _batch_dashboard_context(batch, check_access=False)
	members = learners(batch)
	if not members:
		return {}
	assessments = _assessments(batch)
	missed = missed_work(assessments, members, context.now)
	attended, last_active = _attendance_and_activity(context, members)
	inactive = inactive_learners(context, members, last_active)
	scores = graded_scores(assessments, members)
	held, minimum = len(context.held), cint(context.minimum_attendance)
	out = {}
	for member in members:
		signs = []
		if missed.get(member):
			signs.append({"kind": "missed", "items": missed[member]})
		if held and minimum and attended.get(member, 0) * 100 < minimum * held:
			signs.append({"kind": "attendance", "attended": attended.get(member, 0), "held": held})
		if member in inactive:
			signs.append(
				{"kind": "inactive", "days": INACTIVE_AFTER_DAYS, "last_active": last_active.get(member)}
			)
		run = falling(scores.get(member, []))
		if run:
			signs.append({"kind": "falling", "scores": run})
		if signs:
			out[member] = sorted(signs, key=lambda s: -SEVERITY[s["kind"]])
	return out


def severity(signs: list) -> tuple:
	"""Most signs first; then the weightier signs, then more missed work."""
	missed = next((len(s["items"]) for s in signs if s["kind"] == "missed"), 0)
	return (len(signs), sum(SEVERITY[s["kind"]] for s in signs), missed)


def describe(sign: dict) -> str:
	if sign["kind"] == "missed":
		return _("Missed {0}: {1}").format(len(sign["items"]), ", ".join(sign["items"]))
	if sign["kind"] == "attendance":
		return _("Attended {0} of {1} classes").format(sign["attended"], sign["held"])
	if sign["kind"] == "inactive":
		return _("No activity in {0} days").format(sign["days"])
	return _("Scores falling: {0}").format(" → ".join(f"{s}%" for s in sign["scores"]))


# --- The weekly report -------------------------------------------------------


def grading_backlog(batch: str, assessments: list | None = None) -> list[dict]:
	"""Ungraded submissions per assessment, with its evaluators: one team, never split."""
	members = learners(batch)
	out = []
	for row in assessments if assessments is not None else _assessments(batch):
		count = len(ungraded_submissions(row.assessment_type, row.assessment_name, members, batch))
		if not count:
			continue
		out.append(
			{
				"assessment": row.title,
				"type": row.assessment_type,
				"evaluators": row.evaluators,
				"evaluator_name": full_names(row.evaluators),
				"ungraded": count,
			}
		)
	return out


def batch_watch(batch: str) -> dict:
	"""The week's report for one batch: every student at risk, most severe first, and the grading backlog."""
	signs = risk_signs(batch)
	has_roll = frappe.get_meta("User").has_field("roll_number")
	students = []
	for member, member_signs in signs.items():
		user = frappe.db.get_value(
			"User", member, ["full_name", "roll_number"] if has_roll else ["full_name"], as_dict=True
		)
		students.append(
			{
				"member": member,
				"name": (user and user.full_name) or member,
				"roll_number": user.get("roll_number") if user else None,
				"signs": member_signs,
				"nudge": len(member_signs) >= NUDGE_SIGNS,
			}
		)
	students.sort(key=lambda s: (tuple(-x for x in severity(s["signs"])), s["name"]))
	return {"students": students, "backlog": grading_backlog(batch)}


def _graders(backlog: list) -> list[tuple[str, int]]:
	totals = {}
	for row in backlog:
		name = row["evaluator_name"] or _("No grader assigned")
		totals[name] = totals.get(name, 0) + row["ungraded"]
	return sorted(totals.items(), key=lambda t: -t[1])


def report_html(title: str, watch: dict) -> str:
	esc = frappe.utils.escape_html
	students = watch["students"]
	parts = [f"<p>{esc(_('This week in {0}.').format(title))}</p>"]
	parts.append(f"<h3>{esc(_('Students at risk ({0})').format(len(students)))}</h3>")
	if students:
		rows = "".join(
			"<tr><td>{}</td><td>{}</td><td>{}</td><td align='center'>{}</td></tr>".format(
				esc(s["name"]),
				esc(s["roll_number"] or ""),
				"<br>".join(esc(describe(sign)) for sign in s["signs"]),
				len(s["signs"]),
			)
			for s in students
		)
		parts.append(
			"<table cellpadding='4'><tr><th align='left'>{}</th><th align='left'>{}</th>"
			"<th align='left'>{}</th><th>{}</th></tr>{}</table>".format(
				_("Student"), _("Roll Number"), _("Signs"), _("Count"), rows
			)
		)
	else:
		parts.append(f"<p>{esc(_('Nobody this week.'))}</p>")

	parts.append(f"<h3>{esc(_('Waiting to be graded'))}</h3>")
	backlog = watch["backlog"]
	if backlog:
		graders = "; ".join(f"{esc(name)} ({count})" for name, count in _graders(backlog))
		parts.append(f"<p>{esc(_('Evaluators with submissions still to grade:'))} {graders}</p>")
		rows = "".join(
			"<tr><td>{}</td><td>{}</td><td align='right'>{}</td></tr>".format(
				esc(b["assessment"]), esc(b["evaluator_name"] or _("No grader assigned")), b["ungraded"]
			)
			for b in backlog
		)
		parts.append(
			"<table cellpadding='4'><tr><th align='left'>{}</th><th align='left'>{}</th>"
			"<th align='right'>{}</th></tr>{}</table>".format(
				_("Assessment"), _("Evaluators"), _("Ungraded"), rows
			)
		)
		parts.append(
			f"<p>{esc(_('Marks on these stay hidden from the batch until every submission is graded.'))}</p>"
		)
	else:
		parts.append(f"<p>{esc(_('Nothing: every submission is graded.'))}</p>")
	return "".join(parts)


def nudge_html(name: str, title: str, signs: list) -> str:
	esc = frappe.utils.escape_html
	points = "".join(f"<li>{esc(describe(sign))}</li>" for sign in signs)
	return (
		f"<p>{esc(_('Hi {0},').format(name))}</p>"
		f"<p>{esc(_('We are checking in on how {0} is going for you. A few things stood out this week:').format(title))}</p>"
		f"<ul>{points}</ul>"
		f"<p>{esc(_('If something is getting in the way, your instructors and teaching assistants are glad to help: reply to this email, ask in the batch discussion, or come to a class. A small step this week makes the next one easier.'))}</p>"
	)


def _instructors(batch: str) -> list[str]:
	return frappe.get_all(
		"Course Instructor", {"parent": batch, "parenttype": "LMS Batch"}, pluck="instructor"
	)


def running_batches(today=None) -> list:
	from lms.lms.submission_batch import frozen_batches

	today = getdate(today)
	frozen = frozen_batches()
	return [
		batch
		for batch in frappe.get_all(
			"LMS Batch",
			{"start_date": ["<=", today], "end_date": [">=", today], "weekly_report": 1},
			["name", "title", "nudge_students_at_risk"],
		)
		if batch.name not in frozen
	]


def send_weekly_reports() -> None:
	"""Weekly scheduler job: one report per instructor, covering all their running
	batches, and the nudges where turned on."""
	reports = {}
	for batch in running_batches():
		try:
			watch = batch_watch(batch.name)
			instructors = _instructors(batch.name)
			for instructor in instructors:
				reports.setdefault(instructor, []).append((batch, watch))
			if batch.nudge_students_at_risk:
				send_nudges(batch, watch, instructors)
		except Exception:
			frappe.log_error(title=f"Weekly batch report failed: {batch.name}")
	for instructor, batches in reports.items():
		try:
			send_instructor_report(instructor, batches)
		except Exception:
			frappe.log_error(title=f"Weekly batch report failed: {instructor}")


def instructor_report_html(batches: list) -> str:
	"""One section per batch, in title order, each as report_html shows it."""
	esc = frappe.utils.escape_html
	batches = sorted(batches, key=lambda b: b[0].title)
	parts = []
	if len(batches) > 1:
		parts.append(f"<p>{esc(_('This week in your {0} batches:').format(len(batches)))}</p><ul>")
		parts += [
			f"<li>{esc(b.title)}: {esc(_('{0} at risk, {1} to grade').format(len(w['students']), sum(r['ungraded'] for r in w['backlog'])))}</li>"
			for b, w in batches
		]
		parts.append("</ul>")
	for batch, watch in batches:
		parts.append(f"<h2>{esc(batch.title)}</h2>")
		parts.append(report_html(batch.title, watch))
	return "".join(parts)


def send_instructor_report(instructor: str, batches: list) -> None:
	if len(batches) == 1:
		subject = _("Weekly report: {0}").format(batches[0][0].title)
	else:
		subject = _("Weekly report: your {0} batches").format(len(batches))
	frappe.sendmail(
		recipients=[instructor],
		subject=subject,
		message=instructor_report_html(batches),
		reference_doctype="User",
		reference_name=instructor,
	)


def send_nudges(batch, watch: dict, instructors: list) -> None:
	for student in watch["students"]:
		if student["nudge"]:
			frappe.sendmail(
				recipients=[student["member"]],
				reply_to=instructors[0] if instructors else None,
				subject=_("Checking in: {0}").format(batch.title),
				message=nudge_html(student["name"], batch.title, student["signs"]),
				reference_doctype="LMS Batch",
				reference_name=batch.name,
			)


@frappe.whitelist(methods=["POST"])
def get_batch_watch(batch: str) -> dict:
	"""This week's report for the batch's staff, as the email would show it."""
	from lms.lms.dashboard.batch import _check_batch_dashboard_access

	_check_batch_dashboard_access(batch)
	return batch_watch(batch)
