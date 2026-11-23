"""New members for a batch's Enroll Students dialog (lms/lms/batch_csv_enrollment.py)."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import frappe

from lms.lms.batch_csv_enrollment import (
	LINK_TRIES,
	create_member,
	get_members,
	set_roll_number,
	update_password,
)
from lms.lms.test_helpers import BaseTestUtils


class TestBatchCsvEnrollment(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("csv.instructor@example.com", "Ines", "Instructor", ["Course Creator"]).name
		cls.student = user("csv.student@example.com", "Sam", "Student", ["LMS Student"]).name
		cls._require_no_moderators(cls.instructor, cls.student)
		frappe.db.set_value("User", cls.student, "roll_number", "24CS009")
		cls._create_evaluator(cls.instructor)
		course = cls._create_course("CSV Enrollment Course", instructor=cls.instructor).name
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title="CSV Enrollment Batch", evaluator=cls.instructor
		).name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _create(self, email, name="", roll="", mail=True):
		frappe.set_user(self.instructor)
		with (
			patch.object(frappe, "sendmail") as sendmail,
			patch("lms.lms.batch_csv_enrollment.can_send_email", return_value=mail),
		):
			name = create_member(self.batch, email, name, roll)
		return name, sendmail

	def test_the_list_learns_who_is_a_member_and_their_roll_number(self):
		frappe.set_user(self.instructor)
		batch = {"doctype": "LMS Batch", "name": self.batch}
		found = get_members(["CSV.Student@example.com", "csv.nobody@example.com"], **batch)
		# Keyed by the email asked, with the account's own name (a hash, not the email).
		details = {"name": self.student, "full_name": "Sam Student", "roll_number": "24CS009"}
		self.assertEqual(found, {"csv.student@example.com": details})
		# A user picked by name is found by it too.
		self.assertEqual(get_members([self.student], **batch), {self.student.lower(): details})
		# Only for someone who may enroll others in that batch: not a learner, not
		# staff of no batch named.
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			get_members([self.instructor], **batch)
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.PermissionError):
			get_members([self.student])

	def test_a_new_email_becomes_a_member_with_a_set_password_link(self):
		email = f"csv.new.{frappe.generate_hash(length=6)}@example.com"
		name, sendmail = self._create(email, "Asha Rani Rao", "24CS101")
		# The account's own name, which is what the dialog enrolls.
		self.assertEqual(name, frappe.db.get_value("User", {"email": email}))
		user = frappe.db.get_value(
			"User",
			name,
			["first_name", "last_name", "roll_number", "user_type", "reset_password_key"],
			as_dict=True,
		)
		self.assertEqual(
			(user.first_name, user.last_name, user.roll_number, user.user_type),
			("Asha", "Rani Rao", "24CS101", "Website User"),
		)
		self.assertTrue(user.reset_password_key)  # Frappe's set-password link was made
		self.assertIn("LMS Student", frappe.get_roles(name))
		[mail] = sendmail.call_args_list
		self.assertEqual(mail.kwargs["template"], "batch_new_learner")
		self.assertIn("/update-password?key=", mail.kwargs["args"]["link"])
		html = frappe.render_template("templates/emails/batch_new_learner.html", mail.kwargs["args"])
		for text in ("24CS101", "CSV Enrollment Batch", "Forgot Password?", "expires in", "The batch starts on"):
			self.assertIn(text, html)
		# No enrolment confirmation follows, so the account email links the batch itself.
		self.assertIn(f"batches/{self.batch}", mail.kwargs["args"]["batch_url"])
		self.assertIn("Visit your batch", html)

	def test_enrolment_sends_no_confirmation_email(self):
		from lms.lms.doctype.lms_batch_enrollment import lms_batch_enrollment

		email = f"csv.quiet.{frappe.generate_hash(length=6)}@example.com"
		name, _mail = self._create(email, "Quiet Learner")
		with patch.object(frappe, "sendmail") as sendmail:
			lms_batch_enrollment.send_mail(frappe._dict(member=name, batch=self.batch, member_name="Quiet Learner"))
		sendmail.assert_not_called()
		# Not enrolled here: the dialog enrolls everyone after.
		self.assertFalse(frappe.db.exists("LMS Batch Enrollment", {"batch": self.batch, "member": name}))

	def test_the_username_is_the_emails_first_part_made_unique(self):
		local = f"csv.u{frappe.generate_hash(length=6)}"
		first, _mail = self._create(f"{local}@example.com", "First Person")
		second, _mail = self._create(f"{local}@example.org", "Second Person")
		third, _mail = self._create(f"{local}@example.net", "Third Person")
		usernames = [frappe.db.get_value("User", name, "username") for name in (first, second, third)]
		self.assertEqual(usernames, [local, f"{local}-1", f"{local}-2"])

	def test_the_name_given_back_enrolls_the_new_member(self):
		from lms.lms.api import add_students_to_batch

		email = f"csv.enrol.{frappe.generate_hash(length=6)}@example.com"
		name, _mail = self._create(email, "Enrol Me", "24CS102")
		frappe.set_user(self.instructor)
		result = add_students_to_batch(self.batch, [name])
		self.assertEqual((result["added"], result["errors"]), ([name], []))

	def test_a_class_larger_than_the_user_creation_limit_is_added(self):
		# Frappe refuses new users past throttle_user_limit an hour; the dialog is exempt.
		# frappe.in_test skips Frappe's throttle, so turn it back on here.
		frappe.local.conf["throttle_user_limit"] = 0
		try:
			with patch.object(frappe, "in_test", False):
				name, _mail = self._create(
					f"csv.many.{frappe.generate_hash(length=6)}@example.com", "Many One"
				)
			# Lifted for that insert only.
			self.assertEqual(frappe.local.conf["throttle_user_limit"], 0)
		finally:
			frappe.local.conf.pop("throttle_user_limit", None)
		self.assertTrue(frappe.db.exists("User", name))

	def test_an_email_with_an_account_is_not_made_again(self):
		name, sendmail = self._create("csv.student@example.com", "Another Name", "R-9")
		self.assertEqual(name, self.student)
		self.assertFalse(sendmail.called)

	def test_an_existing_member_is_left_as_they_are(self):
		name, sendmail = self._create(self.student, "Another Name", "R-9")
		self.assertEqual(name, self.student)
		self.assertEqual(frappe.db.get_value("User", self.student, "roll_number"), "24CS009")
		self.assertFalse(sendmail.called)

	def test_bad_rows_are_refused_and_leave_nothing(self):
		for email, name in (
			("not-an-email", "X"),
			("a@example.com,b@example.com", "X"),
			("csv.nameless@example.com", ""),
		):
			with self.subTest(email=email):
				with self.assertRaises(frappe.ValidationError):
					self._create(email, name)
		with self.assertRaisesRegex(frappe.ValidationError, "no outgoing email account"):
			self._create("csv.unmailed@example.com", "Un Mailed", mail=False)
		for email in ("csv.nameless@example.com", "csv.unmailed@example.com"):
			self.assertFalse(frappe.db.exists("User", {"email": email}))

	def test_only_the_batchs_staff_add_members(self):
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			create_member(self.batch, "csv.someone@example.com", "Some One")
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("User", {"email": "csv.someone@example.com"}))

	# --- Set-password links: a class sets its passwords together from one address

	def _link_key(self):
		email = f"csv.link.{frappe.generate_hash(length=8)}@example.com"
		_name, sendmail = self._create(email, "Link Learner", "")
		link = sendmail.call_args.kwargs["args"]["link"]
		return parse_qs(urlparse(link).query)["key"][0]

	@contextmanager
	def _signed_out_post(self, ip):
		"""A browser's POST from `ip` with no one signed in, as the set-password page sends it."""
		frappe.set_user("Guest")
		# On frappe.local, patch(create=True) deletes the old value on exit; later tests need it.
		held = {
			key: getattr(frappe.local, key)
			for key in ("request", "request_ip", "login_manager")
			if hasattr(frappe.local, key)
		}
		try:
			with (
				patch.object(frappe.local, "request", SimpleNamespace(method="POST"), create=True),
				patch.object(frappe.local, "request_ip", ip, create=True),
				patch.object(frappe.local, "login_manager", MagicMock(), create=True),
			):
				yield
		finally:
			for key, value in held.items():
				setattr(frappe.local, key, value)

	def test_a_class_sets_its_passwords_from_one_address(self):
		keys = [self._link_key() for _ in range(LINK_TRIES + 2)]
		ip = f"10.9.{frappe.utils.cint(frappe.generate_hash(length=2), 0) % 250}.7"
		with self._signed_out_post(ip):
			# More than Frappe's 10 per address, all from the classroom's one address.
			for key in keys:
				update_password("Campus-Wifi-2027!x", key=key)
		frappe.set_user("Administrator")
		for key in keys:
			self.assertFalse(frappe.db.exists("User", {"reset_password_key": frappe.utils.sha256_hash(key)}))

	def test_a_link_is_tried_only_so_often(self):
		key = frappe.generate_hash(length=32)  # no such link: every try is turned away
		with self._signed_out_post("10.8.0.9"):
			for _ in range(LINK_TRIES):
				update_password("Campus-Wifi-2027!x", key=key)
			with self.assertRaises(frappe.RateLimitExceededError):
				update_password("Campus-Wifi-2027!x", key=key)
		# Another link from the same address is still counted on its own.
		with self._signed_out_post("10.8.0.9"):
			update_password("Campus-Wifi-2027!x", key=frappe.generate_hash(length=32))

	def test_a_change_by_old_password_keeps_frappes_limit(self):
		with (
			self._signed_out_post("10.8.0.10"),
			patch("frappe.core.doctype.user.user.update_password", return_value="frappe") as frappes,
		):
			self.assertEqual(update_password("New-Passw0rd!x", old_password="old"), "frappe")
		frappes.assert_called_once_with("New-Passw0rd!x", 0, None, "old")


