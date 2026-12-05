"""Offline (in-person) classes in a batch's Classes tab (lms/lms/offline_class.py)."""

from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime, nowdate

from lms.lms.api import get_admin_live_classes, get_my_live_classes
from lms.lms.dashboard.batch import get_batch_class_attendance
from lms.lms.offline_class import (
	create_offline_class,
	get_my_attendance,
	get_offline_attendance,
	save_offline_attendance,
)
from lms.lms.test_helpers import BaseTestUtils


class TestOfflineClass(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("oc.instructor@example.com", "Ola", "Teach", ["Course Creator"]).name
		cls.ta = user("oc.ta@example.com", "Tim", "Assist", ["Batch Evaluator"]).name
		cls.outsider = user("oc.outsider@example.com", "Odd", "Out", ["Course Creator"]).name
		cls.students = [
			user(f"oc.student{n}@example.com", "Stu", f"Dent{n}", ["LMS Student"]).name for n in range(3)
		]
		cls._create_evaluator(cls.ta)
		course = cls._create_course("OC Course", instructor=cls.instructor).name
		# No Zoom or Google Meet account on the batch: an offline class needs none.
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title="OC Batch", evaluator=cls.ta
		).name
		for student in cls.students:
			cls._create_batch_enrollment(student, cls.batch)
		# Roll numbers out of name order; the third student has none.
		frappe.db.set_value("User", cls.students[0], "roll_number", "OC-02")
		frappe.db.set_value("User", cls.students[1], "roll_number", "OC-01")

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _create(self, user=None, title="OC Class"):
		frappe.set_user(user or self.instructor)
		return create_offline_class(
			self.batch, title, add_days(nowdate(), -1), "10:00", 60, "Asia/Kolkata", "In room 4"
		)["name"]

	def test_an_instructor_adds_one_without_any_online_meeting(self):
		with patch(
			"lms.lms.doctype.lms_live_class.lms_live_class.LMSLiveClass.create_calendar_event"
		) as calendar:
			name = self._create()
		calendar.assert_not_called()  # no meeting, calendar event or invites
		doc = frappe.get_doc("LMS Live Class", name)
		self.assertEqual((doc.conferencing_provider, doc.host, doc.event), ("Offline", self.instructor, None))
		for user in (self.ta, self.outsider):
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				self._create(user)

	def test_no_reminder_email_goes_out_for_it(self):
		from lms.lms.doctype.lms_live_class import lms_live_class

		offline = self._create(title="OC In room")
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Live Class", offline, {"date": nowdate(), "time": "23:59"})
		online = frappe.get_doc(
			{"doctype": "LMS Live Class", "title": "OC Online", "batch_name": self.batch, "date": nowdate(),
			 "time": "23:59", "duration": 60, "timezone": "Asia/Kolkata", "conferencing_provider": "Zoom"}
		)
		online.flags.conferencing_account_checked = True
		with patch.object(lms_live_class.LMSLiveClass, "create_calendar_event"):
			online.db_insert()
		with patch.object(lms_live_class, "send_mail") as send:
			lms_live_class.send_live_class_reminder()
			lms_live_class.send_reminders_for_class(frappe._dict(name=offline))  # a class moved to today
		reminded = {call.args[0].name for call in send.call_args_list}
		self.assertNotIn(offline, reminded)
		self.assertIn(online.name, reminded)  # an online class still reminds its learners
		self.assertEqual(send.call_count, len(self.students))

	def test_the_batch_start_email_says_the_batch_starts_tomorrow(self):
		from lms.lms.doctype.lms_batch import lms_batch

		frappe.set_user("Administrator")
		batch = frappe.get_doc("LMS Batch", self.batch)
		args = frappe._dict(name=batch.name, title=batch.title, start_date=batch.start_date,
							start_time="09:00", show_live_class=0, evaluation=0, evaluation_end_date=None)
		student = frappe._dict(member=self.students[0], member_name="Stu Dent0")
		frappe.db.delete("LMS Live Class", {"batch_name": self.batch})
		with patch.object(lms_batch.frappe, "sendmail") as sendmail:
			lms_batch.send_mail(args, student)  # no classes: a self-paced batch
			self._create()  # an offline class on the timetable
			lms_batch.send_mail(args, student)
		self_paced, classes = (call.kwargs for call in sendmail.call_args_list)
		self.assertEqual(self_paced["template"], "batch_start_reminder_recorded")
		self.assertEqual(classes["template"], "batch_start_reminder")
		self.assertIn("is starting tomorrow", classes["subject"])

	def test_its_instructor_edits_it_and_a_ta_cannot(self):
		name = self._create()
		frappe.set_user(self.instructor)
		frappe.client.set_value("LMS Live Class", name, {"title": "OC Renamed", "duration": 90})
		self.assertEqual(
			frappe.db.get_value("LMS Live Class", name, ["title", "duration"]), ("OC Renamed", 90)
		)
		frappe.set_user(self.ta)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("LMS Live Class", name, "title", "Nope")

	def test_instructors_tick_attendance_which_the_dashboard_counts(self):
		name = self._create()
		frappe.set_user(self.ta)  # TAs have no part in attendance
		with self.assertRaises(frappe.PermissionError):
			save_offline_attendance(name, self.students[:2])
		frappe.set_user(self.instructor)
		self.assertEqual(save_offline_attendance(name, self.students[:2])["attended"], 2)
		# Ticks change only the students named.
		save_offline_attendance(name, [self.students[2]])
		save_offline_attendance(name, self.students[:2], 0)
		attendance = get_batch_class_attendance(self.batch, name)
		self.assertEqual([row["member"] for row in attendance["attended"]], [self.students[2]])
		self.assertEqual(attendance["attended"][0]["duration"], 60)  # the whole class
		self.assertEqual(frappe.db.get_value("LMS Live Class", name, "attendees"), 1)

	def test_a_student_sees_only_their_own_attendance(self):
		attended = self._create(title="Attended")
		missed = self._create(title="Missed")
		frappe.set_user(self.instructor)
		save_offline_attendance(attended, [self.students[0]])

		def mine(user):
			frappe.set_user(user)
			result = get_my_attendance(self.batch)
			return {
				row["name"]: row["status"] for row in result["classes"] if row["name"] in (attended, missed)
			}

		self.assertEqual(mine(self.students[0]), {attended: "attended", missed: "missed"})
		self.assertEqual(mine(self.students[1]), {attended: "missed", missed: "missed"})
		for outsider in (self.outsider, self.ta):  # not enrolled: not even their own
			with self.subTest(user=outsider), self.assertRaises(frappe.PermissionError):
				mine(outsider)

	def test_homepages_list_running_and_later_classes_by_date_and_time(self):
		frappe.set_user(self.instructor)
		now = now_datetime()

		def make(title, start, minutes=60):
			return create_offline_class(
				self.batch, title, str(start.date()), start.strftime("%H:%M:%S"), minutes, "Asia/Kolkata"
			)["name"]

		later = make("Later", now + timedelta(hours=1))
		running = make("Running", now - timedelta(minutes=30))
		make("Ended", now - timedelta(hours=2))
		self.assertEqual([c.name for c in get_admin_live_classes(limit_page_length=50)][:2], [running, later])
		frappe.set_user(self.students[0])
		self.assertEqual([c.name for c in get_my_live_classes()], [running, later])

	def test_attendance_is_for_the_batchs_students_and_offline_classes_only(self):
		name = self._create()
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.ValidationError):
			save_offline_attendance(name, [self.outsider])
		frappe.db.set_value("LMS Live Class", name, "conferencing_provider", "Zoom")
		with self.assertRaises(frappe.ValidationError):
			save_offline_attendance(name, self.students)
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError):
			save_offline_attendance(name, [])

	def test_the_sheet_lists_the_batchs_students_by_roll_number(self):
		name = self._create()
		frappe.set_user(self.instructor)
		save_offline_attendance(name, [self.students[0]])
		sheet = get_offline_attendance(name)["students"]
		self.assertEqual(
			[(row["roll_number"], row["member"], row["present"]) for row in sheet],
			[
				("OC-01", self.students[1], False),
				("OC-02", self.students[0], True),
				(None, self.students[2], False),  # no roll number: last
			],
		)
		for user in (self.ta, self.outsider):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				get_offline_attendance(name)
