"""Delivers a saved batch announcement to everyone in the batch.

Upstream's _send_batch_announcement (lms/lms/api.py) saves the announcement
and calls deliver_batch_announcement. The students it BCCs, its batch's
instructors and its evaluators then get it three ways: on the batch's
Announcements tab (the saved Communication), as an in-app notification and by
email, unless its author unticked "Send an Email Also" (send_email=0). The page
and the notifications never depend on mail being sendable.
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import escape_html

from lms.lms.api import discussion_people
from lms.lms.utils import get_lms_route


def deliver_batch_announcement(batch: str, communication: str, send_email: int = 1):
	# Upstream tests stand in for the save with a name that was never written.
	if not frappe.db.exists("Communication", communication):
		return

	doc = frappe.get_doc("Communication", communication)
	participants = discussion_people("LMS Batch", batch)

	_notify(batch, doc, participants)
	# The page and the notifications must stick even if the mail below fails.
	if not frappe.in_test:
		frappe.db.commit()

	if send_email:
		_email(batch, doc, participants)


def _notify(batch: str, doc, participants: set):
	batch_title = frappe.db.get_value("LMS Batch", batch, "title") or batch
	make_notification_logs(
		frappe._dict(
			subject=_("New announcement in {0}: {1}").format(
				frappe.bold(escape_html(batch_title)), escape_html(doc.subject)
			),
			email_content=doc.content,
			document_type="LMS Batch",
			document_name=batch,
			from_user=frappe.session.user,
			# Alerts reach their author too, so the instructor sees it like everyone else.
			type="Alert",
			link=get_lms_route(f"batches/{batch}#announcements"),
		),
		list(participants),
	)


def _email(batch: str, doc, participants: set):
	"""Mails the students upstream BCC'd plus the batch's staff. A failure is
	logged, never raised: the announcement is already shown and notified."""
	if not doc.get_outgoing_email_account():
		frappe.log_error(
			title=f"Batch announcement not emailed: {batch}",
			message=_("No outgoing Email Account is set up, so the announcement was not mailed."),
		)
		return

	# Only the mail goes to the staff too; the saved record keeps upstream's BCC.
	doc.bcc = ", ".join(sorted(set(doc.bcc_list()) | participants))
	frappe.db.savepoint("batch_announcement_email")
	try:
		# Communication.send_email would set Reply-To to the site's inbox; replies go to the
		# staff member who wrote it, when they have an email.
		if mail := doc.sendmail_input_dict():
			mail["reply_to"] = frappe.db.get_value("User", doc.owner, "email") or mail["reply_to"]
			frappe.sendmail(**mail)
	except Exception:
		frappe.db.rollback(save_point="batch_announcement_email")
		frappe.log_error(title=f"Batch announcement not emailed: {batch}")