class TestCsvRollNumbers(BaseTestUtils):
	"""The CSV's roll number replaces a different one on an existing learner's account."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("csvr.instructor@example.com", "Ina", "Structor", ["Course Creator"]).name
		cls.student = user("csvr.student@example.com", "Self", "Signed", ["LMS Student"]).name
		cls.other = user("csvr.other@example.com", "Oth", "Er", ["LMS Student"]).name
		cls._require_no_moderators(cls.instructor, cls.student, cls.other)
		frappe.db.set_value("User", cls.other, "roll_number", "24CSR02")
		cls._create_evaluator(cls.instructor)
		course = cls._create_course("CSV Roll Course", instructor=cls.instructor).name
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title="CSV Roll Batch", evaluator=cls.instructor
		).name

	def setUp(self):
		super().setUp()
		frappe.db.set_value("User", self.student, "roll_number", "MYOWN1")
		frappe.set_user(self.instructor)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_the_csvs_roll_number_replaces_the_students_own(self):
		self.assertEqual(set_roll_number(self.batch, self.student, " 24CSR01 "), "24CSR01")
		self.assertEqual(frappe.db.get_value("User", self.student, "roll_number"), "24CSR01")

	def test_the_same_roll_number_in_another_case_is_left_alone(self):
		self.assertEqual(set_roll_number(self.batch, self.student, "myown1"), "MYOWN1")

	def test_a_roll_number_another_account_has_is_refused_naming_it(self):
		with self.assertRaises(frappe.UniqueValidationError) as caught:
			set_roll_number(self.batch, self.student, "24csr02")
		self.assertIn("csvr.other@example.com", str(caught.exception))
		self.assertEqual(frappe.db.get_value("User", self.student, "roll_number"), "MYOWN1")
		self.assertEqual(frappe.db.get_value("User", self.other, "roll_number"), "24CSR02")

	def test_a_new_member_with_a_roll_number_in_use_is_refused(self):
		with (
			patch.object(frappe, "sendmail"),
			patch("lms.lms.batch_csv_enrollment.can_send_email", return_value=True),
			self.assertRaises(frappe.UniqueValidationError),
		):
			email = f"csvr.new.{frappe.generate_hash(length=6)}@example.com"
			create_member(self.batch, email, "New One", "24CSR02")

	def test_only_the_batchs_staff_set_it_and_only_on_learners(self):
		with self.assertRaises(frappe.ValidationError):
			set_roll_number(self.batch, self.instructor, "24CSR03")
		frappe.set_user(self.other)
		with self.assertRaises(frappe.PermissionError):
			set_roll_number(self.batch, self.student, "24CSR04")
