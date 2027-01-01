"""Fork: a plain-text message from a batch's staff to one of its students, by email and in the
app. Unlike the progress reminder it has no daily limit."""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import escape_html, get_email_address, get_fullname

from lms.lms.dashboard.batch import check_batch_dashboard_access
from lms.lms.dashboard.reminders import reminder_member
from lms.lms.utils import get_lms_route


@frappe.whitelist(methods=["POST"])
def send_student_message(batch: str, enrollment: str, subject: str, message: str) -> dict:
	"""Email one student of the batch what a member of its staff wrote."""
	check_batch_dashboard_access(batch)
	member = reminder_member(
		"LMS Batch Enrollment", enrollment, "batch", batch, _("This student is not enrolled in this batch.")
	)
	subject, message = " ".join(subject.split()), message.strip()
	if not subject or not message:
		frappe.throw(_("Write a subject and a message."))
	sender = get_fullname(frappe.session.user)
	body = escape_html(message).replace("\n", "<br>")
	frappe.sendmail(
		recipients=get_email_address(member),
		reply_to=get_email_address(frappe.session.user),
		subject=subject,
		message=f"{body}<br><br>{escape_html(_('Message sent by {0}').format(sender))}",
	)
	make_notification_logs(
		frappe._dict(
			subject=_("Message from {0}: {1}").format(escape_html(sender), escape_html(subject)),
			email_content=body,
			document_type="LMS Batch",
			document_name=batch,
			from_user=frappe.session.user,
			type="Alert",
			link=get_lms_route(f"batches/{batch}"),
		),
		[member],
	)
	return {"sent_to": get_fullname(member)}
