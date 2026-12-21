"""An offline (in-person) class in a batch's Classes tab. A live class with
conferencing_provider "Offline": no Zoom or Google Meet meeting, calendar event or
invites (LMSLiveClass.after_insert skips them), so the batch needs no conferencing
account for it. Edited like any class, through the form's set_value. Its attendance
is marked by hand (save_offline_attendance), or by QR code (lms/lms/minute_paper.py),
into the LMS Live Class Participant rows
a Zoom class gets from its report, so the batch dashboard counts it the same way.
"""

import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime, nowdate

from lms.lms.dashboard.batch import _batch_dashboard_context, _student_classes
from lms.lms.doctype.lms_batch.lms_batch import check_can_schedule_live_class
from lms.lms.permissions import can_instruct_batch

# QR marks can land until 5 minutes after attendance closes: a scan needs attendance
# open, and its paper must be submitted within 5 minutes of it (SUBMIT_SECONDS).
FINALISE_AFTER = timedelta(minutes=5)


@frappe.whitelist(methods=["POST"])
def create_offline_class(
	batch_name: str,
	title: str,
	date: str,
	time: str,
	duration: int,
	timezone: str,
	description: str | None = None,
) -> dict:
	# Who may schedule an online class may add an offline one: the batch's instructors.
	check_can_schedule_live_class(batch_name)
	live_class = frappe.get_doc(
		{
			"doctype": "LMS Live Class",
			"batch_name": batch_name,
			"conferencing_provider": "Offline",
			"host": frappe.session.user,
			"title": title,
			"description": description,
			"date": date,
			"time": time,
			"duration": duration,
			"timezone": timezone,
		}
	).insert()
	return {"name": live_class.name}


def offline_class_row(live_class: str) -> frappe._dict:
	"""The offline class, without a permission check: callers make their own."""
	row = frappe.db.get_value(
		"LMS Live Class",
		live_class,
		[
			"name",
			"title",
			"batch_name",
			"conferencing_provider",
			"date",
			"time",
			"duration",
			"class_status",
			"attendance_closes_at",
			"minute_paper",
		],
		as_dict=True,
	)
	if not row:
		frappe.throw(_("No such class."), frappe.DoesNotExistError)
	if row.conferencing_provider != "Offline":
		frappe.throw(_("Attendance is marked by hand for offline classes only."))
	return row


def _offline_class(live_class: str) -> frappe._dict:
	"""The offline class, once its batch's instructors (or a Moderator) are checked.
	TAs have no part in attendance (spec-minute-paper-attendance.md)."""
	from lms.lms.minute_paper import finalise  # minute_paper imports this module

	batch = frappe.db.get_value("LMS Live Class", live_class, "batch_name")
	if not batch or not can_instruct_batch(batch):
		frappe.throw(_("Only this batch's instructors can mark its attendance."), frappe.PermissionError)
	row = offline_class_row(live_class)
	finalise(row)
	return row


def _offline_class_to_change(live_class: str) -> frappe._dict:
	"""_offline_class, for a change: refused in a frozen batch. Ticking a student absent and
	closing QR marking write past the documents' validate, where frozen_view.guard sits."""
	from lms.lms.frozen_view import refuse_change

	row = _offline_class(live_class)
	refuse_change(row.batch_name)
	return row


def ticks_locked(row) -> bool:
	"""While QR marks can still land (attendance open, or up to 5 minutes after it
	closes), hand ticks wait: one participant row per student holds without a lock."""
	return row.class_status == "Attendance open" and now_datetime() < (
		get_datetime(row.attendance_closes_at) + FINALISE_AFTER
	)


def attendance_rows(row) -> list:
	"""The batch's students, by roll number (those without one last, by name), each
	with whether they are present, how they were marked, and whether they wrote a paper."""
	present = set(frappe.get_all("LMS Live Class Participant", {"live_class": row.name}, pluck="member"))
	papers = {
		p.student: bool(p.clearest)
		for p in frappe.get_all("Minute Paper Response", {"live_class": row.name}, ["student", "clearest"])
	}
	members = frappe.get_all("LMS Batch Enrollment", {"batch": row.batch_name}, pluck="member")
	students = frappe.get_all("User", {"name": ["in", members or [""]]}, ["name", "full_name", "roll_number"])
	students.sort(key=lambda s: (not s.roll_number, s.roll_number or "", s.full_name or s.name))
	return [
		{
			"member": s.name,
			"member_name": s.full_name or s.name,
			"roll_number": s.roll_number,
			"present": s.name in present,
			"source": ("QR" if s.name in papers else "Hand") if s.name in present else None,
			"paper": papers.get(s.name, False),
		}
		for s in students
	]


