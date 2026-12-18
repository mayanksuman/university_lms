"""Evaluation reminders for an assessment's evaluators in a batch (spec-evaluation-reminders.md).

Assignments and Open Ended quizzes, the assessments a person marks. When one's
submissions close in a batch (T: the batch's `schedule_end`, or the assessment's own
when the batch sets no times), the batch's evaluators for it, every one of them, are
reminded to mark what its learners' submissions still need (PENDING):

	1		T + 6 h			the evaluator; it fixes the deadline D = its send time + 7 days
	2		D - 1 day		the evaluator
	3		D + 3 days		the evaluator and the batch's instructors
	4, 5…	every 3 days	the evaluator and the batch's instructors

Each goes as an in-app notification and by email. The email is a digest: a run sends
each evaluator one email with every reminder due for them in it, whatever the batch;
evaluators due the same reminders share one. When any of those is reminder 3 or later,
the instructors of those reminders' batches, all of them, get the same email. Reminders stop for good the
first time a check finds nothing ungraded. Only an active batch (started, not past
its end date, not frozen) is reminded about. The job runs daily (at midnight), so a reminder
goes out at the first run after it is due, and each evaluator gets one email a day. Settings and state live in `LMS Batch Assessment Setting`,
one row per assessment in a batch (lms.lms.batch_assessment); this job writes only
the state.
"""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import format_datetime, get_datetime, get_url, now_datetime

from lms.lms.batch_assessment import (
	ASSIGNMENT,
	QUIZ,
	ROW,
	batch_window,
	batches_using,
	evaluators_of,
	own_window,
)
from lms.lms.people import EDITOR
from lms.lms.utils import get_lms_route

FIRST_DELAY = timedelta(hours=6)
GRADING_TIME = timedelta(days=7)
LAST_CALL = timedelta(days=1)
OVERDUE_EVERY = timedelta(days=3)
# The daily job starts at a slightly different moment each day, while due times keep the
# first run's to the microsecond (the deadline is that run + GRADING_TIME): a run this
# close before a due time counts as reaching it, or the reminder would slip a day.
RUN_SLACK = timedelta(minutes=30)
# From this reminder on, the instructors get it too.
FIRST_OVERDUE = 3

# Per marked assessment type: its submissions, the field naming it, what still needs
# marking, and the routes to a submission and to the list. A quiz submission is
# unmarked until someone changes a mark (lms.lms.quiz_evaluation stamps `evaluator`).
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


def next_due(sent: int, closes: datetime, deadline: datetime | None) -> datetime:
	"""When reminder `sent + 1` is due, given how many were sent and the deadline."""
	if sent == 0:
		return closes + FIRST_DELAY
	if sent == 1:
		return deadline - LAST_CALL
	# Reminder 3 at D + 3 days, then every 3 days: reminder k at D + 3 (k - 2) days.
	return deadline + OVERDUE_EVERY * (sent - 1)


def send_evaluation_reminders(now: datetime | None = None) -> None:
	"""The daily job: send every reminder that is due."""
	now = now or now_datetime()
	due = []
	for row in _candidates(now):
		frappe.db.savepoint("evaluation_reminder")
		try:
			item = _remind(row, now)
		except Exception:
			frappe.db.rollback(save_point="evaluation_reminder")
			frappe.log_error(
				title=_("Evaluation reminder failed for {0} in {1}").format(row.assessment_name, row.batch)
			)
			continue
		if item:
			due.append(item)
	for evaluators, items in _digests(due):
		try:
			_send_digest(evaluators, items)
		except Exception:
			frappe.log_error(title=_("Evaluation reminder digest failed for {0}").format(", ".join(evaluators)))


def _digests(due: list) -> list:
	"""(evaluators, items): each evaluator's due items, evaluators with the same items together."""
	mine = {}
	for index, item in enumerate(due):
		for evaluator in item.row.evaluators:
			mine.setdefault(evaluator, []).append(index)
	groups = {}
	for evaluator, indexes in mine.items():
		groups.setdefault(tuple(indexes), []).append(evaluator)
	return [(evaluators, [due[i] for i in indexes]) for indexes, evaluators in groups.items()]


