"""Fork: an in-person class in a batch's Classes tab: an LMS Live Class with provider "Offline",
which books no meeting, calendar event or invites and sends no reminder. Attendance is ticked by
hand here or marked by QR code (lms/lms/minute_paper.py), as the LMS Live Class Participant rows
an online class gets from its report, so the batch dashboard counts it the same way.

Whoever runs the batch's classes marks attendance; its graders have no part in it. The browser
gets a learner's enrollment, never the user ID."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, get_datetime, now_datetime, nowdate

from lms.lms.access.batch import can_run_live_classes
from lms.lms.dashboard.batch_context import batch_classes
from lms.lms.dashboard.batch_student import _student_classes
from lms.lms.frozen_batch import is_learner_in, refuse_change
from lms.lms.gradebook import learners_of
from lms.lms.learner_methods import allow_learners
from lms.lms.schedule_utils import class_has_ended

# QR marks can land until 5 minutes after attendance closes: a scan needs attendance
# open, and its paper must be submitted within 5 minutes of it (SUBMIT_SECONDS).
FINALISE_AFTER = timedelta(minutes=5)
ROW_FIELDS = (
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
)


@frappe.whitelist(methods=["POST"])
def create_offline_class(
	batch: str, title: str, date: str, time: str, duration: int, timezone: str, description: str | None = None
) -> dict:
	"""Add an in-person class. Batch editors and conductors only, as for an online one."""
	if not can_run_live_classes(batch):
		frappe.throw(_("You can't schedule classes for this batch."), frappe.PermissionError)
	live_class = frappe.get_doc(
		{
			"doctype": "LMS Live Class",
			"batch_name": batch,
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
	row = frappe.db.get_value("LMS Live Class", live_class, ROW_FIELDS, as_dict=True)
	if not row:
		frappe.throw(_("No such class."), frappe.DoesNotExistError)
	if row.conferencing_provider != "Offline":
		frappe.throw(_("Attendance is marked by hand for offline classes only."))
	return row


def managed_class(live_class: str, *, changing: bool = True) -> frappe._dict:
	"""The offline class, for whoever runs its batch's classes."""
	from lms.lms.minute_paper import finalise  # minute_paper imports this module

	batch = frappe.db.get_value("LMS Live Class", live_class, "batch_name")
	if not batch or not can_run_live_classes(batch):
		frappe.throw(_("Only this batch's instructors can mark its attendance."), frappe.PermissionError)
	if changing:
		refuse_change(batch)
	row = offline_class_row(live_class)
	finalise(row)
	return row


def ticks_locked(row: frappe._dict) -> bool:
	"""While QR marks can still land, hand ticks wait: one participant row per student holds
	without a lock."""
	return row.class_status == "Attendance open" and now_datetime() < (
		get_datetime(row.attendance_closes_at) + FINALISE_AFTER
	)


def attendance_rows(row: frappe._dict) -> list[dict]:
	"""The batch's learners by roll number, those without one last, by name."""
	present = set(frappe.get_all("LMS Live Class Participant", {"live_class": row.name}, pluck="member"))
	papers = {
		paper.student: paper
		for paper in frappe.get_all(
			"Minute Paper Response", {"live_class": row.name}, ["student", "clearest", "muddiest"]
		)
	}
	learners = learners_of(row.batch_name)
	users = frappe.get_all("User", {"name": ["in", list(learners)]}, ["name", "full_name", "roll_number"])
	users.sort(key=lambda user: (not user.roll_number, user.roll_number or "", user.full_name or ""))
	rows = []
	for user in users:
		paper = papers.get(user.name)
		is_present = user.name in present
		rows.append(
			{
				"enrollment": learners[user.name],
				"member_name": user.full_name,
				"roll_number": user.roll_number,
				"present": is_present,
				"source": ("QR" if paper else "Hand") if is_present else None,
				"clearest": paper.clearest if paper else None,
				"muddiest": paper.muddiest if paper else None,
			}
		)
	return rows


@frappe.whitelist(methods=["POST"])
def get_offline_attendance(live_class: str) -> dict:
	"""The attendance sheet, and how far QR marking has got."""
	from lms.lms.minute_paper import is_open, phone_counts

	row = managed_class(live_class, changing=False)
	locked, taking = ticks_locked(row), is_open(row)
	closes_in = (
		(get_datetime(row.attendance_closes_at) - now_datetime()).total_seconds()
		if row.attendance_closes_at
		else 0
	)
	return {
		"students": attendance_rows(row),
		"open": taking,
		"closes_in": closes_in if taking else 0,
		"minute_paper": bool(row.minute_paper),
		"ticks_locked": locked,
		"unlocks_in": closes_in + FINALISE_AFTER.total_seconds() if locked else 0,
		"status": row.class_status or "",
		"phones": phone_counts(row.batch_name),
		"batch": row.batch_name,
		"today": str(row.date) == nowdate(),
	}


