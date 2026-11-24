"""QR attendance with a minute paper (lms/lms/minute_paper.py)."""

import base64
import json
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch

import frappe
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, mldsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from frappe.utils import add_days, now_datetime, nowdate

from lms.lms import minute_paper as mp
from lms.lms.dashboard.batch import get_batch_students
from lms.lms.offline_class import create_offline_class, get_offline_attendance, save_offline_attendance
from lms.lms.test_helpers import BaseTestUtils

CAMPUS_IP = "10.20.30.40"


def b64(data: bytes) -> str:
	return base64.urlsafe_b64encode(data).decode().rstrip("=")


class Phone:
	"""A phone's two keys, signing as the app does: ECDSA as raw r||s, ML-DSA raw."""

	def __init__(self):
		self.ecdsa = ec.generate_private_key(ec.SECP256R1())
		self.mldsa = mldsa.MLDSA65PrivateKey.generate()
		self.spki = self.ecdsa.public_key().public_bytes(
			serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
		)
		self.mldsa_public = self.mldsa.public_key().public_bytes_raw()
		self.key_id = mp._key_id(self.spki, self.mldsa_public)

	def sign(self, items: list) -> dict:
		message = json.dumps(items)
		r, s = decode_dss_signature(self.ecdsa.sign(message.encode(), ec.ECDSA(hashes.SHA256())))
		return {
			"message": message,
			"ecdsa_signature": b64(r.to_bytes(32) + s.to_bytes(32)),
			"mldsa_signature": b64(self.mldsa.sign(message.encode())),
		}

	def register(self):
		challenge = mp.device_challenge()
		return mp.device_register(
			**self.sign(
				[mp.REGISTER_TAG, frappe.session.user, challenge, b64(self.spki), b64(self.mldsa_public)]
			)
		)


@contextmanager
def later(minutes: float):
	"""The attendance modules' clock, moved on."""
	moment = now_datetime() + timedelta(minutes=minutes)
	with (
		patch("lms.lms.minute_paper.now_datetime", return_value=moment),
		patch("lms.lms.offline_class.now_datetime", return_value=moment),
	):
		yield


