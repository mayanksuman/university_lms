"""Learners are told when an assessment with a deadline closes within two days.

A daily job. For every active batch (started, not past its end date, not frozen), each
assignment, quiz and programming exercise it lists whose deadline is within the next
NOTICE_BEFORE, and not passed, is announced to the batch's learners who have not
submitted it in this batch, with when it opens and when it closes: one opening later
the same day too, which no midnight run would find open. The window is the batch's,
else the assessment's own (lms.lms.batch_assessment). A learner an instructor exempted
(their own deadline, lms.lms.deadline_exemption) is not told.

Each learner gets an in-app notification per assessment and one email for the run
listing all of theirs, whatever the batch. LMS Closing Notice keeps each batch,
assessment and close already announced, so nobody hears twice about the same close;
a close moved later is announced again when it comes within two days.
"""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import format_datetime, get_datetime, get_url, now_datetime

from lms.lms.batch_assessment import (
	ASSIGNMENT,
	EXERCISE,
	QUIZ,
	ROW,
	SUBMISSIONS,
	_batch_assessments,
	batch_window,
	own_window,
)
from lms.lms.evaluation_reminders import active_batches
from lms.lms.utils import get_lms_route

NOTICE = "LMS Closing Notice"
NOTICE_BEFORE = timedelta(days=2)
# "Mon 31 Jan 2028, 11:59 PM": a day name and a 12-hour time read at a glance.
WHEN = "EEE d MMM yyyy, h:mm a"
SUBMISSION_OF = {assessment: (doctype, field) for doctype, (assessment, field) in SUBMISSIONS.items()}


def send_closing_notices(now: datetime | None = None) -> None:
	"""The daily job."""
	now = get_datetime(now or now_datetime())
	running = frappe.get_all(
		"LMS Batch", {"start_date": ["<=", now.date()], "end_date": [">=", now.date()]}, pluck="name"
	)
	due = {}  # learner -> [item]
	for batch in sorted(active_batches(set(running), now)):
		for doctype, name in _batch_assessments(batch):
			try:
				item = _closing(batch, doctype, name, now)
				if not item:
					continue
				learners = _pending(batch, doctype, name, now)
				frappe.get_doc(
					{
						"doctype": NOTICE,
						"batch": batch,
						"assessment_type": doctype,
						"assessment_name": name,
						"closes": item.closes,
						"learners": len(learners),
					}
				).insert(ignore_permissions=True)
				for learner in learners:
					due.setdefault(learner, []).append(item)
				if learners:
					_notify(item, learners)
			except Exception:
				frappe.log_error(title=f"Closing notice failed: {name} in {batch}")
	for learner, items in due.items():
		try:
			_email(learner, items)
		except Exception:
			frappe.log_error(title=f"Closing notice email failed: {learner}")


def _closing(batch: str, doctype: str, name: str, now: datetime):
	"""The assessment as the notice shows it, if its deadline is within NOTICE_BEFORE and not
	passed, and this close wasn't announced."""
	row = frappe.db.get_value(
		ROW,
		{"batch": batch, "assessment_type": doctype, "assessment_name": name},
		["schedule_start", "schedule_end"],
		as_dict=True,
	)
	window = batch_window(row, own_window(doctype, name))
	if not window or not window.get("schedule_end"):
		return None  # no deadline
	end = get_datetime(window.schedule_end)
	start = get_datetime(window.schedule_start) if window.get("schedule_start") else None
	if not now < end or end - now > NOTICE_BEFORE:
		return None
	if frappe.db.exists(NOTICE, {"batch": batch, "assessment_type": doctype, "assessment_name": name, "closes": end}):
		return None
	title = frappe.db.get_value(doctype, name, "title") or name
	batch_title = frappe.db.get_value("LMS Batch", batch, "title") or batch
	return frappe._dict(
		batch=batch,
		doctype=doctype,
		name=name,
		closes=end,
		title=title,
		batch_title=batch_title,
		opens_text=format_datetime(start, WHEN) if start else None,
		closes_text=format_datetime(end, WHEN),
		link=get_lms_route(f"batches/{batch}#dashboard"),
	)


def _pending(batch: str, doctype: str, name: str, now: datetime) -> list[str]:
	"""The batch's learners with no submission of it in this batch, who aren't exempted."""
	from lms.lms.deadline_exemption import exempts
	from lms.lms.student_view import batch_learners

	learners = frappe.get_all("LMS Batch Enrollment", filters=batch_learners(batch), pluck="member")
	if not learners:
		return []
	submission, field = SUBMISSION_OF[doctype]
	done = set(
		frappe.get_all(submission, {field: name, "batch": batch, "member": ["in", learners]}, pluck="member")
	)
	return [m for m in learners if m not in done and not exempts(doctype, name, m, now, batch)]


def _notify(item, learners: list[str]) -> None:
	make_notification_logs(
		frappe._dict(
			{
				"subject": _("{0} in {1} closes on {2}").format(item.title, item.batch_title, item.closes_text),
				"email_content": _("Open from {0} to {1}. You have not submitted it yet.").format(
					item.opens_text, item.closes_text
				)
				if item.opens_text
				else _("Open until {0}. You have not submitted it yet.").format(item.closes_text),
				"document_type": item.doctype,
				"document_name": item.name,
				"type": "Alert",  # never emailed by Frappe: the run's one email per learner is below
				"link": item.link,
			}
		),
		learners,
	)


def _email(learner: str, items: list) -> None:
	user = frappe.db.get_value("User", {"name": learner, "enabled": 1}, ["email", "full_name"], as_dict=True)
	if not user or not user.email:
		return
	items = sorted(items, key=lambda item: item.closes)
	if len(items) == 1:
		subject = _("{0} closes on {1}").format(items[0].title, items[0].closes_text)
	else:
		subject = _("{0} assessments close in the next two days").format(len(items))
	frappe.sendmail(
		recipients=user.email,
		subject=subject,
		template="closing_notice",
		args={
			"recipient_name": user.full_name or learner,
			"intro": _("This closes within two days, and you have not submitted it yet:")
			if len(items) == 1
			else _("These close within two days, and you have not submitted them yet:"),
			"items": [
				{
					"title": item.title,
					"batch_title": item.batch_title,
					"opens": item.opens_text,
					"closes": item.closes_text,
					"url": get_url(item.link),
				}
				for item in items
			],
		},
		header=[_("Closing soon"), "orange"],
	)
