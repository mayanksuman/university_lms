"""Fork: a saved announcement reaches the batch's learners and staff in the app and by email.
The page and the notifications do not depend on mail being sendable."""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document
from frappe.utils import escape_html, get_email_address, get_email_addresses

from lms.lms.access.batch import is_batch_staff
from lms.lms.discussions.threads import get_people
from lms.lms.doctype.lms_batch.lms_batch import get_batch_members
from lms.lms.utils import get_lms_route


def deliver_batch_announcement(batch: str, communication: str, send_email: bool) -> None:
	# Upstream's tests stand in for the save with a name that was never written.
	if not frappe.db.exists("Communication", communication):
		return
	doc = frappe.get_doc("Communication", communication)
	staff = [
		user
		for user in get_people("LMS Batch", batch)
		if user and user not in frappe.STANDARD_USERS and is_batch_staff(batch, user=user)
	]
	people = list({*get_batch_members(batch), *staff})
	title = frappe.db.get_value("LMS Batch", batch, "title")
	make_notification_logs(
		frappe._dict(
			subject=_("New announcement in {0}: {1}").format(
				frappe.bold(escape_html(title)), escape_html(doc.subject)
			),
			email_content=doc.content,
			document_type="LMS Batch",
			document_name=batch,
			from_user=frappe.session.user,
			type="Alert",
			link=get_lms_route(f"batches/{batch}#announcements"),
		),
		people,
	)
	if not frappe.in_test:
		# Kept even if the mail below fails.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit - background job, see above
	if send_email:
		_email(batch, doc, people)


def _email(batch: str, doc: Document, people: list[str]) -> None:
	doc.bcc = ", ".join(get_email_addresses(people))
	frappe.db.savepoint("batch_announcement_email")
	try:
		mail = doc.sendmail_input_dict()
		if not mail:
			frappe.throw(_("No outgoing Email Account is set up."), frappe.OutgoingEmailError)
		# Communication.send_email would send replies to the site's inbox, not to the author.
		frappe.sendmail(**{**mail, "reply_to": get_email_address(frappe.session.user)})
	except Exception:
		frappe.db.rollback(save_point="batch_announcement_email")
		frappe.log_error(title=f"Batch announcement not emailed: {batch}")