def add_participant(row: frappe._dict, user: str) -> None:
	"""A participant there for the whole class."""
	profile = frappe.db.get_value("User", user, ["full_name", "user_image", "username"], as_dict=True)
	joined = get_datetime(f"{row.date} {row.time}")
	# nosemgrep: lms-unjustified-ignore-permissions - callers check the instructor or the signed student; the participant doctype has no role of theirs
	frappe.get_doc(
		{
			"doctype": "LMS Live Class Participant",
			"live_class": row.name,
			"member": user,
			"member_name": profile.full_name,
			"member_image": profile.user_image,
			"member_username": profile.username,
			"duration": cint(row.duration),
			"joined_at": joined,
			"left_at": joined + timedelta(minutes=cint(row.duration)),
		}
	).insert(ignore_permissions=True)


def log_attendance(live_class: str, user: str, action: str, note: str | None = None) -> None:
	# nosemgrep: lms-unjustified-ignore-permissions - written by the server only; the log grants System Manager only
	frappe.get_doc(
		{
			"doctype": "Attendance Log",
			"live_class": live_class,
			"student": user,
			"action": action,
			"by_user": frappe.session.user,
			"note": note,
			**request_meta(),
		}
	).insert(ignore_permissions=True)


def request_meta() -> dict:
	request = getattr(frappe.local, "request", None)  # none outside a request
	agent = (request.headers.get("User-Agent") or "")[:500] if request else ""
	return {"ip_address": getattr(frappe.local, "request_ip", None), "user_agent": agent}


@frappe.whitelist(methods=["POST"])
def save_offline_attendance(
	live_class: str, enrollments: list[str], present: bool, note: str | None = None
) -> dict:
	"""Tick these learners present or absent, leaving the others as they are."""
	row = managed_class(live_class)
	if ticks_locked(row):
		frappe.throw(_("Attendance is being marked by QR code. Tick students 5 minutes after it closes."))
	users = {enrollment: user for user, enrollment in learners_of(row.batch_name).items()}
	if not set(enrollments) <= set(users):
		frappe.throw(_("Only students enrolled in this batch can be marked present."))
	marked = set(frappe.get_all("LMS Live Class Participant", {"live_class": live_class}, pluck="member"))
	for user in {users[enrollment] for enrollment in enrollments}:
		if present and user not in marked:
			add_participant(row, user)
			log_attendance(live_class, user, "Present", note)
		elif not present and user in marked:
			frappe.db.delete("LMS Live Class Participant", {"live_class": live_class, "member": user})
			log_attendance(live_class, user, "Absent", note)
	attended = frappe.db.count("LMS Live Class Participant", {"live_class": live_class})
	frappe.db.set_value("LMS Live Class", live_class, "attendees", attended)
	return {"attended": attended}


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_my_attendance(batch: str) -> dict:
	"""The caller's own attendance: every class of the batch, as attended, missed or upcoming."""
	if not is_learner_in(batch):
		frappe.throw(_("Only this batch's students can see their attendance."), frappe.PermissionError)
	timezone = frappe.db.get_value("LMS Batch", batch, "timezone")
	context = frappe._dict(classes=batch_classes(batch))
	context.held = [row.name for row in context.classes if class_has_ended(row, timezone)]
	classes = _student_classes(context, frappe.session.user)
	return {
		"classes": classes,
		"held": len(context.held),
		"attended": sum(row["status"] == "attended" for row in classes),
	}


def keep_attended_class(doc: Document, method: str | None = None) -> None:
	"""LMS Live Class validate: with attendance marked, its time and batch are fixed, so the
	counts can't drift."""
	if doc.is_new() or not frappe.db.exists("LMS Live Class Participant", {"live_class": doc.name}):
		return
	if doc.conferencing_provider == "Offline" or doc.has_value_changed("conferencing_provider"):
		for field in ("date", "time", "duration", "timezone", "batch_name", "conferencing_provider"):
			if doc.has_value_changed(field):
				frappe.throw(_("This class has attendance, so its date, time and duration can't be changed."))


def delete_attendance(doc: Document, method: str | None = None) -> None:
	"""LMS Live Class on_trash: these link to the class, so they go first."""
	for doctype in ("Minute Paper Response", "Minute Paper Feedback", "Attendance Log"):
		frappe.db.delete(doctype, {"live_class": doc.name})
