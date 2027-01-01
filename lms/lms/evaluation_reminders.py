"""Fork: reminds a batch's evaluators to mark an assessment once its submissions close.

	1		close + 6 h		the evaluators; the deadline D is this moment + 7 days
	2		D - 1 day		the evaluators
	3, 4…	D + 3 days, then every 3 days	the evaluators and the batch's instructors

In the app, and by one email a run to each person with everything due for them. Reminders stop
for good at the first check that finds nothing to mark, and only a running batch is reminded.
The state is on LMS Batch Assessment Setting."""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import format_datetime, get_datetime, get_url, now_datetime

from lms.lms.access.assessment_placements import running_batches
from lms.lms.batch_assessment import ASSIGNMENT, QUIZ, SETTING, evaluators_of, window_in
from lms.lms.utils import get_lms_route

FIRST_DELAY = timedelta(hours=6)
GRADING_TIME = timedelta(days=7)
LAST_CALL = timedelta(days=1)
OVERDUE_EVERY = timedelta(days=3)
FIRST_OVERDUE = 3
# The daily job starts a little earlier some days; without this a reminder would slip a day.
RUN_SLACK = timedelta(minutes=30)

# Per assessment type: its submissions, the field naming it, what is still unmarked, and the
# pages of one submission and of all of them.
PENDING = {
	ASSIGNMENT: (
		"LMS Assignment Submission",
		"assignment",
		{"status": "Not Graded"},
		"assignment-submission/{assessment}/{submission}",
		"assignments/submissions?assignment={assessment}",
	),
	QUIZ: (
		"LMS Quiz Submission",
		"quiz",
		{"evaluator": ["is", "not set"]},
		"quiz-submission/{submission}",
		"quiz-submissions/{assessment}",
	),
}


def send_evaluation_reminders(now: datetime | None = None) -> None:
	"""Daily. One assessment failing leaves the others."""
	now = now or now_datetime()
	inbox: dict[str, list[frappe._dict]] = {}
	for row in _closed(now):
		frappe.db.savepoint("evaluation_reminder")
		try:
			reminder = _remind(row, now)
		except Exception:
			frappe.db.rollback(save_point="evaluation_reminder")
			frappe.log_error(title=f"Could not remind about {row.assessment_name} in batch {row.batch}")
			continue
		for user in reminder.recipients if reminder else []:
			inbox.setdefault(user, []).append(reminder)
	for user, reminders in inbox.items():
		try:
			_send_mail(user, reminders)
		except Exception:
			frappe.log_error(title="Could not email an evaluation reminder")


def _closed(now: datetime) -> list[frappe._dict]:
	"""Unfinished settings of running batches with evaluators and a close that has passed."""
	rows = frappe.get_all(
		SETTING,
		{"finished": 0, "assessment_type": ["in", list(PENDING)]},
		[
			*("name", "batch", "assessment_type", "assessment_name", "schedule_start", "schedule_end"),
			*("deadline", "reminders_sent", "first_sent_on"),
		],
	)
	running = running_on({row.batch for row in rows}, now)
	evaluators = evaluators_of([row.name for row in rows])
	closed = []
	for row in rows:
		row.evaluators = evaluators.get(row.name)
		if not row.evaluators or row.batch not in running:
			continue
		end = window_in(row, row.assessment_type, row.assessment_name).get("schedule_end")
		if (
			end
			and get_datetime(end) <= now
			and row.batch in running_batches(row.assessment_type, row.assessment_name)
		):
			row.closed_on = get_datetime(end)
			closed.append(row)
	return closed


def running_on(batches: set[str], now: datetime) -> set[str]:
	today = now.date()
	return set(
		frappe.get_all(
			"LMS Batch",
			{
				"name": ["in", list(batches)],
				"start_date": ["<=", today],
				"end_date": [">=", today],
				"frozen": 0,
			},
			pluck="name",
		)
	)


def next_due(sent: int, closed_on: datetime, deadline: datetime | None) -> datetime:
	if not sent:
		return closed_on + FIRST_DELAY
	if sent == 1:
		return deadline - LAST_CALL
	return deadline + OVERDUE_EVERY * (sent - 1)


