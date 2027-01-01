"""Fork: the batch's record, as sheets the browser adds after the gradebook's in a frozen batch's
workbook: People, Enrollment, Classes, Attendance and the batch analytics."""

import frappe
from frappe import _

from lms.lms.analytics_report import report_sheets
from lms.lms.archive_pages import plain
from lms.lms.dashboard.batch_analytics import batch_analytics
from lms.lms.dashboard.batch_context import batch_dashboard_context
from lms.lms.gradebook import check_editor, learners_of
from lms.lms.people import get_graders

PROFILE = (
	"roll_number",
	"full_name",
	"email",
	"username",
	"mobile_no",
	"phone",
	"gender",
	"birth_date",
	"location",
	"language",
)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_record_sheets(batch: str) -> list[dict]:
	"""[{name, rows}], for the batch's editors."""
	check_editor(batch)
	context = batch_dashboard_context(batch)
	learners, graders = list(learners_of(batch)), get_graders("", batch)
	users = {
		user.name: user
		for user in frappe.get_all("User", {"name": ["in", learners + graders]}, ["name", *PROFILE])
	}
	present = set(
		frappe.get_all(
			"LMS Live Class Participant",
			{"live_class": ["in", [row.name for row in context.classes]], "member": ["in", learners]},
			["live_class", "member"],
			as_list=True,
		)
	)
	sheets = {
		_("People"): _people({_("Learner"): learners, _("TA"): graders}, users),
		_("Enrollment"): _enrollment(batch, learners, users),
		_("Classes"): _classes(context, present),
		_("Attendance"): _attendance(context, [users[name] for name in learners], present),
	}
	for sheet in report_sheets(batch_analytics(context, (None, None))):
		sheets[_("Analytics {0}").format(sheet["name"])[:31]] = sheet["rows"]
	return [{"name": name, "rows": [list(map(_cell, row)) for row in rows]} for name, rows in sheets.items()]


def _cell(value: object) -> str | float | None:
	return value if value is None or isinstance(value, int | float) else str(value)


def _roll(user: frappe._dict) -> str:
	return user.roll_number or user.username or ""


def _people(roles: dict[str, list[str]], users: dict[str, frappe._dict]) -> list[list]:
	meta = frappe.get_meta("User")
	rows = [
		[role, *(users[name][field] for field in PROFILE)] for role, names in roles.items() for name in names
	]
	return [[_("Role"), *(_(meta.get_label(field)) for field in PROFILE)], *rows]


def _enrollment(batch: str, learners: list[str], users: dict[str, frappe._dict]) -> list[list]:
	found = frappe.get_all(
		"LMS Batch Enrollment",
		{"batch": batch, "member": ["in", learners]},
		["name", "member", "source", "payment", "creation"],
		order_by="creation",
	)
	return [
		[_("Enrollment"), _("Roll Number"), _("Student"), _("Source"), _("Payment"), _("Enrolled on")],
		*(
			[
				row.name,
				_roll(users[row.member]),
				users[row.member].full_name,
				row.source,
				row.payment,
				row.creation,
			]
			for row in found
		),
	]


def _classes(context: frappe._dict, present: set[tuple[str, str]]) -> list[list]:
	more = {
		row.name: row
		for row in frappe.get_all(
			"LMS Live Class", {"batch_name": context.name}, ["name", "conferencing_provider", "description"]
		)
	}
	attended = [live_class for live_class, _member in present]
	return [
		[
			_("Class"),
			_("Date"),
			_("Time"),
			_("Duration (minutes)"),
			_("Timezone"),
			_("Held on"),
			_("Attended"),
			_("Description"),
		],
		*(
			[
				row.title,
				row.date,
				row.time,
				row.duration,
				row.timezone,
				more[row.name].conferencing_provider,
				attended.count(row.name),
				plain(more[row.name].description),
			]
			for row in context.classes
		),
	]


def _attendance(
	context: frappe._dict, learners: list[frappe._dict], present: set[tuple[str, str]]
) -> list[list]:
	"""P present, A absent, empty for a class not held."""
	rows = []
	for user in learners:
		marks = [
			"P" if (row.name, user.name) in present else "A" if row.name in context.held else ""
			for row in context.classes
		]
		rows.append([_roll(user), user.full_name, *marks, marks.count("P"), len(context.held)])
	titles = [f"{row.date} {row.title}" for row in context.classes]
	return [[_("Roll Number"), _("Student"), *titles, _("Attended"), _("Held")], *rows]
