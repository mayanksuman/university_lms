"""One unread notification per batch discussion, however many replies come.

Upstream notifies the batch's instructors and learners of every reply in its
discussion (lms.lms.utils.create_notification_log): a busy discussion buried the
bell under "New comment in batch ..." rows. Here a reply refreshes the reader's
unread notification for the batch instead (the latest reply, its author, now as
its time, so it comes back to the top) and adds one only when they have none
unread. Once read, the next reply starts a new one.
"""

import frappe
from frappe.desk.doctype.notification_log.notification_log import (
	make_notification_logs,
	set_notifications_as_unseen,
)
from frappe.utils import now_datetime


def notify_batch_reply(notification, users: list[str]) -> None:
	users = list(dict.fromkeys(user for user in users if user))
	if not users:
		return
	unread = frappe.get_all(
		"Notification Log",
		{
			"for_user": ["in", users],
			"document_type": "LMS Batch",
			"document_name": notification.document_name,
			"subject": notification.subject,
			"read": 0,
		},
		["name", "for_user"],
	)
	refreshed = {row.for_user for row in unread}
	if unread:
		now = now_datetime()
		log = frappe.qb.DocType("Notification Log")
		(
			frappe.qb.update(log)
			.set(log.email_content, notification.email_content)
			.set(log.from_user, notification.from_user)
			.set(log.link, notification.link)
			.set(log.creation, now)
			.set(log.modified, now)
			.where(log.name.isin([row.name for row in unread]))
		).run()
		for user in refreshed:
			set_notifications_as_unseen(user)
			frappe.publish_realtime("notification", after_commit=True, user=user)
			frappe.publish_realtime("publish_lms_notifications", user=user, after_commit=True)
	new = [user for user in users if user not in refreshed]
	if new:
		make_notification_logs(notification, new)
