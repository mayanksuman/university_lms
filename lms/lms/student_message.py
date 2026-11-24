"""A message from a batch's staff to one of its students, from the student's sheet on
the batch dashboard. Plain text, sent at once, as many as they like: unlike the
reminder (lms.lms.dashboard.batch.send_batch_reminder), there is no daily limit.
The student gets it by email and as an in-app notification linking to the batch.
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import escape_html

from lms.lms.dashboard.common import _reminder_member
from lms.lms.permissions import can_author_batch
from lms.lms.utils import get_lms_route


@frappe.whitelist(methods=["POST"])
def send_student_message(batch: str, enrollment: str, subject: str, message: str) -> dict:
	# Who may remind the student may message them: its instructors, TAs and Moderators.
	if not isinstance(batch, str) or not can_author_batch(batch):
		frappe.throw(
			_("Only this batch's instructors, evaluators and Moderators can message its students."),
			frappe.PermissionError,
		)
	member = _reminder_member(
		"LMS Batch Enrollment", enrollment, "batch", batch, _("This student is not enrolled in this batch.")
	)
	subject = " ".join(subject.split()) if isinstance(subject, str) else ""
	message = message.strip() if isinstance(message, str) else ""
	if not subject or not message:
		frappe.throw(_("Write a subject and a message."))
	sender = frappe.utils.get_fullname(frappe.session.user)
	# Plain text: escaped, its line breaks kept.
	body = escape_html(message).replace("\n", "<br>")
	full_name, email = frappe.db.get_value("User", member, ["full_name", "email"])
	frappe.sendmail(
		recipients=email,  # a user's ID need not be their email
		# Replies go to the staff member who wrote, when they have an email.
		reply_to=frappe.db.get_value("User", frappe.session.user, "email") or None,
		subject=subject,
		message=f"{body}<br><br>{escape_html(_('Message sent by {0}').format(sender))}",
		now=True,
	)
	make_notification_logs(
		frappe._dict(
			subject=_("Message from {0}: {1}").format(escape_html(sender), escape_html(subject)),
			email_content=body,
			document_type="LMS Batch",
			document_name=batch,
			from_user=frappe.session.user,
			type="Alert",  # never emailed by Frappe: the email above is the message's own
			link=get_lms_route(f"batches/{batch}"),
		),
		[member],
	)
	return {"sent_to": full_name or member}
