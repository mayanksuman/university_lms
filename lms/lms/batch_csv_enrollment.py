"""New members for a batch's Enroll Students dialog.

A CSV of Name, Roll Number and Email fills the dialog's list (the browser reads
it). `get_members` gives the list each listed email's name and roll number, and
says which emails have no account yet. When the dialog enrolls, `create_member`
first makes each new email a website user (LMS Student) with the row's name and
roll number, and sends Frappe's set-password link (the welcome-email mechanism)
in a mail that says the link expires and that "Forgot Password?" gets a new
one; the dialog then enrolls everyone as it always does (add_students_to_batch).
An email that already has an account whose roll number differs from the CSV's gets the
CSV's (`set_roll_number`): the batch's list is the official one.

A User's name is not its email (Frappe names users by a random hash), so both look
accounts up by email and hand the dialog each account's real name to enroll.

A class enrolled in the room sets its passwords together, from one campus address.
Frappe allows 10 password changes per 10 minutes per address to a signed-out user,
so `update_password` (hooks.py points Frappe's method here) counts a set-password
link's tries per link instead, and leaves every other change to Frappe's limit.
"""

import hashlib
import inspect
import json
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.email.email_body import get_brand_name
from frappe.utils import cint, get_url

from lms.lms import roll_number as roll_numbers
from lms.lms.permissions import can_author_batch
from lms.lms.utils import PRIVILEGED_ROLES, get_lms_route


@frappe.whitelist(methods=["POST"])
def get_members(emails: list | str, doctype: str | None = None, name: str | None = None) -> dict:
	"""email -> {name, full_name, roll_number} for each listed email (or user name) that is a
	member, `name` being the account's own; the others are new. Only for someone who may
	enroll others into the course or batch (`doctype`, `name`) the list is for."""
	from lms.lms.bulk_enrollment import can_enroll_others

	if not (isinstance(doctype, str) and isinstance(name, str) and can_enroll_others(doctype, name)):
		frappe.throw(_("Only this batch's instructors can look up its members."), frappe.PermissionError)
	emails = json.loads(emails) if isinstance(emails, str) else emails
	if not isinstance(emails, list) or not all(isinstance(e, str) for e in emails):
		frappe.throw(_("Emails must be a list."))
	keys = [e.strip().lower() for e in emails] or [""]
	rows = frappe.get_all(
		"User",
		or_filters={"name": ["in", keys], "email": ["in", keys]},
		fields=["name", "email", "full_name", "roll_number"],
	)
	found = {}
	for row in rows:
		details = {"name": row.name, "full_name": row.full_name, "roll_number": row.roll_number}
		for key in {row.name.lower(), (row.email or "").lower()} & set(keys):
			found[key] = details
	return found


@frappe.whitelist(methods=["POST"])
def create_member(batch: str, email: str, full_name: str = "", roll_number: str = "") -> str:
	"""Make a new email a member with the row's name and roll number, and send the set-password
	link; the dialog enrolls them after. Returns the account's name (not its email), the one to
	enroll; an email that already has an account gets that account's name and nothing else."""
	if not isinstance(batch, str) or not can_author_batch(batch):
		frappe.throw(_("Only the batch's staff can add new members here."), frappe.PermissionError)
	email = (email or "").strip().lower()
	# validate_email_address returns every address it finds, so a list would pass a truth check.
	if "," in email or frappe.utils.validate_email_address(email) != email:
		frappe.throw(_("{0} is not a valid email address.").format(email or _("(empty)")))
	existing = frappe.db.get_value("User", {"email": email}) or frappe.db.exists("User", email)
	if existing:
		return existing
	if not can_send_email():
		frappe.throw(
			_(
				"{0} is new here, but this site has no outgoing email account, so they can't be sent their set-password link. Set one up in Email Accounts first."
			).format(email)
		)
	roll_number = roll_numbers.clean(roll_number)
	_check_roll_free(roll_number, None)
	return _create_learner(email, (full_name or "").strip(), roll_number or "", batch)


@frappe.whitelist(methods=["POST"])
def set_roll_number(batch: str, member: str, roll_number: str) -> str:
	"""The CSV's roll number for an existing member, replacing the one on their account: the
	batch's list is the official one, and a student's own (from sign-up) is unchecked. Only a
	learner's: a staff account keeps its roll number. Refused, naming the account, when
	another account has it; it is never taken from them."""
	if not isinstance(batch, str) or not can_author_batch(batch):
		frappe.throw(_("Only the batch's staff can set roll numbers here."), frappe.PermissionError)
	roll_number = roll_numbers.clean(roll_number)
	if not roll_number:
		frappe.throw(_("The row has no roll number."))
	user = frappe.get_doc("User", member)
	if PRIVILEGED_ROLES & set(frappe.get_roles(user.name)):
		frappe.throw(
			_("{0} is staff; their roll number is changed from the members screen.").format(user.email)
		)
	if (user.roll_number or "").lower() == roll_number.lower():  # the same, whatever the case
		return user.roll_number
	_check_roll_free(roll_number, user.name)
	user.roll_number = roll_number
	user.flags.roll_number_by_staff = True
	# nosemgrep: lms-unjustified-ignore-permissions - the batch's staff set a learner's roll number
	user.save(ignore_permissions=True)
	return roll_number


