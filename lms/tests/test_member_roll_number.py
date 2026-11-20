"""A member's Roll Number, set from the New Member dialog and the members screen."""

import json
from unittest.mock import patch

import frappe

from lms.lms.api import add_member, update_member
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.user import sign_up

OUTGOING = "frappe.email.doctype.email_account.email_account.EmailAccount.find_default_outgoing"


class TestMemberRollNumber(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.moderator = cls._create_user("rn.moderator@example.com", "Mo", "Derator", ["Moderator"]).name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_a_moderator_adds_a_member_with_a_roll_number_and_changes_it(self):
		frappe.set_user(self.moderator)
		email = f"rn.new.{frappe.generate_hash(length=6)}@example.com"
		add_member(email, "Ravi", "Nair", json.dumps({"roll_number": "24CS777"}))
		self.assertEqual(frappe.db.get_value("User", email, "roll_number"), "24CS777")
		update_member(email, json.dumps({"roll_number": "24CS778"}))
		self.assertEqual(frappe.db.get_value("User", email, "roll_number"), "24CS778")

	def test_a_roll_number_stays_optional(self):
		frappe.set_user(self.moderator)
		email = f"rn.none.{frappe.generate_hash(length=6)}@example.com"
		add_member(email, "No", "Roll")
		self.assertIsNone(frappe.db.get_value("User", email, "roll_number"))


class TestRollNumberRules(BaseTestUtils):
	"""A roll number is unique without regard to case; a student sets theirs once, at
	sign-up, and only staff change it after."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6).upper()
		cls.hash = hash
		cls.moderator = cls._create_user(f"rr.mod.{hash}@example.com", "Mo", "Derator", ["Moderator"]).name
		cls.student = cls._create_user(f"rr.stu.{hash}@example.com", "Stu", "Dent", ["LMS Student"]).name
		frappe.db.set_value("User", cls.student, "roll_number", f"R{hash}1")

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Website Settings", "disable_signup", 0)
		frappe.clear_document_cache("Website Settings", "Website Settings")
		key = frappe.get_document_cache_key("Website Settings", "Website Settings")
		frappe.client_cache.delete_value(key)
		if hasattr(frappe.local, "website_settings"):
			del frappe.local.website_settings

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _sign_up(self, email, roll):
		frappe.set_user("Guest")
		with patch(OUTGOING, return_value=None):
			return sign_up(email, "New Student", True, "", roll)

	def test_sign_up_keeps_the_roll_number(self):
		email = f"rr.new.{self.hash.lower()}a@example.com"
		reply = self._sign_up(email, f"  R{self.hash}2 ")
		self.assertNotEqual(reply[0], 0, reply)
		self.assertEqual(frappe.db.get_value("User", {"email": email}, "roll_number"), f"R{self.hash}2")

	def test_sign_up_refuses_a_roll_number_taken_in_another_case(self):
		email = f"rr.new.{self.hash.lower()}b@example.com"
		reply = self._sign_up(email, f"r{self.hash.lower()}1")
		self.assertEqual(reply[0], 0)
		self.assertIn("already registered", reply[1])
		self.assertFalse(frappe.db.exists("User", {"email": email}))

	def test_sign_up_refuses_a_malformed_roll_number(self):
		email = f"rr.new.{self.hash.lower()}c@example.com"
		reply = self._sign_up(email, "<b>1</b>")
		self.assertEqual(reply[0], 0)
		self.assertFalse(frappe.db.exists("User", {"email": email}))

	def test_a_registered_email_gets_the_usual_reply_whatever_the_roll_number(self):
		"""The roll check comes after the email one, so it never tells a registered email apart."""
		fresh = self._sign_up(f"rr.new.{self.hash.lower()}d@example.com", "")
		again = self._sign_up(frappe.db.get_value("User", self.student, "email"), f"R{self.hash}1")
		self.assertEqual(fresh, again)

	def test_a_student_cannot_change_their_roll_number(self):
		frappe.set_user(self.student)
		user = frappe.get_doc("User", self.student)
		user.roll_number = f"R{self.hash}9"
		with self.assertRaises(frappe.PermissionError):
			user.save()
		self.assertEqual(frappe.db.get_value("User", self.student, "roll_number"), f"R{self.hash}1")

	def test_a_moderator_changes_it_but_not_to_one_in_use(self):
		other = self._create_user(f"rr.oth.{self.hash}@example.com", "Ot", "Her", ["LMS Student"]).name
		frappe.db.set_value("User", other, "roll_number", f"R{self.hash}5")
		frappe.set_user(self.moderator)
		update_member(self.student, json.dumps({"roll_number": f"R{self.hash}3"}))
		self.assertEqual(frappe.db.get_value("User", self.student, "roll_number"), f"R{self.hash}3")
		with self.assertRaises(frappe.UniqueValidationError):
			update_member(self.student, json.dumps({"roll_number": f"r{self.hash.lower()}5"}))