class TestMinutePaper(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("mp.instructor@example.com", "Ina", "Teach", ["Course Creator"]).name
		cls.ta = user("mp.ta@example.com", "Tara", "Assist", ["Batch Evaluator"]).name
		cls.students = [
			user(f"mp.student{n}@example.com", "Stu", f"Dent{n}", ["LMS Student"]).name for n in range(7)
		]
		cls._create_evaluator(cls.ta)
		course = cls._create_course("MP Course", instructor=cls.instructor).name
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title="MP Batch", evaluator=cls.ta
		).name
		for student in cls.students:
			cls._create_batch_enrollment(student, cls.batch)

	def setUp(self):
		super().setUp()
		frappe.local.conf.minute_paper_ip_ranges = ["10.0.0.0/8"]
		frappe.local.conf.minute_paper_excluded_ranges = ["10.99.0.0/16"]
		frappe.local.request_ip = CAMPUS_IP
		self.phones = {}

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.conf.pop("minute_paper_ip_ranges", None)
		frappe.local.conf.pop("minute_paper_excluded_ranges", None)
		super().tearDown()

	# helpers

	def _class(self, minute_paper=1):
		frappe.set_user(self.instructor)
		name = create_offline_class(self.batch, "MP Class", nowdate(), "09:00", 60, "Asia/Kolkata")["name"]
		mp.attendance_start(name, minute_paper)
		return name

	def _phone(self, student):
		"""The student's registered, active phone (registered in the batch's week)."""
		if student not in self.phones:
			frappe.set_user(student)
			phone = Phone()
			self.assertEqual(phone.register()["status"], "Active")
			self.phones[student] = phone
		frappe.set_user(student)
		return self.phones[student]

	def _code(self, live_class):
		frappe.set_user(self.instructor)
		window = int(mp.now_datetime().timestamp()) // mp.ROTATION
		secret = frappe.utils.password.get_decrypted_password("LMS Live Class", live_class, "qr_secret")
		return f"{live_class}.{window}.{mp._mac(secret, live_class, window)}"

	def _mark(
		self, student, live_class, clearest="Recursion", muddiest="Induction", feedback=None, phone=None
	):
		code = self._code(live_class)
		phone = phone or self._phone(student)
		frappe.set_user(student)
		begun = mp.paper_begin(code, phone.key_id)
		if begun.get("marked"):
			return begun
		if not begun["minute_paper"]:
			clearest = muddiest = ""
		signed = phone.sign([mp.PAPER_TAG, live_class, student, begun["nonce"], clearest, muddiest])
		result = mp.paper_submit(key_id=phone.key_id, feedback=feedback, **signed)
		return result

	# tests

	def test_a_student_scans_and_is_marked_present_once(self):
		name = self._class()
		student = self.students[0]
		self.assertTrue(self._mark(student, name)["marked"])
		self.assertEqual(
			frappe.db.count("LMS Live Class Participant", {"live_class": name, "member": student}), 1
		)
		# Again: the same confirmation, no second row.
		self.assertTrue(self._mark(student, name)["marked"])
		self.assertEqual(frappe.db.count("Minute Paper Response", {"live_class": name}), 1)
		self.assertEqual(frappe.db.count("LMS Live Class Participant", {"live_class": name}), 1)
		frappe.set_user(student)
		self.assertEqual(mp.attendance_my_open()[0]["present"], True)

	def test_a_retry_with_the_same_nonce_returns_the_confirmation(self):
		name = self._class()
		student = self.students[0]
		phone = self._phone(student)
		code = self._code(name)
		frappe.set_user(student)
		nonce = mp.paper_begin(code, phone.key_id)["nonce"]
		signed = phone.sign([mp.PAPER_TAG, name, student, nonce, "Clear one", "Muddy one"])
		mp.paper_submit(key_id=phone.key_id, feedback="Good", **signed)
		self.assertTrue(mp.paper_submit(key_id=phone.key_id, feedback="Good", **signed)["marked"])
		self.assertEqual(frappe.db.count("Attendance Log", {"live_class": name, "action": "QR"}), 1)

	def test_only_enrolled_students_mark_and_only_themselves(self):
		name = self._class()
		code = self._code(name)
		for staff in (self.instructor, self.ta, "Administrator"):
			frappe.set_user(staff)
			with self.subTest(user=staff), self.assertRaises(frappe.PermissionError):
				mp.paper_begin(code, "0" * 16)
			with self.subTest(user=staff), self.assertRaises(frappe.PermissionError):
				mp.device_challenge()
			self.assertEqual(mp.attendance_my_open(), [])
		# A message signed for another student is refused.
		alice, bob = self.students[0], self.students[1]
		phone = self._phone(alice)
		nonce = mp.paper_begin(code, phone.key_id)["nonce"]
		signed = phone.sign([mp.PAPER_TAG, name, bob, nonce, "Clear one", "Muddy one"])
		with self.assertRaises(frappe.PermissionError):
			mp.paper_submit(key_id=phone.key_id, **signed)
		self.assertFalse(frappe.db.exists("LMS Live Class Participant", {"live_class": name, "member": bob}))

	def test_a_tampered_or_half_signed_message_is_refused(self):
		name = self._class()
		student = self.students[0]
		phone = self._phone(student)
		code = self._code(name)
		frappe.set_user(student)
		nonce = mp.paper_begin(code, phone.key_id)["nonce"]
		signed = phone.sign([mp.PAPER_TAG, name, student, nonce, "Clear one", "Muddy one"])
		tampered = dict(signed, message=signed["message"].replace("Clear one", "Clear two"))
		other = Phone().sign([mp.PAPER_TAG, name, student, nonce, "Clear one", "Muddy one"])
		for bad in (tampered, dict(signed, mldsa_signature=other["mldsa_signature"])):
			with self.assertRaises(frappe.PermissionError):
				mp.paper_submit(key_id=phone.key_id, **bad)
		mp.paper_submit(key_id=phone.key_id, **signed)
		stored = frappe.get_doc("Minute Paper Response", {"live_class": name, "student": student})
		self.assertEqual(stored.signed_message, signed["message"])
		mp._verify(
			stored.signed_message,
			phone.spki,
			phone.mldsa_public,
			stored.ecdsa_signature,
			stored.mldsa_signature,
		)

	def test_codes_expire_and_the_network_is_checked(self):
		name = self._class()
		student = self.students[0]
		phone = self._phone(student)
		code = self._code(name)
		frappe.set_user(student)
		live_class, window, mac = code.rsplit(".", 2)
		for bad in (f"{live_class}.{int(window) - 2}.{mac}", f"{live_class}.{window}.{'A' * len(mac)}"):
			with self.subTest(code=bad), self.assertRaises(frappe.ValidationError):
				mp.paper_begin(bad, phone.key_id)
		for ip in ("8.8.8.8", "10.99.1.1"):
			frappe.local.request_ip = ip
			with self.subTest(ip=ip), self.assertRaises(frappe.ValidationError):
				mp.paper_begin(code, phone.key_id)
		# No institute ranges set: any address is allowed, the excluded ones still not.
		frappe.local.conf.pop("minute_paper_ip_ranges")
		frappe.local.request_ip = "8.8.8.8"
		self.assertIn("nonce", mp.paper_begin(code, phone.key_id))
		frappe.local.request_ip = "10.99.1.1"
		with self.assertRaises(frappe.ValidationError):
			mp.paper_begin(code, phone.key_id)
		frappe.local.request_ip = CAMPUS_IP
		with later(11):
			with self.assertRaises(frappe.ValidationError):  # attendance closed
				mp.paper_begin(code, phone.key_id)

	def test_a_paper_must_follow_its_scan_within_five_minutes(self):
		name = self._class()
		student = self.students[0]
		phone = self._phone(student)
		code = self._code(name)
		frappe.set_user(student)
		nonce = mp.paper_begin(code, phone.key_id)["nonce"]
		signed = phone.sign([mp.PAPER_TAG, name, student, nonce, "Clear one", "Muddy one"])
		with later(6):
			with self.assertRaises(frappe.ValidationError):
				mp.paper_submit(key_id=phone.key_id, **signed)

	def test_paper_fields_are_checked_and_off_means_empty(self):
		name = self._class()
		student = self.students[0]
		with self.assertRaises(frappe.ValidationError):
			self._mark(student, name, clearest="x")
		with self.assertRaises(frappe.ValidationError):
			self._mark(student, name, muddiest="word " * 129)
		off = self._class(minute_paper=0)
		phone = self._phone(student)
		code = self._code(off)
		frappe.set_user(student)
		begun = mp.paper_begin(code, phone.key_id)
		self.assertFalse(begun["minute_paper"])
		with self.assertRaises(frappe.ValidationError):
			mp.paper_submit(
				key_id=phone.key_id,
				**phone.sign([mp.PAPER_TAG, off, student, begun["nonce"], "Sneaky", "Text"]),
			)
		self.assertTrue(self._mark(student, off)["marked"])
		self.assertEqual(
			frappe.db.get_value("Minute Paper Response", {"live_class": off}, ["clearest", "muddiest"]),
			("", ""),
		)

	def test_one_phone_marks_one_student_per_class(self):
		name = self._class()
		alice, bob = self.students[0], self.students[1]
		phone = self._phone(alice)
		frappe.set_user(bob)
		with self.assertRaises(frappe.PermissionError):
			phone.register()  # bound to alice for good
		self._mark(alice, name)
		frappe.set_user(bob)
		with self.assertRaises(frappe.PermissionError):
			mp.paper_begin(self._code(name), phone.key_id)

	def _phone_row(self, student):
		"""The student's phone as the batch dashboard's student list shows it."""
		rows = get_batch_students(self.batch, search=student, page_length=50)["rows"]
		return next(row["phone"] for row in rows if row["member"] == student)

	def test_an_accounts_first_phone_is_accepted_and_later_ones_wait(self):
		student = self.students[2]
		frappe.set_user(student)
		self.assertTrue(mp.device_mine()["first_phone"])
		accepted = Phone().register()
		self.assertEqual(accepted["status"], "Active")  # no batch or week involved
		self.assertFalse(mp.device_mine()["first_phone"])
		first = Phone().register()
		self.assertEqual(first["status"], "Pending")
		self.assertEqual(mp.device_mine(first["key_id"])["code"], first["code"])
		second = Phone().register()
		self.assertEqual(second["status"], "Pending")

		frappe.set_user(self.instructor)
		device = frappe.db.get_value("Student Device", {"key_id": first["key_id"]})
		other = frappe.db.get_value("Student Device", {"key_id": second["key_id"]})
		self.assertEqual(self._phone_row(student)["pending"], other)  # the latest one
		waiting = get_batch_students(self.batch, phone="waiting")
		self.assertEqual(([r["member"] for r in waiting["rows"]], waiting["total"]), ([student], 1))
		with self.assertRaises(frappe.ValidationError):
			mp.device_approve(other, "AAAA-AAAA")
		# The code picks the phone among the student's waiting ones; the rest are revoked.
		mp.device_approve(other, first["code"].lower())
		status = dict(
			frappe.get_all("Student Device", {"student": student}, ["name", "status"], as_list=True)
		)
		self.assertEqual(list(status.values()).count("Active"), 1)
		self.assertEqual((status[device], status[other]), ("Active", "Revoked"))
		self.assertEqual(mp.phone_counts(self.batch)["pending"], 0)
		with self.assertRaises(frappe.ValidationError):
			mp.device_approve(other, second["code"])  # nothing waits any more
		# The approved phone is in the student's row, and its instructor can revoke it.
		phone = self._phone_row(student)
		self.assertEqual((phone["status"], phone["active"]), ("Active", device))
		mp.device_revoke(device)
		self.assertEqual(self._phone_row(student)["status"], "Revoked")
		frappe.set_user(student)
		self.assertEqual(mp.device_mine(first["key_id"])["status"], "Revoked")
		with self.assertRaises(frappe.ValidationError):  # a revoked phone can't mark
			mp._active_device(first["key_id"])
		frappe.set_user(self.ta)
		with self.assertRaises(frappe.PermissionError):
			mp.device_revoke(device)
		self.assertNotIn("phone", get_batch_students(self.batch)["rows"][0])  # a TA sees no phones
		with self.assertRaises(frappe.PermissionError):
			get_batch_students(self.batch, phone="waiting")
		with self.assertRaises(frappe.PermissionError):
			mp.device_revoke(other)

	def test_ticks_wait_for_qr_marking_and_untick_sticks(self):
		name = self._class()
		student = self.students[3]
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.ValidationError):
			save_offline_attendance(name, [student])
		self.assertTrue(get_offline_attendance(name)["ticks_locked"])
		self._mark(student, name)
		frappe.set_user(self.instructor)
		mp.attendance_close(name)
		with self.assertRaises(frappe.ValidationError):  # the 5 minutes after close
			save_offline_attendance(name, [student], 0)
		with later(4.9):
			self.assertTrue(get_offline_attendance(name)["ticks_locked"])
		with later(5.1):
			self.assertFalse(get_offline_attendance(name)["ticks_locked"])
		with later(7):
			frappe.set_user(self.instructor)
			sheet = get_offline_attendance(name)  # finalises
			self.assertEqual(frappe.db.get_value("LMS Live Class", name, "class_status"), "Ended")
			self.assertEqual(next(s for s in sheet["students"] if s["member"] == student)["source"], "QR")
			save_offline_attendance(name, [student], 0, "Spot check")
			self.assertEqual(frappe.db.get_value("LMS Live Class", name, "attendees"), 0)
			mp.attendance_start(name, 1)
			frappe.set_user(student)
			with self.assertRaises(frappe.ValidationError):
				mp.paper_begin(self._code(name), self._phone(student).key_id)

	def test_feedback_is_saved_with_identity_and_reported_without_names(self):
		name = self._class()
		for student in self.students[:4]:
			self._mark(student, name, feedback=f"Feedback from {student}")
		saved = frappe.get_all(
			"Minute Paper Feedback",
			{"live_class": name},
			["student_name", "roll_number", "email", "feedback"],
		)
		user = frappe.db.get_value(
			"User", self.students[0], ["full_name", "roll_number", "email"], as_dict=True
		)
		self.assertIn(
			{
				"student_name": user.full_name,
				"roll_number": user.roll_number,
				"email": user.email,
				"feedback": f"Feedback from {self.students[0]}",
			},
			saved,
		)
		frappe.set_user(self.instructor)
		self.assertEqual(mp.report(name)["feedback"], [])  # under five: none shown
		self._mark(self.students[4], name, feedback="Fifth")
		frappe.set_user(self.instructor)
		shown = mp.report(name)["feedback"]
		self.assertEqual(shown, sorted(shown))  # by text, not by when it came
		self.assertEqual(len(shown), 5)
		self.assertTrue(all(isinstance(text, str) for text in shown))  # text only, no names
		for paper in frappe.get_all("Minute Paper Response", {"live_class": name}, pluck="signed_message"):
			self.assertNotIn("Feedback from", paper)

	def test_start_is_for_the_class_date_and_a_ta_cannot(self):
		frappe.set_user(self.instructor)
		other_day = create_offline_class(
			self.batch, "MP Tomorrow", add_days(nowdate(), 1), "09:00", 60, "Asia/Kolkata"
		)["name"]
		with self.assertRaises(frappe.ValidationError):
			mp.attendance_start(other_day)
		name = self._class()
		modules = mp.attendance_qr(name)["modules"]
		self.assertEqual(len(modules), len(modules[0]))  # square, of 0/1 rows
		frappe.set_user(self.ta)
		for call in (mp.attendance_qr, mp.attendance_close, get_offline_attendance):
			with self.subTest(call=call.__name__), self.assertRaises(frappe.PermissionError):
				call(name)

	def test_a_class_with_attendance_keeps_its_time(self):
		name = self._class()
		self._mark(self.students[0], name)
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.ValidationError):
			frappe.client.set_value("LMS Live Class", name, "duration", 90)
		frappe.client.set_value("LMS Live Class", name, "title", "MP Renamed")
