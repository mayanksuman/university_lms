# fork: the TA site role (Batch Evaluator) alone reaches no batch: its dashboard,
# assessment settings, timetable, live classes, attendance and enrolments come only to
# the batch's own staff (can_author_batch: Graders, conductors, Editors, owner) and
# Moderators. And a quiz question is read only by its authors and the authors of a
# quiz using it, not by every Course Creator.
from unittest.mock import patch

import frappe
from frappe.utils import nowdate

from lms.lms.people import GRADER
from lms.lms.test_helpers import BaseTestUtils


class TestRoleAloneReachesNoBatch(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		country = patch("lms.lms.utils.get_country_code", return_value=None)
		country.start()
		cls.addClassCleanup(country.stop)
		h = frappe.generate_hash(length=6)
		user = cls._create_user
		cls.instructor = user(f"ra-ins-{h}@example.com", "Ina", "Teach", ["Course Creator"]).name
		cls.other_instructor = user(f"ra-oins-{h}@example.com", "Otto", "Teach", ["Course Creator"]).name
		cls.ta = user(f"ra-ta-{h}@example.com", "Tara", "Grades", ["Batch Evaluator"]).name
		cls.outsider_ta = user(f"ra-ota-{h}@example.com", "Olga", "Nobody", ["Batch Evaluator"]).name
		cls.student = user(f"ra-stu-{h}@example.com", "Sam", "Learns", ["LMS Student"]).name
		cls._create_evaluator(cls.instructor)
		course = cls._create_course(f"RA Course {h}", instructor=cls.instructor).name
		cls.mine = cls._batch(course, f"RA Mine {h}", graders=[cls.ta])
		cls.other = cls._batch(course, f"RA Other {h}", graders=[])
		cls._create_batch_enrollment(cls.student, cls.mine)
		cls._create_batch_enrollment(cls.student, cls.other)
		cls.classes = {batch: cls._live_class(batch) for batch in (cls.mine, cls.other)}

		frappe.set_user(cls.instructor)
		cls.question = frappe.get_doc(
			{"doctype": "LMS Question", "question": "2 + 2?", "type": "Choices", "option_1": "4",
			 "is_correct_1": 1, "option_2": "5"}
		).insert().name
		frappe.get_doc(
			{"doctype": "LMS Quiz", "title": f"RA Quiz {h}", "passing_percentage": 50, "questions": [{"question": cls.question, "marks": 1}]}
		).insert()
		frappe.set_user("Administrator")

	@classmethod
	def _batch(cls, course, title, graders):
		batch = cls._create_batch(course, instructor=cls.instructor, title=title, evaluator=cls.instructor)
		batch.reload()
		for member in graders:
			batch.append("people", {"member": member, "role": GRADER})
		batch.flags.ignore_validate = True
		batch.save()
		return batch.name

	@classmethod
	def _live_class(cls, batch):
		live_class = frappe.get_doc(
			{"doctype": "LMS Live Class", "batch_name": batch, "title": f"Class of {batch}", "host": cls.instructor,
			 "date": nowdate(), "time": "10:00:00", "duration": 60, "timezone": "Asia/Kolkata"}
		)
		live_class.name = frappe.generate_hash(length=10)
		live_class.db_insert()  # a fixture row: no conferencing account, no invites
		participant = frappe.get_doc(
			{"doctype": "LMS Live Class Participant", "live_class": live_class.name, "member": cls.student}
		)
		participant.name = frappe.generate_hash(length=10)
		participant.db_insert()
		return live_class.name

	def _as(self, user, fn, *args, **kwargs):
		frappe.set_user(user)
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def _refused(self, user, fn, *args, **kwargs):
		with self.assertRaises(frappe.PermissionError):
			self._as(user, fn, *args, **kwargs)

	def _listed(self, user, doctype, field):
		return set(self._as(user, frappe.get_list, doctype, pluck=field, limit_page_length=0))

	def test_the_batch_dashboard_and_settings_are_its_own_staffs(self):
		from lms.lms.batch_assessment import get_batch_assessment_settings
		from lms.lms.dashboard.batch import get_batch_dashboard_stats, get_batch_students
		from lms.lms.doctype.lms_batch.lms_batch import get_batch_timetable

		for fn in (get_batch_dashboard_stats, get_batch_students, get_batch_assessment_settings, get_batch_timetable):
			self._refused(self.outsider_ta, fn, self.mine)
			self._refused(self.ta, fn, self.other)
			self._as(self.ta, fn, self.mine)  # its Grader gets in

	def test_live_classes_and_attendance_are_the_batchs_own(self):
		mine, other = self.classes[self.mine], self.classes[self.other]
		self.assertFalse({mine, other} & self._listed(self.outsider_ta, "LMS Live Class", "name"))
		self.assertEqual({mine, other} & self._listed(self.ta, "LMS Live Class", "name"), {mine})
		self.assertFalse({mine, other} & self._listed(self.outsider_ta, "LMS Live Class Participant", "live_class"))
		self.assertEqual(
			{mine, other} & self._listed(self.ta, "LMS Live Class Participant", "live_class"), {mine}
		)
		row = frappe.db.get_value("LMS Live Class Participant", {"live_class": mine})
		doc = frappe.get_doc("LMS Live Class Participant", row)
		self.assertFalse(frappe.has_permission("LMS Live Class Participant", "write", doc, user=self.ta))
		self.assertFalse(frappe.has_permission("LMS Live Class Participant", "read", doc, user=self.outsider_ta))

	def test_enrolments_are_the_batchs_own(self):
		self.assertFalse({self.mine, self.other} & self._listed(self.outsider_ta, "LMS Batch Enrollment", "batch"))
		self.assertEqual(
			{self.mine, self.other} & self._listed(self.ta, "LMS Batch Enrollment", "batch"), {self.mine}
		)
		frappe.set_user(self.outsider_ta)
		try:
			with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
				frappe.get_doc({"doctype": "LMS Batch Enrollment", "member": self.ta, "batch": self.other}).insert()
		finally:
			frappe.set_user("Administrator")

	def test_a_question_is_read_by_its_authors_and_their_quizzes_only(self):
		self.assertNotIn(self.question, self._listed(self.other_instructor, "LMS Question", "name"))
		self._refused(self.other_instructor, frappe.get_attr("frappe.client.get"), "LMS Question", self.question)
		self.assertIn(self.question, self._listed(self.instructor, "LMS Question", "name"))
		self._as(self.instructor, frappe.get_attr("frappe.client.get"), "LMS Question", self.question)
