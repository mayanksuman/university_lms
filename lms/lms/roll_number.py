"""Fork: a member's Roll Number. Optional, unique whatever its case, and the learner's to give
once, at sign-up: after that only Moderators change it, or a batch's uploaded list."""

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Lower

from lms.lms.roles import Member

# What a learner may type at sign-up; a Moderator may store any.
FORMAT = re.compile(r"[A-Za-z0-9][A-Za-z0-9/._-]{0,29}")


def is_taken(roll_number: str, exclude: str = "") -> bool:
	user = frappe.qb.DocType("User")
	return bool(
		frappe.qb.from_(user)
		.select(user.name)
		.where((Lower(user.roll_number) == roll_number.lower()) & (user.name != exclude))
		.limit(1)
		.run()
	)


def refuse_at_signup(roll_number: str) -> str | None:
	"""Why a guest may not sign up with it: never whose it is."""
	if not FORMAT.fullmatch(roll_number):
		return _("A roll number has up to 30 letters, digits and the signs - / . _")
	if is_taken(roll_number):
		return _("Roll number {0} is already registered. If it is yours, ask your instructor.").format(
			roll_number
		)


def validate(doc: Document, method: str | None = None) -> None:
	"""User validate."""
	# NULL when blank: the column is unique.
	doc.roll_number = (doc.get("roll_number") or "").strip() or None
	before = doc.get_doc_before_save()
	previous = before.get("roll_number") if before else None
	if doc.roll_number == previous:
		return
	if previous and not (Member().is_moderator or doc.flags.roll_number_from_batch_list):
		frappe.throw(_("Only a Moderator can change a roll number once it is set."), frappe.PermissionError)
	if doc.roll_number and is_taken(doc.roll_number, exclude=doc.name or ""):
		frappe.throw(
			_("Roll number {0} is already registered to another account.").format(doc.roll_number),
			frappe.UniqueValidationError,
		)
