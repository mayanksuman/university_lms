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
from lms.lms.batches.notifications import send_mail
from lms.lms.dashboard.batch import get_batch_students
from lms.lms.live_classes.reminders import send_live_class_reminder
from lms.lms.offline_class import (
	create_offline_class,
	get_my_attendance,
	get_offline_attendance,
	save_offline_attendance,
)
from lms.tests import test_batch_assessment as batches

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
		keys = [b64(self.spki), b64(self.mldsa_public)]
		return mp.device_register(
			**self.sign([mp.REGISTER_TAG, frappe.session.user, mp.device_challenge(), *keys])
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


class OfflineClassCase(batches.BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		self._create_batch_enrollment(self.other_student, self.batch)
		self.enrollment = {
			user: frappe.db.get_value("LMS Batch Enrollment", {"batch": self.batch, "member": user})
			for user in (self.student, self.other_student)
		}

	def offline(self, title="Lab", days=-1, time="10:00"):
		frappe.set_user(self.instructor)
		return create_offline_class(
			self.batch, title, add_days(nowdate(), days), time, 60, "Asia/Kolkata", "In room 4"
		)["name"]

	def tick(self, name, *users, present=True):
		frappe.set_user(self.instructor)
		return save_offline_attendance(name, [self.enrollment[user] for user in users], present)["attended"]


class TestOfflineClass(OfflineClassCase):
	def test_an_offline_class_books_no_meeting_and_sends_no_reminder(self):
		frappe.db.delete("Email Queue")
		name = self.offline(days=0, time="23:59")
		doc = frappe.get_doc("LMS Live Class", name)
		self.assertEqual((doc.conferencing_provider, doc.host, doc.event), ("Offline", self.instructor, None))
		frappe.set_user("Administrator")
		with patch("lms.lms.live_classes.reminders.send_mail") as mail:
			send_live_class_reminder()
		self.assertNotIn(name, [call.args[0].name for call in mail.call_args_list])
		for user in (self.ta, self.student):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				create_offline_class(self.batch, "No", nowdate(), "10:00", 60, "Asia/Kolkata")

	def test_a_batch_with_classes_is_said_to_start_tomorrow(self):
		batch = frappe.get_doc("LMS Batch", self.batch)
		student = frappe._dict(member=self.student, member_name="Stu")
		with patch("frappe.sendmail") as mail:
			send_mail(batch, student)
			self.offline()
			send_mail(batch, student)
		self.assertEqual(
			[call.kwargs["template"] for call in mail.call_args_list],
			["batch_start_reminder_recorded", "batch_start_reminder"],
		)

	def test_a_class_with_attendance_keeps_its_time_and_can_be_renamed(self):
		name = self.offline()
		self.tick(name, self.student)
		doc = frappe.get_doc("LMS Live Class", name)
		doc.update({"title": "Renamed", "time": "10:00"}).save()
		with self.assertRaisesRegex(frappe.ValidationError, "can't be changed"):
			doc.update({"time": "11:00"}).save()

	def test_ticks_count_on_the_dashboard_and_for_the_learner(self):
		attended, missed = self.offline("Attended"), self.offline("Missed")
		self.assertEqual(self.tick(attended, self.student, self.other_student), 2)
		self.assertEqual(self.tick(attended, self.other_student, present=False), 1)
		rows = {row["enrollment"]: row["attended"] for row in get_batch_students(self.batch)["rows"]}
		self.assertEqual(rows, {self.enrollment[self.student]: 1, self.enrollment[self.other_student]: 0})
		frappe.set_user(self.student)
		mine = get_my_attendance(self.batch)
		self.assertEqual(
			{row["name"]: row["status"] for row in mine["classes"]}, {attended: "attended", missed: "missed"}
		)
		self.assertEqual((mine["attended"], mine["held"]), (1, 2))
		frappe.set_user(self.ta)
		with self.assertRaises(frappe.PermissionError):
			get_my_attendance(self.batch)
		with self.assertRaises(frappe.PermissionError):
			get_offline_attendance(attended)

	def test_a_class_with_attendance_keeps_its_time_and_is_deleted_whole(self):
		name = self.offline()
		self.tick(name, self.student)
		doc = frappe.get_doc("LMS Live Class", name)
		doc.duration = 90
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		doc.reload()
		doc.title = "Renamed"
		doc.save()
		doc.delete()
		self.assertFalse(frappe.db.exists("Attendance Log", {"live_class": name}))

	def test_the_attendance_log_is_never_changed(self):
		self.tick(self.offline(), self.student)
		frappe.set_user("Administrator")
		log = frappe.get_last_doc("Attendance Log")
		for change in (log.save, log.delete):
			with self.subTest(change=change.__name__), self.assertRaises(frappe.ValidationError):
				change()

	def test_only_the_batchs_learners_are_ticked(self):
		other = self.batch_of(self.student)
		stranger = frappe.db.get_value("LMS Batch Enrollment", {"batch": other})
		name = self.offline()
		with self.assertRaises(frappe.ValidationError):
			save_offline_attendance(name, [stranger], True)


class TestMinutePaper(OfflineClassCase):
	def setUp(self):
		super().setUp()
		frappe.local.conf.minute_paper_ip_ranges = ["10.0.0.0/8"]
		frappe.local.conf.minute_paper_excluded_ranges = ["10.99.0.0/16"]
		self.addCleanup(frappe.local.conf.pop, "minute_paper_ip_ranges", None)
		self.addCleanup(frappe.local.conf.pop, "minute_paper_excluded_ranges", None)
		patcher = patch.object(frappe.local, "request_ip", CAMPUS_IP, create=True)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.phones = {}

	def taking(self, minute_paper=True):
		name = self.offline(days=0, time="09:00")
		mp.attendance_start(name, minute_paper)
		return name

	def phone(self, user):
		frappe.set_user(user)
		if user not in self.phones:
			self.phones[user] = Phone()
			self.assertEqual(self.phones[user].register()["status"], "Active")
		return self.phones[user]

	def code(self, name):
		window = int(mp.now_datetime().timestamp()) // mp.ROTATION
		secret = mp.get_decrypted_password("LMS Live Class", name, "qr_secret")
		return f"{name}.{window}.{mp._mac(secret, name, window)}"

	def begin(self, user, name):
		phone = self.phone(user)
		return phone, mp.paper_begin(self.code(name), phone.key_id)

	def mark(self, user, name, clearest="Recursion", muddiest="Induction", feedback=None):
		phone, begun = self.begin(user, name)
		if begun.get("marked"):
			return begun
		if not begun["minute_paper"]:
			clearest = muddiest = ""
		signed = phone.sign([mp.PAPER_TAG, name, user, begun["nonce"], clearest, muddiest])
		return mp.paper_submit(key_id=phone.key_id, feedback=feedback, **signed)

	def test_a_scan_marks_once_and_a_retry_is_safe(self):
		name = self.taking()
		phone, begun = self.begin(self.student, name)
		signed = phone.sign([mp.PAPER_TAG, name, self.student, begun["nonce"], "Clear", "Muddy"])
		for _try in range(2):
			self.assertTrue(mp.paper_submit(key_id=phone.key_id, feedback="Good", **signed)["marked"])
		self.assertTrue(self.mark(self.student, name)["marked"])
		for doctype in ("LMS Live Class Participant", "Minute Paper Response", "Attendance Log"):
			self.assertEqual(frappe.db.count(doctype, {"live_class": name}), 1, doctype)
		self.assertTrue(mp.attendance_my_open()[0]["present"])
		frappe.set_user(self.instructor)
		sheet = {row["enrollment"]: row for row in get_offline_attendance(name)["students"]}
		self.assertEqual(sheet[self.enrollment[self.student]]["source"], "QR")
		self.assertEqual(mp.report(name)["feedback"], [])  # under five: none shown

	def test_only_enrolled_learners_mark_and_only_themselves(self):
		name = self.taking()
		code = self.code(name)
		for user in (self.instructor, self.ta):
			frappe.set_user(user)
			for call in (lambda: mp.paper_begin(code, "0" * 16), mp.device_challenge):
				with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
					call()
			self.assertEqual(mp.attendance_my_open(), [])
		phone, begun = self.begin(self.student, name)
		items = [mp.PAPER_TAG, name, self.student, begun["nonce"], "Clear one", "Muddy one"]
		signed = phone.sign(items)
		for bad in (
			phone.sign([*items[:2], self.other_student, *items[3:]]),
			{**signed, "message": signed["message"].replace("Clear one", "Clear two")},
			{**signed, "mldsa_signature": Phone().sign(items)["mldsa_signature"]},
		):
			with self.assertRaises(frappe.PermissionError):
				mp.paper_submit(key_id=phone.key_id, **bad)
		frappe.set_user(self.other_student)
		with self.assertRaises(frappe.PermissionError):
			phone.register()
		with self.assertRaises(frappe.PermissionError):
			mp.paper_begin(code, phone.key_id)

	def test_codes_networks_and_papers_expire_or_are_refused(self):
		name = self.taking()
		phone, begun = self.begin(self.student, name)
		code = self.code(name)
		head, window, mac = code.rsplit(".", 2)
		for bad in (f"{head}.{int(window) - 2}.{mac}", f"{head}.{window}.{'A' * len(mac)}", "nonsense"):
			with self.subTest(code=bad), self.assertRaises(frappe.ValidationError):
				mp.paper_begin(bad, phone.key_id)
		for ip in ("8.8.8.8", "10.99.1.1"):
			with patch.object(frappe.local, "request_ip", ip), self.assertRaises(frappe.ValidationError):
				mp.paper_begin(code, phone.key_id)
		signed = phone.sign([mp.PAPER_TAG, name, self.student, begun["nonce"], "Clear", "Muddy"])
		with later(6), self.assertRaises(frappe.ValidationError):
			mp.paper_submit(key_id=phone.key_id, **signed)
		with later(11), self.assertRaises(frappe.ValidationError):
			mp.paper_begin(code, phone.key_id)

	def test_paper_fields_are_checked_and_off_means_empty(self):
		name = self.taking()
		for fields in ({"clearest": "x"}, {"muddiest": "word " * 129}):
			with self.subTest(fields=fields), self.assertRaises(frappe.ValidationError):
				self.mark(self.student, name, **fields)
		off = self.taking(minute_paper=False)
		phone, begun = self.begin(self.student, off)
		signed = phone.sign([mp.PAPER_TAG, off, self.student, begun["nonce"], "Sneaky", "Text"])
		with self.assertRaises(frappe.ValidationError):
			mp.paper_submit(key_id=phone.key_id, **signed)
		self.assertTrue(self.mark(self.student, off)["marked"])

	def test_the_first_phone_is_accepted_and_later_ones_wait(self):
		self.phone(self.student)
		first, second = Phone().register(), Phone().register()
		self.assertEqual((first["status"], second["status"]), ("Pending", "Pending"))
		device, other = (
			frappe.db.get_value("Student Device", {"key_id": each["key_id"]}) for each in (first, second)
		)
		frappe.set_user(self.instructor)
		waiting = get_batch_students(self.batch, phone="waiting")
		self.assertEqual([row["enrollment"] for row in waiting["rows"]], [self.enrollment[self.student]])
		self.assertEqual(mp.get_batch_phones(self.batch)[self.enrollment[self.student]]["pending"], other)
		with self.assertRaises(frappe.ValidationError):
			mp.device_approve(other, "AAAA-AAAA")
		# The code picks the phone among the waiting ones; the rest are revoked.
		mp.device_approve(other, first["code"].lower())
		active = frappe.get_all("Student Device", {"student": self.student, "status": "Active"}, pluck="name")
		self.assertEqual(active, [device])
		self.assertEqual(mp.phone_counts(self.batch), {"approved": 1, "pending": 0})
		mp.device_revoke(device)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.ValidationError):
			mp._active_device(first["key_id"])
		frappe.set_user(self.ta)
		self.assertIsNone(mp.get_batch_phones(self.batch))
		for call in (
			lambda: mp.device_revoke(other),
			lambda: get_batch_students(self.batch, phone="waiting"),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_a_phone_is_one_students(self):
		self._create_batch_enrollment(self.other_student, self.batch)
		name = self.taking()
		phone = self.phone(self.student)
		frappe.set_user(self.other_student)
		with self.assertRaises(frappe.PermissionError):
			phone.register()
		with self.assertRaisesRegex(frappe.PermissionError, "another student"):
			mp.paper_begin(self.code(name), phone.key_id)

	def test_ticks_wait_for_qr_marking_and_an_untick_sticks(self):
		name = self.taking()
		with self.assertRaises(frappe.ValidationError):
			self.tick(name, self.student)
		self.mark(self.student, name)
		frappe.set_user(self.instructor)
		mp.attendance_close(name)
		with self.assertRaises(frappe.ValidationError):
			self.tick(name, self.student, present=False)
		with later(6):
			self.assertEqual(self.tick(name, self.student, present=False), 0)
			self.assertEqual(frappe.db.get_value("LMS Live Class", name, "class_status"), "Ended")
			mp.attendance_start(name)
			with self.assertRaises(frappe.ValidationError):
				self.begin(self.student, name)

	def test_taking_attendance_is_for_the_classs_day_and_its_instructors(self):
		tomorrow = self.offline(days=1)
		with self.assertRaises(frappe.ValidationError):
			mp.attendance_start(tomorrow)
		name = self.taking()
		modules = mp.attendance_qr(name)["modules"]
		self.assertEqual(len(modules), len(modules[0]))
		frappe.set_user(self.ta)
		for call in (mp.attendance_qr, mp.attendance_close, mp.report, mp.attendance_spot_check):
			with self.subTest(call=call.__name__), self.assertRaises(frappe.PermissionError):
				call(name)
