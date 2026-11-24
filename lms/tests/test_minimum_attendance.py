"""A batch's Minimum Attendance (%): the batch dashboard marks a student at risk who
attended fewer than that share of its held live classes (lms/lms/dashboard/batch.py)."""

import frappe
from frappe.utils import add_days, getdate, now_datetime

from lms.lms.dashboard.batch import get_batch_students
from lms.lms.test_helpers import BaseTestUtils


class TestMinimumAttendance(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("ma.instructor@example.com", "Ivo", "Teach", ["Course Creator"]).name
		cls.rarely = user("ma.rarely@example.com", "Ray", "Rare", ["LMS Student"]).name
		cls.mostly = user("ma.mostly@example.com", "Mo", "Most", ["LMS Student"]).name
		course = cls._create_course("MA Course", instructor=cls.instructor).name
		# Starts today: too new for the inactivity rule, so attendance alone decides.
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title="MA Batch", evaluator=None
		).name
		for student in (cls.rarely, cls.mostly):
			cls._create_batch_enrollment(student, cls.batch)
		yesterday = getdate(add_days(now_datetime(), -1))
		classes = [
			cls._seed(
				"LMS Live Class",
				title=f"MA Class {n}",
				batch_name=cls.batch,
				date=yesterday,
				time=f"{8 + 2 * n:02d}:00:00",
				duration=60,
				timezone="Asia/Kolkata",
				host=cls.instructor,
			)
			for n in range(4)
		]
		# 1 of 4 held classes (25%) and 3 of 4 (75%).
		for student, attended in ((cls.rarely, classes[:1]), (cls.mostly, classes[:3])):
			for live_class in attended:
				cls._seed(
					"LMS Live Class Participant",
					live_class=live_class,
					member=student,
					duration=50,
					joined_at=now_datetime(),
					left_at=now_datetime(),
				)

	@classmethod
	def _seed(cls, doctype, **fields):
		"""Write the row as stored, skipping the controller (as test_batch_dashboard_api does)."""
		doc = frappe.new_doc(doctype)
		doc.update(fields)
		doc.name = frappe.generate_hash(length=12)
		doc.db_insert()
		return doc.name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _at_risk(self, minimum=None):
		if minimum is not None:
			frappe.db.set_value("LMS Batch", self.batch, "minimum_attendance", minimum)
		frappe.set_user(self.instructor)
		return {row["member"] for row in get_batch_students(self.batch, stage="at_risk")["rows"]}

	def test_the_batchs_minimum_decides_who_is_at_risk(self):
		self.assertEqual(frappe.db.get_value("LMS Batch", self.batch, "minimum_attendance"), 50)
		self.assertEqual(self._at_risk(), {self.rarely})  # the default, 50%
		self.assertEqual(self._at_risk(80), {self.rarely, self.mostly})
		self.assertEqual(self._at_risk(75), {self.rarely})  # exactly the minimum is enough
		self.assertEqual(self._at_risk(0), set())

	def test_each_student_row_carries_the_minimum_for_the_red_attendance(self):
		self._at_risk(75)
		rows = get_batch_students(self.batch)["rows"]
		self.assertEqual({row["minimum_attendance"] for row in rows}, {75})

	def test_it_is_a_percentage(self):
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.minimum_attendance = 101
		with self.assertRaises(frappe.ValidationError):
			batch.save()