def _check_roll_free(roll_number: str | None, member: str | None) -> None:
	other = roll_numbers.holder(roll_number, exclude=member)
	if other:
		frappe.throw(
			_("Roll number {0} already belongs to {1}. Correct one of the two first.").format(
				roll_number, frappe.db.get_value("User", other, "email") or other
			),
			frappe.UniqueValidationError,
		)


def can_send_email() -> bool:
	"""The same test the batch confirmation email makes (lms_batch_enrollment.py)."""
	return bool(
		frappe.get_cached_value("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "name")
		or frappe.conf.get("mail_login")
	)


def _create_learner(email: str, full_name: str, roll_number: str, batch: str) -> str:
	if not full_name:
		frappe.throw(_("{0} is new here, so the row needs a name.").format(email))
	first_name, _space, last_name = full_name.partition(" ")
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": first_name,
			"last_name": last_name.strip() or None,
			"roll_number": roll_number or None,
			"user_type": "Website User",
			"send_welcome_email": 0,
		}
	)
	# Their username is the email's part before the @, or that with "-1", "-2"... when taken.
	user.username = user.free_username(email.partition("@")[0])
	# Frappe's own retry with the next number, should another request take it meanwhile.
	user.flags.username_from_first_name = True
	with _no_user_throttle():
		# nosemgrep: lms-unjustified-ignore-permissions - the batch's staff add learners here only; always a website user (LMS Student, from the before_insert hook)
		user.insert(ignore_permissions=True)
	_send_welcome(user, batch)
	return user.name


@contextmanager
def _no_user_throttle():
	"""Frappe refuses a new User once the site made more than `throttle_user_limit` (60) in the
	last hour, a guard against sign-up floods. Here the batch's staff add their own class, one
	request per learner, and a class of 100 with no accounts yet is ordinary: this request
	alone lifts the limit (frappe.local.conf is the request's own copy)."""
	conf = frappe.local.conf
	had, before = "throttle_user_limit" in conf, conf.get("throttle_user_limit")
	conf["throttle_user_limit"] = float("inf")
	try:
		yield
	finally:
		if had:
			conf["throttle_user_limit"] = before
		else:
			conf.pop("throttle_user_limit", None)


def _send_welcome(user, batch: str) -> None:
	"""Frappe's welcome mail with its set-password link, plus the batch (its start and a
	link to it: there is no separate enrolment confirmation), the roll number and what to
	do once the link expires."""
	expiry_minutes = cint(frappe.get_system_settings("reset_password_link_expiry_duration")) // 60
	details = frappe.db.get_value("LMS Batch", batch, ["title", "start_date", "start_time"], as_dict=True) or {}
	batch_title = details.get("title") or batch
	user.send_login_mail(
		_("Your account for {0}").format(batch_title),
		"batch_new_learner",
		{
			"link": user._reset_password(),
			"site_url": get_url(),
			"app_name": get_brand_name() or "Frappe",
			"roll_number": user.get("roll_number"),
			"batch_title": batch_title,
			"start_date": details.get("start_date"),
			"start_time": details.get("start_time"),
			"batch_url": get_url(get_lms_route(f"batches/{batch}")),
			"expiry_minutes": expiry_minutes,
			"forgot_url": get_url("/login#forgot"),
		},
		wrapper="templates/emails/auth_email.html",
	)


# --- Set-password links ------------------------------------------------------

LINK_TRIES = 10
LINK_TRIES_SECONDS = 600


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
def update_password(
	new_password: str, logout_all_sessions: int = 0, key: str | None = None, old_password: str | None = None
):
	"""Frappe's update_password, with a set-password link's tries counted per link (LINK_TRIES
	in LINK_TRIES_SECONDS) rather than per address. The key is long, random and single use, so
	a per-link count still stops guessing. A change by old password keeps Frappe's own limit."""
	from frappe.core.doctype.user import user as frappe_user

	if not key or old_password:
		return frappe_user.update_password(new_password, logout_all_sessions, key, old_password)
	_count_link_try(key)
	return inspect.unwrap(frappe_user.update_password)(new_password, logout_all_sessions, key, old_password)


def _count_link_try(key: str) -> None:
	# The key's hash names the counter, so no usable key is stored in the cache.
	digest = hashlib.sha256(key.encode()).hexdigest()
	cache_key = frappe.cache.make_key(f"rl:lms.set_password_link:{digest}")
	tries = frappe.cache.incrby(cache_key, 1)
	if tries == 1:
		frappe.cache.expire(cache_key, LINK_TRIES_SECONDS)
	if tries > LINK_TRIES:
		frappe.throw(
			_("Too many tries with this link. Please wait a few minutes and try again."),
			frappe.RateLimitExceededError,
		)
