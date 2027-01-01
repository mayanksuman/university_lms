import frappe

from lms.lms.roles import Role
from lms.lms.users.members import add_member, update_member
from lms.lms.users.signup import sign_up
from lms.tests.test_helpers import BaseTestUtils


class TestRollNumber(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.moderator = self._user("Moderator", Role.MODERATOR)
		self.roll = f"R/{frappe.generate_hash(length=6).upper()}"
		self.previous = frappe.db.get_single_value("Website Settings", "disable_signup")
		self.disable_signup(0)
		self.addCleanup(self.disable_signup, self.previous)

	def disable_signup(self, value):
		frappe.db.set_single_value("Website Settings", "disable_signup", value)
		frappe.clear_document_cache("Website Settings", "Website Settings")

	def sign_up(self, roll_number, email=None):
		frappe.set_user("Guest")
		email = email or f"rn-{frappe.generate_hash(length=6)}@example.com"
		reply = sign_up(email, "Some One", True, "", roll_number=roll_number)
		return reply, frappe.db.get_value("User", {"email": email}, ["name", "roll_number"])

	def test_a_learner_gives_it_once_at_signup(self):
		(_, user) = self.sign_up(f" {self.roll} ")
		self.assertEqual(user[1], self.roll)
		for taken in (self.roll, self.roll.lower()):
			reply, other = self.sign_up(taken)
			self.assertIn("already registered", reply[1])
			self.assertIsNone(other)
		reply, other = self.sign_up("<b>1</b>")
		self.assertEqual((reply[0], other), (0, None))
		frappe.set_user(user[0])
		doc = frappe.get_doc("User", user[0])
		doc.roll_number = self.roll + "9"
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_a_registered_address_answers_as_any_other(self):
		email = frappe.db.get_value("User", self.moderator, "email")
		frappe.db.set_value("User", self.moderator, "roll_number", self.roll)
		self.assertEqual(self.sign_up("")[0], self.sign_up(self.roll, email)[0])

	def test_a_moderator_sets_and_changes_it(self):
		frappe.set_user(self.moderator)
		emails = [f"rn-{frappe.generate_hash(length=6)}@example.com" for _ in range(3)]
		first = add_member(emails[0], "A", None, {"roll_number": self.roll})["name"]
		# Any number of members have none.
		second, _third = (add_member(email, "B", None, {"roll_number": " "})["name"] for email in emails[1:])
		self.assertIsNone(frappe.db.get_value("User", second, "roll_number"))
		with self.assertRaises(frappe.UniqueValidationError):
			update_member(second, {"roll_number": self.roll.lower()})
		update_member(first, {"roll_number": self.roll + "1"})
		self.assertEqual(frappe.db.get_value("User", first, "roll_number"), self.roll + "1")