def _candidates(now: datetime) -> list:
	"""Batch assessments with evaluators whose submissions have closed, not finished.
	Each carries `closes`, the close time in force, and its `evaluators`."""
	rows = frappe.get_all(
		ROW,
		filters=[
			["finished", "=", 0],
			["assessment_type", "in", list(PENDING)],
		],
		fields=[
			"name",
			"batch",
			"assessment_type",
			"assessment_name",
			"schedule_start",
			"schedule_end",
			"deadline",
			"reminders_sent",
			"first_sent_on",
		],
	)
	active = active_batches({row.batch for row in rows}, now)
	rows = [row for row in rows if row.batch in active]
	evaluators = evaluators_of([row.name for row in rows])
	closing = []
	for row in rows:
		row.evaluators = evaluators.get(row.name)
		if not row.evaluators:
			continue
		window = batch_window(row, own_window(row.assessment_type, row.assessment_name))
		if window and window.schedule_end and get_datetime(window.schedule_end) <= now:
			closing.append(row.update(closes=get_datetime(window.schedule_end)))
	return closing


def active_batches(batches, now: datetime) -> set[str]:
	"""Those of `batches` that have started, are not past their end date and are not frozen."""
	from lms.lms.submission_batch import frozen_batches

	if not batches:
		return set()
	today = get_datetime(now).date()
	return set(
		frappe.get_all(
			"LMS Batch",
			{"name": ["in", list(batches)], "start_date": ["<=", today], "end_date": [">=", today]},
			pluck="name",
		)
	) - frozen_batches()


def _reached(now: datetime, due: datetime) -> bool:
	return now >= due - RUN_SLACK


def _remind(row, now: datetime) -> None:
	if row.batch not in batches_using(row.assessment_type, row.assessment_name):
		return  # the batch dropped the assessment
	sent = row.reminders_sent or 0
	deadline = get_datetime(row.deadline) if row.deadline else None
	due = next_due(sent, row.closes, deadline)
	# Before the first reminder nothing is checked. From then on every run checks,
	# so reminders stop the first time nothing is ungraded, between reminders too.
	if not sent and not _reached(now, due):
		return

	members = frappe.get_all("LMS Batch Enrollment", {"batch": row.batch}, pluck="member")
	doctype, field, pending = PENDING[row.assessment_type][:3]
	ungraded = frappe.get_all(
		doctype,
		filters={
			field: row.assessment_name,
			"member": ["in", members or [""]],
			"batch": row.batch,
			**pending,
		},
		fields=["name", "member", "member_name"],
		order_by="creation asc",
	)
	if not ungraded:
		frappe.db.set_value(ROW, row.name, "finished", 1)
		return
	if not _reached(now, due):
		return

	if not sent:
		deadline = now + GRADING_TIME
	number = sent + 1
	first_sent_on = get_datetime(row.first_sent_on) if row.first_sent_on else now
	instructors = []
	if number >= FIRST_OVERDUE:
		instructors = frappe.get_all(
			"Course Instructor", {"parenttype": "LMS Batch", "parent": row.batch}, pluck="instructor"
		)
	item = _content(row, ungraded, number, deadline, first_sent_on)
	item.instructors = instructors
	# all its evaluators: how they share it is theirs
	_notify(item, _enabled_users(list(row.evaluators) + instructors))
	frappe.db.set_value(
		ROW,
		row.name,
		{
			"deadline": deadline,
			"reminders_sent": number,
			"first_sent_on": first_sent_on,
			"last_sent_on": now,
		},
	)
	return item


def _enabled_users(users: list[str]) -> list:
	"""Each enabled user once, in order, with their email and name. Guest is never one."""
	users = list(dict.fromkeys(user for user in users if user and user != "Guest"))
	if not users:
		return []
	rows = frappe.get_all(
		"User",
		filters={"name": ["in", users], "enabled": 1},
		fields=["name", "email", "full_name"],
	)
	by_name = {row.name: row for row in rows}
	return [by_name[user] for user in users if user in by_name]


