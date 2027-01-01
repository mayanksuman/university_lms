"""Fork: a batch's learners from a CSV of Name, Roll Number and Email. The browser sends the rows
one by one. An email without an account gets one, and Frappe's set-password link.

The answer never says whether an email had an account: upstream tells only Moderators that."""

import inspect

import frappe
from frappe import _
from frappe.core.doctype.user import user as frappe_user
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, get_url, validate_email_address

from lms.lms.bulk_enrollment.enroll import RESERVED_USERS, require_enroll_target
from lms.lms.roles import LMS_ROLES, Role
from lms.lms.utils import get_lms_route

STAFF_ROLES = {"System Manager", *LMS_ROLES} - {Role.STUDENT}


@frappe.whitelist(methods=["POST"])
def enroll_learner(batch: str, email: str, full_name: str, roll_number: str = "") -> dict[str, str | None]:
	"""Enroll one row's learner, for those who may enroll others in `batch`. The batch's list is the
	official one, so its roll number replaces the learner's own, which is answered."""
	require_enroll_target("LMS Batch", batch)
	email, full_name, roll_number = email.strip().lower(), full_name.strip(), roll_number.strip()
	# validate_email_address joins every address it finds, so a list would pass a truth check.
	if "," in email or validate_email_address(email) != email:
		frappe.throw(_("This is not a valid email address."))
	if not full_name:
		frappe.throw(_("The row has no name."))

	member = frappe.db.get_value("User", {"email": email})
	if not member:
		member = create_learner(batch, email, full_name, roll_number)
		replaced = None
	elif member in RESERVED_USERS or not frappe.db.get_value("User", member, "enabled"):
		frappe.throw(_("This person can't be enrolled. Ask a Moderator."))
	else:
		replaced = set_roll_number(member, roll_number)
	if not frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member}):
		frappe.get_doc(doctype="LMS Batch Enrollment", batch=batch, member=member).insert()
	return {"replaced": replaced}


def set_roll_number(member: str, roll_number: str) -> str | None:
	"""Give a learner the list's roll number, and answer the different one it replaces."""
	user = frappe.get_doc("User", member)
	previous = user.roll_number or ""
	if not roll_number or roll_number.lower() == previous.lower():
		return None
	if STAFF_ROLES & set(frappe.get_roles(member)):
		frappe.throw(_("This person is staff: only a Moderator can change their roll number."))
	user.roll_number = roll_number
	user.flags.roll_number_from_batch_list = True
	# nosemgrep: lms-unjustified-ignore-permissions - require_enroll_target checked the caller; only a learner's roll number changes
	user.save(ignore_permissions=True)
	return previous or None


def create_learner(batch: str, email: str, full_name: str, roll_number: str) -> str:
	if not (
		frappe.db.exists("Email Account", {"default_outgoing": 1, "enable_outgoing": 1})
		or frappe.conf.get("mail_login")
	):
		frappe.throw(_("This site has no outgoing email account, so new learners can't set a password."))
	first_name, _space, last_name = full_name.partition(" ")
	user = frappe.get_doc(
		doctype="User",
		email=email,
		first_name=first_name,
		last_name=last_name.strip() or None,
		roll_number=roll_number,
		user_type="Website User",
		send_welcome_email=0,
	)
	# Frappe refuses a 61st new user in an hour, against sign-up floods; a class can be larger.
	conf = frappe.local.conf
	limit = conf.get("throttle_user_limit", 60)
	conf.throttle_user_limit = float("inf")
	try:
		# nosemgrep: lms-unjustified-ignore-permissions - require_enroll_target checked the caller; the user gets only LMS Student
		user.insert(ignore_permissions=True)
	finally:
		conf.throttle_user_limit = limit
	send_welcome(user, batch)
	return user.name


def send_welcome(user: frappe_user.User, batch: str) -> None:
	"""Frappe's set-password link, with the batch and what to do once the link expires."""
	details = frappe.db.get_value("LMS Batch", batch, ["title", "start_date", "start_time"], as_dict=True)
	user.send_login_mail(
		_("Your account for {0}").format(details.title),
		"batch_new_learner",
		{
			"link": user._reset_password(),
			"site_url": get_url(),
			"app_name": frappe.get_website_settings("app_name") or _("Learning"),
			"roll_number": user.roll_number,
			"batch_title": details.title,
			"start_date": details.start_date,
			"start_time": details.start_time,
			"batch_url": get_url(get_lms_route(f"batches/{batch}")),
			"expiry_minutes": cint(frappe.get_system_settings("reset_password_link_expiry_duration")) // 60,
			"forgot_url": get_url("/login#forgot"),
		},
		wrapper="templates/emails/auth_email.html",
	)


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(key="key", limit=10, seconds=600)
def update_password(
	new_password: str, logout_all_sessions: int = 0, key: str | None = None, old_password: str | None = None
) -> str | None:
	"""Frappe's update_password, which allows an address 10 tries in 10 minutes: too few for a class
	setting its passwords together from one campus address. A link's tries count per link instead."""
	change = frappe_user.update_password
	if key and not old_password:
		change = inspect.unwrap(change)
	return change(new_password, logout_all_sessions, key, old_password)
