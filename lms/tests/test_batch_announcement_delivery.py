from unittest.mock import patch

import frappe
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.utils import parse_addr

from lms.lms.api import get_announcements, send_batch_announcement
from lms.lms.test_helpers import BaseTestUtils

OUTGOING_ACCOUNT = (
	"frappe.core.doctype.communication.mixins.CommunicationEmailMixin.get_outgoing_email_account"
)


class TestBatchAnnouncementDelivery(BaseTestUtils):
	"""An announcement reaches the batch's students, instructors and evaluators on
	its page, in their notifications and by mail, and nobody outside the batch."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		country_patch = patch("lms.lms.utils.get_country_code", return_value=None)
		country_patch.start()
		cls.addClassCleanup(country_patch.stop)

		hash = frappe.generate_hash(length=6)
		cls.instructor = cls._create_user(
			f"deliv-instr-{hash}@example.com", "Ivy", "Instr", ["Course Creator"]
		).name
		cls.evaluator = cls._create_user(
			f"deliv-eval-{hash}@example.com", "Eve", "Eval", ["Batch Evaluator"]
		).name
		cls.other_evaluator = cls._create_user(
			f"deliv-oeval-{hash}@example.com", "Oz", "Eval", ["Batch Evaluator"]
		).name
		cls.student = cls._create_user(f"deliv-stud-{hash}@example.com", "Sam", "Stud", ["LMS Student"]).name
		cls.outsider = cls._create_user(f"deliv-out-{hash}@example.com", "Out", "Sider", ["LMS Student"]).name
		cls._require_no_moderators(
			cls.instructor, cls.evaluator, cls.other_evaluator, cls.student, cls.outsider
		)

		course = cls._create_course(f"Delivery {hash}", instructor=cls.instructor).name
		cls._create_evaluator(cls.evaluator)
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title=f"Delivery Batch {hash}", evaluator=cls.evaluator
		).name
		cls._create_batch_enrollment(cls.student, cls.batch)
		cls.participants = {cls.student, cls.instructor, cls.evaluator}

	def _send(self, subject, **kwargs):
		frappe.set_user(self.instructor)
		try:
			send_batch_announcement(self.batch, subject, "Body", self.instructor, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def _listed_for(self, user):
		frappe.set_user(user)
		try:
			return [row.subject for row in get_announcements(self.batch)]
		finally:
			frappe.set_user("Administrator")

	def _notified(self, subject):
		return set(
			frappe.get_all(
				"Notification Log",
				{
					"document_type": "LMS Batch",
					"document_name": self.batch,
					"subject": ["like", f"%{subject}%"],
				},
				pluck="for_user",
			)
		)

	def test_kept_and_notified_without_an_email_account(self):
		with patch(OUTGOING_ACCOUNT, return_value=None):
			self._send("No mail server")

		for user in self.participants:
			with self.subTest(user=user):
				self.assertIn("No mail server", self._listed_for(user))
		self.assertEqual(self._notified("No mail server"), self.participants)

	def test_kept_and_notified_when_mail_fails(self):
		with (
			patch(OUTGOING_ACCOUNT, return_value=EmailAccount.find("_Test Email Account 1")),
			patch(
				"frappe.core.doctype.communication.mixins.CommunicationEmailMixin.send_email",
				side_effect=frappe.OutgoingEmailError,
			),
		):
			self._send("Mail failed")

		self.assertIn("Mail failed", self._listed_for(self.student))
		self.assertEqual(self._notified("Mail failed"), self.participants)

	def test_unticked_send_an_email_also_notifies_without_mail(self):
		with (
			patch(OUTGOING_ACCOUNT, return_value=EmailAccount.find("_Test Email Account 1")),
			patch("frappe.sendmail") as sendmail,
		):
			self._send("In-app only", send_email=0)

		sendmail.assert_not_called()
		self.assertIn("In-app only", self._listed_for(self.student))
		self.assertEqual(self._notified("In-app only"), self.participants)

	def test_mail_reaches_the_batch_and_nobody_else(self):
		with (
			patch(OUTGOING_ACCOUNT, return_value=EmailAccount.find("_Test Email Account 1")),
			patch("frappe.sendmail") as sendmail,
		):
			self._send("Mailed")

		mail = sendmail.call_args.kwargs
		bcc = {parse_addr(address)[1] for address in mail["bcc"]}
		self.assertEqual(bcc, self.participants - {self.instructor})
		# The author is the reply-to address, so they are in To rather than BCC.
		self.assertEqual([parse_addr(address)[1] for address in mail["recipients"]], [self.instructor])
		self.assertFalse(mail["cc"])
		# Replies go to the author, not the site's inbox.
		self.assertEqual(mail["reply_to"], self.instructor)