@frappe.whitelist(methods=["POST"])
def get_offline_attendance(live_class: str) -> dict:
	"""The attendance sheet, and the class's attendance state for the dialog."""
	from lms.lms.minute_paper import is_open, phone_counts

	row = _offline_class(live_class)
	locked = ticks_locked(row)
	return {
		"students": attendance_rows(row),
		"open": is_open(row),
		"closes_in": (get_datetime(row.attendance_closes_at) - now_datetime()).total_seconds()
		if is_open(row)
		else 0,
		"minute_paper": bool(row.minute_paper),
		"ticks_locked": locked,
		"unlocks_in": (
			get_datetime(row.attendance_closes_at) + FINALISE_AFTER - now_datetime()
		).total_seconds()
		if locked
		else 0,
		"status": row.class_status or "",
		"phones": phone_counts(row.batch_name),
		"batch": row.batch_name,
		"today": str(row.date) == nowdate(),
	}


def add_participant(row, member: str):
	"""A participant row as a Zoom report gives one, there for the whole class."""
	user = frappe.db.get_value("User", member, ["full_name", "user_image", "username"], as_dict=True)
	joined = get_datetime(f"{row.date} {row.time}")
	# nosemgrep: lms-unjustified-ignore-permissions - callers check the instructor or the signed student; the participant doctype has no role of theirs
	frappe.get_doc(
		{
			"doctype": "LMS Live Class Participant",
			"live_class": row.name,
			"member": member,
			"member_name": user.full_name,
			"member_image": user.user_image,
			"member_username": user.username,
			"duration": cint(row.duration),
			"joined_at": joined,
			"left_at": joined + timedelta(minutes=cint(row.duration)),
		}
	).insert(ignore_permissions=True)


def log_attendance(live_class: str, student: str, action: str, note: str | None = None):
	# nosemgrep: lms-unjustified-ignore-permissions - written by the server only; the log grants System Manager only
	frappe.get_doc(
		{
			"doctype": "Attendance Log",
			"live_class": live_class,
			"student": student,
			"action": action,
			"by_user": frappe.session.user,
			"note": note,
			"ip_address": frappe.local.request_ip,
			"user_agent": user_agent(),
		}
	).insert(ignore_permissions=True)


def user_agent() -> str:
	request = getattr(frappe.local, "request", None)  # none outside a request (tests, console)
	return (request.headers.get("User-Agent") or "")[:500] if request else ""


@frappe.whitelist(methods=["POST"])
def save_offline_attendance(
	live_class: str, members: list | str, present: int | str = 1, note: str | None = None
) -> dict:
	"""Tick `members` present or absent, leaving the others as they are. Refused while
	QR marking is under way (ticks_locked)."""
	members = json.loads(members) if isinstance(members, str) else members
	if not isinstance(members, list) or not all(isinstance(member, str) for member in members):
		frappe.throw(_("Members must be a list of users."))
	row = _offline_class_to_change(live_class)
	if ticks_locked(row):
		frappe.throw(_("Attendance is being marked by QR code. Tick students 5 minutes after it closes."))
	enrolled = set(frappe.get_all("LMS Batch Enrollment", {"batch": row.batch_name}, pluck="member"))
	members = list(dict.fromkeys(members))
	if not set(members) <= enrolled:
		frappe.throw(_("Only students enrolled in this batch can be marked present."))

	marked = set(
		frappe.get_all(
			"LMS Live Class Participant",
			{"live_class": live_class, "member": ["in", members or [""]]},
			pluck="member",
		)
	)
	for member in members:
		if cint(present) and member not in marked:
			add_participant(row, member)
			log_attendance(live_class, member, "Present", note)
		elif not cint(present) and member in marked:
			frappe.db.delete("LMS Live Class Participant", {"live_class": live_class, "member": member})
			log_attendance(live_class, member, "Absent", note)
	attended = frappe.db.count("LMS Live Class Participant", {"live_class": live_class})
	frappe.db.set_value("LMS Live Class", live_class, "attendees", attended)
	return {"attended": attended}


@frappe.whitelist(methods=["POST"])
def get_my_attendance(batch: str) -> dict:
	"""The logged-in student's own attendance in `batch`, of any provider: every class as
	attended, missed or upcoming, as the staff's student sheet shows it. It reads only
	frappe.session.user and takes no member, so no student can ask for anyone else's."""
	member = frappe.session.user
	from lms.lms.frozen_view import hides

	if not frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member}) or hides(batch):
		frappe.throw(_("Only this batch's students can see their attendance."), frappe.PermissionError)
	context = _batch_dashboard_context(batch, check_access=False)
	classes = _student_classes(context, member)
	return {
		"classes": classes,
		"held": len(context.held),
		"attended": sum(row["status"] == "attended" for row in classes),
	}