def _message(title: str, number: int, deadline: str) -> str:
	if number == 1:
		return _("Submissions for {0} are closed. Please grade them by {1}.").format(title, deadline)
	if number < FIRST_OVERDUE:
		return _("One day left to grade the submissions for {0}: the deadline is {1}.").format(
			title, deadline
		)
	return _("The deadline to grade the submissions for {0} passed on {1}.").format(title, deadline)


def _content(row, ungraded: list, number: int, deadline, first_sent_on):
	"""One reminder as an email shows it: its subject and the template's args."""
	title = _("{0} in {1}").format(
		frappe.db.get_value(row.assessment_type, row.assessment_name, "title") or row.assessment_name,
		frappe.db.get_value("LMS Batch", row.batch, "title") or row.batch,
	)
	deadline_text = format_datetime(deadline)
	earlier = ""
	if number > 1:
		earlier = _("This is reminder {0}; {1} reminders were sent earlier (first on {2}).").format(
			number, number - 1, format_datetime(first_sent_on)
		)
	submission_route, list_route = PENDING[row.assessment_type][3:]
	list_route = get_lms_route(list_route.format(assessment=row.assessment_name))
	rows = [
		{
			**submission,
			"url": get_url(
				get_lms_route(
					submission_route.format(assessment=row.assessment_name, submission=submission.name)
				)
			),
		}
		for submission in ungraded
	]
	return frappe._dict(
		row=row,
		title=title,
		number=number,
		list_route=list_route,
		subject=_("{0} submissions of {1} still to grade — reminder {2}").format(len(ungraded), title, number),
		args={
			"title": title,
			"message": _message(title, number, deadline_text),
			"ungraded": rows,
			"deadline": deadline_text,
			"earlier": earlier,
			"assignment_name": row.assessment_name,
			"list_url": get_url(list_route),
		},
	)


def _notify(item, recipients: list) -> None:
	"""The in-app notification, one per reminder, to its evaluators (and instructors)."""
	if not recipients:
		return
	make_notification_logs(
		frappe._dict(
			{
				"subject": item.subject,
				"email_content": item.args["earlier"] or item.args["message"],
				"document_type": item.row.assessment_type,
				"document_name": item.row.assessment_name,
				"type": "Alert",
				"link": item.list_route,
			}
		),
		[user.name for user in recipients],
	)


def _send_digest(evaluators: list, items: list) -> None:
	"""One email to each of the evaluators, and the same one to the instructors of the
	batches whose reminder is overdue (reminder 3 or later)."""
	items = sorted(items, key=lambda item: item.title)
	instructors = [user for item in items for user in item.instructors]
	recipients = _enabled_users(list(evaluators) + instructors)
	if not recipients:
		return
	reply_to = ", ".join(
		dict.fromkeys(address for item in items if (address := _editors_reply_to(item.row.batch)))
	) or None
	if len(items) == 1:
		[item] = items
		subject, template, args = item.subject, "evaluation_reminder", item.args
		header = [_("Evaluation Reminder: {0}").format(item.title), "orange"]
	else:
		total = sum(len(item.args["ungraded"]) for item in items)
		subject = _("{0} submissions of {1} assessments still to grade").format(total, len(items))
		template = "evaluation_reminder_digest"
		args = {
			"items": [item.args for item in items],
			"assignment_names": [item.row.assessment_name for item in items],
		}
		header = [_("Evaluation Reminders"), "orange"]
	for user in recipients:
		frappe.sendmail(
			recipients=user.email,
			reply_to=reply_to,
			subject=subject,
			template=template,
			args={**args, "recipient_name": user.full_name or user.name},
			header=header,
		)


def _editors_reply_to(batch: str) -> str | None:
	"""Replies go to the batch's Editors, the people who run it; None when none has an email."""
	editors = frappe.get_all(
		"LMS Role Assignment",
		filters={"parenttype": "LMS Batch", "parent": batch, "parentfield": "people", "role": EDITOR},
		pluck="member",
	)
	if not editors:
		return None
	emails = frappe.get_all("User", filters={"name": ["in", editors], "enabled": 1}, pluck="email")
	return ", ".join(sorted(email for email in emails if email)) or None
