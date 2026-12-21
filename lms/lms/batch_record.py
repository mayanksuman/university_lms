"""The batch's record in the frozen batch's workbook, beside the gradebook.

The browser builds the workbook when the batch is frozen (gradebookExport.archiveWorkbook):
the gradebook's own sheets, with their formulas, then these, which the server reads:
People (each learner's and TA's profile), Enrollment, Classes, Attendance, and the
batch analytics (dashboard/batch.py's export) over the whole batch.
"""

import frappe
from frappe import _
from frappe.core.utils import html2text

from lms.lms.analytics_report import report_sheets

PROFILE_FIELDS = (
	"roll_number",
	"full_name",
	"first_name",
	"last_name",
	"email",
	"username",
	"mobile_no",
	"phone",
	"gender",
	"birth_date",
	"location",
	"city",
	"country",
	"language",
)
ATTENDANCE_MARK = {"attended": "P", "missed": "A", "upcoming": ""}


@frappe.whitelist(methods=["POST"])
def get_archive_sheets(batch: str) -> list[dict]:
	"""[{name, rows}] for the workbook, after the gradebook's sheets. The batch's
	instructors only, and they keep reading a frozen batch (frozen_view.py)."""
	from lms.lms.gradebook import _check_instructor

	_check_instructor(batch)
	from lms.lms.dashboard.batch import _batch_dashboard_context

	context = _batch_dashboard_context(batch, check_access=False)
	enrollments = frappe.get_all(
		"LMS Batch Enrollment",
		{"batch": batch},
		["name", "member", "creation", "source", "payment", "member_type"],
		order_by="creation",
	)
	learners = [row.member for row in enrollments]
	tas = _tas(batch)
	profiles = {
		row.name: row
		for row in frappe.get_all("User", {"name": ["in", learners + tas or [""]]}, ["name", *PROFILE_FIELDS])
	}
	sheets = [
		(_("People"), _people(learners, tas, profiles)),
		(_("Enrollment"), _enrollment(enrollments, profiles)),
		(_("Classes"), _classes(context)),
		(_("Attendance"), _attendance(context, learners, profiles)),
	]
	sheets += [(_("Analytics {0}").format(sheet["name"]), sheet["rows"]) for sheet in _analytics(context)]
	return [
		{"name": name[:31], "rows": [[_cell(value) for value in row] for row in rows]}
		for name, rows in sheets
	]


def _tas(batch: str) -> list[str]:
	from lms.lms.people import get_graders

	return get_graders(None, batch)


def _cell(value):
	if value is None or isinstance(value, int | float | str):
		return value
	return str(value)


def _roll(profiles: dict, member: str) -> str:
	user = profiles.get(member)
	return (user and (user.roll_number or user.username)) or member


def _people(learners: list, tas: list, profiles: dict) -> list:
	header = [_("Role"), *(frappe.get_meta("User").get_label(f) for f in PROFILE_FIELDS)]
	rows = []
	for role, members in ((_("Learner"), learners), (_("TA"), tas)):
		for member in members:
			user = profiles.get(member) or frappe._dict(email=member)
			rows.append([role, *(user.get(f) for f in PROFILE_FIELDS)])
	return [header, *rows]


def _enrollment(enrollments: list, profiles: dict) -> list:
	rows = [
		[
			n,
			row.name,
			_roll(profiles, row.member),
			(profiles.get(row.member) or {}).get("full_name") or row.member,
			row.member_type,
			row.source,
			row.payment,
			row.creation,
		]
		for n, row in enumerate(enrollments, 1)
	]
	header = [
		_("S.No."),
		_("Enrollment ID"),
		_("Roll"),
		_("Student"),
		_("Member type"),
		_("Source"),
		_("Payment"),
		_("Enrolled on"),
	]
	return [header, *rows]


def _classes(context) -> list:
	details = {
		row.name: row
		for row in frappe.get_all(
			"LMS Live Class",
			{"batch_name": context.name},
			["name", "conferencing_provider", "description"],
		)
	}
	attended = {}
	for live_class, _member in frappe.get_all(
		"LMS Live Class Participant",
		{"live_class": ["in", [row.name for row in context.classes] or [""]]},
		["live_class", "member"],
		distinct=True,
		as_list=True,
	):
		attended[live_class] = attended.get(live_class, 0) + 1
	header = [
		_("Class"),
		_("Date"),
		_("Time"),
		_("Duration (minutes)"),
		_("Timezone"),
		_("Kind"),
		_("Host"),
		_("Held"),
		_("Attended"),
		_("Description"),
	]
	rows = []
	for row in context.classes:
		more = details.get(row.name) or frappe._dict()
		rows.append(
			[
				row.title,
				row.date,
				row.time,
				row.duration,
				row.timezone,
				more.conferencing_provider or _("Online"),
				row.host,
				_("Yes") if row.name in context.held else _("No"),
				attended.get(row.name, 0),
				html2text(more.description or "", wrap=False).strip(),
			]
		)
	return [header, *rows]


def _attendance(context, learners: list, profiles: dict) -> list:
	"""A row per learner, a column per class: P present, A absent, empty if not held yet."""
	from lms.lms.dashboard.batch import _student_classes

	header = [
		_("Roll"),
		_("Student"),
		*(f"{row.date} {row.title}" for row in context.classes),
		_("Attended"),
		_("Held"),
	]
	rows = []
	for member in learners:
		classes = _student_classes(context, member)
		rows.append(
			[
				_roll(profiles, member),
				(profiles.get(member) or {}).get("full_name") or member,
				*(ATTENDANCE_MARK[row["status"]] for row in classes),
				sum(row["status"] == "attended" for row in classes),
				len(context.held),
			]
		)
	return [header, *rows]


def _analytics(context) -> list[dict]:
	from lms.lms.dashboard.batch import _batch_analytics

	return report_sheets(_batch_analytics(context, (None, None)))
