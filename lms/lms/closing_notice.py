"""Fork: tells a running batch's learners, two days ahead, that an assignment or quiz they have
not submitted closes.

The close is the batch's, else the assessment's own. In the app per assessment, and by one email
a run to each learner. Each close is told once (LMS Batch Assessment Setting.close_announced);
one moved later is told again."""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import escape_html, format_datetime, get_datetime, get_url, now_datetime

from lms.lms.batch_assessment import ASSESSMENTS, SETTING, window_in
from lms.lms.evaluation_reminders import running_on
from lms.lms.gradebook import learners_of
from lms.lms.utils import get_lms_route

NOTICE_BEFORE = timedelta(days=2)
# "Mon 31 Jan 2028, 11:59 PM"
WHEN = "EEE d MMM yyyy, h:mm a"


def send_closing_notices(now: datetime | None = None) -> None:
	"""Daily. One assessment failing leaves the others."""
	now = now or now_datetime()
	inbox: dict[str, list[frappe._dict]] = {}
	for row in _listed(now):
		frappe.db.savepoint("closing_notice")
		try:
			learners = _tell(row, now)
		except Exception:
			frappe.db.rollback(save_point="closing_notice")
			frappe.log_error(title=f"Could not tell that {row.assessment_name} closes in {row.batch}")
			continue
		for learner in learners:
			inbox.setdefault(learner, []).append(row)
	for learner, rows in inbox.items():
		try:
			_send_mail(learner, sorted(rows, key=lambda row: row.closes))
		except Exception:
			frappe.log_error(title="Could not email a closing notice")


def _listed(now: datetime) -> list[frappe._dict]:
	"""What the running batches list."""
	rows = frappe.get_all(
		"LMS Assessment",
		{"parenttype": "LMS Batch", "assessment_type": ["in", ASSESSMENTS]},
		["parent as batch", "assessment_type", "assessment_name"],
	)
	running = running_on({row.batch for row in rows}, now)
	return [row for row in rows if row.batch in running]


def _tell(row: frappe._dict, now: datetime) -> list[str]:
	"""The learners told in the app that it closes soon, if it does and they weren't yet."""
	key = {field: row[field] for field in ("batch", "assessment_type", "assessment_name")}
	fields = ["name", "schedule_start", "schedule_end", "close_announced"]
	setting = frappe.db.get_value(SETTING, key, fields, as_dict=True)
	window = window_in(setting, row.assessment_type, row.assessment_name)
	row.closes = window.get("schedule_end") and get_datetime(window["schedule_end"])
	if not row.closes or not now < row.closes <= now + NOTICE_BEFORE:
		return []
	if setting and setting.close_announced == row.closes:
		return []
	if setting:
		frappe.db.set_value(SETTING, setting.name, "close_announced", row.closes)
	else:
		# nosemgrep: lms-unjustified-ignore-permissions - a scheduled job; the doctype is System Manager only
		frappe.get_doc({"doctype": SETTING, **key, "close_announced": row.closes}).insert(
			ignore_permissions=True
		)
	field = row.assessment_type.removeprefix("LMS ").lower()
	work = {field: row.assessment_name, "batch": row.batch}
	done = frappe.get_all(f"{row.assessment_type} Submission", work, pluck="member")
	learners = [user for user in learners_of(row.batch) if user not in done]
	if learners:
		_notify(row, window.get("schedule_start"), learners)
	return learners


def _notify(row: frappe._dict, opens: datetime | None, learners: list[str]) -> None:
	row.title = frappe.db.get_value(row.assessment_type, row.assessment_name, "title")
	row.batch_title = frappe.db.get_value("LMS Batch", row.batch, "title")
	closes = format_datetime(row.closes, WHEN)
	row.window = (
		_("Open from {0} to {1}").format(format_datetime(opens, WHEN), closes)
		if opens
		else _("Open until {0}").format(closes)
	)
	link = get_lms_route(f"batches/{row.batch}")
	row.url = get_url(link)
	make_notification_logs(
		frappe._dict(
			subject=_("{0} in {1} closes on {2}").format(
				escape_html(row.title), escape_html(row.batch_title), closes
			),
			email_content=_("{0}. You have not submitted it yet.").format(row.window),
			document_type=row.assessment_type,
			document_name=row.assessment_name,
			type="Alert",
			link=link,
		),
		learners,
	)


def _send_mail(learner: str, rows: list[frappe._dict]) -> None:
	email = frappe.db.get_value("User", {"name": learner, "enabled": 1}, "email")
	if not email:
		return
	subject = _("{0} closes on {1}").format(rows[0].title, format_datetime(rows[0].closes, WHEN))
	if len(rows) > 1:
		subject = _("{0} assessments close in the next two days").format(len(rows))
	frappe.sendmail(
		recipients=email,
		subject=subject,
		template="closing_notice",
		args={"rows": rows},
		header=[_("Closing soon"), "orange"],
	)
