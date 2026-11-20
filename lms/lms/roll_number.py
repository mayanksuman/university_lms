"""A member's Roll Number: optional, unique whatever its case, and the student's own to set
once (at sign-up), never to change.

Staff set and change it: Moderators and System Managers from the members screen or Desk,
and a batch's instructors through the Enroll Students dialog (batch_csv_enrollment.py),
which marks its save with `flags.roll_number_by_staff`.
"""

import frappe
from frappe import _

STAFF_ROLES = {"Moderator", "System Manager"}


def clean(roll_number: str | None) -> str | None:
	"""Trimmed, or None when blank, so any number of members can leave it empty."""
	return (roll_number or "").strip() or None


def holder(roll_number: str | None, exclude: str | None = None) -> str | None:
	"""The account that has this roll number, compared without case (24cs001 is 24CS001)."""
	roll_number = clean(roll_number)
	if not roll_number:
		return None
	rows = frappe.db.sql(
		"select name from `tabUser` where lower(roll_number) = lower(%s) and name != %s limit 1",
		(roll_number, exclude or ""),
	)
	return rows[0][0] if rows else None


def validate(doc, method=None):
	"""User validate: trims the roll number, keeps it unique without regard to case, and lets
	only staff change one once it is set."""
	doc.roll_number = clean(doc.get("roll_number"))
	if doc.roll_number and holder(doc.roll_number, exclude=doc.name):
		frappe.throw(
			_("Roll number {0} is already registered to another account.").format(doc.roll_number),
			frappe.UniqueValidationError,
		)
	if doc.is_new():
		return
	before = doc.get_doc_before_save()
	previous = clean(before.get("roll_number")) if before else None
	if previous and previous != doc.roll_number and not _staff_may_change(doc):
		frappe.throw(
			_("A roll number can't be changed once it is set. Ask your instructor."),
			frappe.PermissionError,
		)


def _staff_may_change(doc) -> bool:
	if doc.flags.roll_number_by_staff or frappe.session.user == "Administrator":
		return True
	return bool(STAFF_ROLES & set(frappe.get_roles()))
