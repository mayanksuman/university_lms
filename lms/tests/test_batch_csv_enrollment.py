from unittest.mock import patch

import frappe

from lms.lms.batch_csv_enrollment import enroll_learner, update_password
from lms.tests import test_batch_assessment as batches


class TestBatchCsvEnrollment(batches.BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		self.key = frappe.generate_hash(length=6)
		self.batch = self.batch_of()
		for user, roll in ((self.student, "OWN"), (self.other_student, "TAKEN")):
			frappe.db.set_value("User", user, "roll_number", f"{roll}-{self.key}")
		frappe.set_user(self.instructor)

	def enroll(self, email, name="Asha Rani Rao", roll=""):
		with patch("frappe.sendmail") as sendmail, patch.dict(frappe.conf, {"mail_login": "a@example.com"}):
			return enroll_learner(self.batch, email, name, roll)["replaced"], sendmail

	def enrolled(self, member):
		return bool(frappe.db.exists("LMS Batch Enrollment", {"batch": self.batch, "member": member}))

	def email_of(self, member):
		return frappe.db.get_value("User", member, "email")

	def test_a_new_email_gets_an_account_a_link_and_a_seat(self):
		email = f"csv.{self.key}@example.com"
		with (
			patch.dict(frappe.local.conf, {"throttle_user_limit": 0}),
			patch.object(frappe, "in_test", False),
		):
			_replaced, sendmail = self.enroll(email.upper(), roll=f"R-{self.key}")
		user = frappe.get_doc("User", {"email": email})
		self.assertEqual(
			(user.first_name, user.last_name, user.roll_number, user.user_type),
			("Asha", "Rani Rao", f"R-{self.key}", "Website User"),
		)
		self.assertTrue(self.enrolled(user.name))
		(mail,) = sendmail.call_args_list  # the link, and no enrollment confirmation
		html = frappe.render_template("templates/emails/batch_new_learner.html", mail.kwargs["args"])
		for text in ("/update-password?key=", f"R-{self.key}", "Forgot Password?", f"batches/{self.batch}"):
			self.assertIn(text, html)

	def test_the_lists_roll_number_replaces_a_learners_own(self):
		email = self.email_of(self.student)
		replaced, sendmail = self.enroll(email, roll=f"NEW-{self.key}")
		self.assertEqual(replaced, f"OWN-{self.key}")
		self.assertEqual(frappe.db.get_value("User", self.student, "roll_number"), f"NEW-{self.key}")
		self.assertTrue(self.enrolled(self.student))
		self.assertFalse(sendmail.called)
		self.assertIsNone(self.enroll(email, roll=f"new-{self.key}")[0])  # the file again
		with self.assertRaises(frappe.UniqueValidationError):
			self.enroll(email, roll=f"taken-{self.key}")

	def test_refused_rows(self):
		staff = self.email_of(self.instructor)
		for email, name, roll in (
			("no-email", "X", ""),
			("a@x.com,b@x.com", "X", ""),
			("c@x.com", " ", ""),
			(staff, "X", "S-1"),
		):
			with self.subTest(email=email), self.assertRaises(frappe.ValidationError):
				self.enroll(email, name, roll)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			self.enroll("someone@example.com")

	def test_a_links_tries_are_not_counted_by_address(self):
		with patch("frappe.core.doctype.user.user._get_user_for_update_password") as find:
			find.return_value = {"message": "expired"}
			self.assertEqual(update_password("Campus-Wifi-2027!x", key="k"), "expired")
		with patch("frappe.core.doctype.user.user.update_password", return_value="limited"):
			self.assertEqual(update_password("New-Passw0rd!x", old_password="old"), "limited")