def _remind(row: frappe._dict, now: datetime) -> frappe._dict | None:
	sent = row.reminders_sent or 0
	is_due = now >= next_due(sent, row.closed_on, row.deadline) - RUN_SLACK
	if not sent and not is_due:
		return None
	doctype, field, unmarked, *_routes = PENDING[row.assessment_type]
	submissions = frappe.get_all(
		doctype,
		{field: row.assessment_name, "batch": row.batch, **unmarked},
		["name", "member_name"],
		order_by="creation asc",
	)
	if not submissions:
		frappe.db.set_value(SETTING, row.name, "finished", 1)
		return None
	if not is_due:
		return None

	number = sent + 1
	deadline = row.deadline or now + GRADING_TIME
	first_sent_on = row.first_sent_on or now
	recipients = list(row.evaluators)
	if number >= FIRST_OVERDUE:
		recipients += instructors_of(row.batch)
	reminder = _content(row, submissions, number, deadline, first_sent_on)
	reminder.recipients = frappe.get_all(
		"User", {"name": ["in", recipients], "enabled": 1}, pluck="name", order_by="name"
	)
	make_notification_logs(
		frappe._dict(
			subject=reminder.subject,
			email_content=reminder.message,
			document_type=row.assessment_type,
			document_name=row.assessment_name,
			type="Alert",
			link=reminder.list_route,
		),
		reminder.recipients,
	)
	frappe.db.set_value(
		SETTING,
		row.name,
		{
			"deadline": deadline,
			"reminders_sent": number,
			"first_sent_on": first_sent_on,
			"last_sent_on": now,
		},
	)
	return reminder


def instructors_of(batch: str) -> list[str]:
	return frappe.get_all(
		"Course Instructor", {"parenttype": "LMS Batch", "parent": batch}, pluck="instructor", order_by="idx"
	)


def _content(
	row: frappe._dict, submissions: list, number: int, deadline: datetime, first_sent_on: datetime
) -> frappe._dict:
	title = _("{0} in {1}").format(
		frappe.db.get_value(row.assessment_type, row.assessment_name, "title"),
		frappe.db.get_value("LMS Batch", row.batch, "title"),
	)
	due = format_datetime(deadline)
	if number == 1:
		message = _("Submissions for {0} are closed. Please grade them by {1}.")
	elif number < FIRST_OVERDUE:
		message = _("One day left to grade the submissions for {0}: the deadline is {1}.")
	else:
		message = _("The deadline to grade the submissions for {0} passed on {1}.")
	*_query, submission_route, list_route = PENDING[row.assessment_type]
	list_route = get_lms_route(list_route.format(assessment=row.assessment_name))
	for submission in submissions:
		route = submission_route.format(assessment=row.assessment_name, submission=submission.name)
		submission.url = get_url(get_lms_route(route))
	return frappe._dict(
		batch=row.batch,
		title=title,
		subject=_("{0} submissions of {1} still to grade: reminder {2}").format(
			len(submissions), title, number
		),
		message=message.format(title, due),
		earlier=_("This is reminder {0}. The first was sent on {1}.").format(
			number, format_datetime(first_sent_on)
		)
		if number > 1
		else "",
		submissions=submissions,
		list_route=list_route,
		list_url=get_url(list_route),
	)


def _send_mail(user: str, reminders: list[frappe._dict]) -> None:
	"""Replies go to the batches' instructors, who run them."""
	instructors = {instructor for reminder in reminders for instructor in instructors_of(reminder.batch)}
	reply_to = frappe.get_all(
		"User", {"name": ["in", list(instructors)], "enabled": 1}, pluck="email", order_by="email"
	)
	recipient = frappe.db.get_value("User", user, ["email", "full_name"], as_dict=True)
	subject = reminders[0].subject
	if len(reminders) > 1:
		subject = _("{0} submissions of {1} assessments still to grade").format(
			sum(len(reminder.submissions) for reminder in reminders), len(reminders)
		)
	frappe.sendmail(
		recipients=recipient.email,
		reply_to=", ".join(reply_to) or None,
		subject=subject,
		template="evaluation_reminder",
		args={"recipient_name": recipient.full_name, "reminders": reminders},
		header=[_("Evaluation Reminder"), "orange"],
	)
