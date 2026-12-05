"""Fork hooks in lms/lms/home.py: a batch's Graders see it on the staff home, and the
learner home lists batches before courses."""

import frappe

from lms.lms.home import admin_home, my_learning_home
from lms.lms.test_helpers import BaseTestUtils


class TestHomeBatches(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("hb.instructor@example.com", "Hal", "Instructor", ["Course Creator"]).name
		cls.ta = user("hb.ta@example.com", "Hana", "Assist", ["Batch Evaluator"]).name
		cls.outsider = user("hb.outsider@example.com", "Hil", "Out", ["Batch Evaluator"]).name
		cls._create_evaluator(cls.ta)
		course = cls._create_course("HB Course", instructor=cls.instructor).name
		cls.batch = cls._create_batch(course, instructor=cls.instructor, title="HB Batch", evaluator=cls.ta)
		cls.learner = user("hb.learner@example.com", "Lee", "Learner", ["LMS Student"]).name
		cls._create_batch_enrollment(cls.learner, cls.batch.name)
		# Enrolled in the course after the batch, so newest-first alone would list it first.
		cls._create_enrollment(cls.learner, course)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _home(self, user):
		frappe.set_user(user)
		return [item["name"] for item in admin_home()["items"] if item["type"] == "Batch"]

	def test_a_batch_shows_for_its_editor_and_grader_only(self):
		self.assertIn(self.batch.name, self._home(self.instructor))
		self.assertIn(self.batch.name, self._home(self.ta))
		# The Batch Evaluator role alone is not a batch of theirs.
		self.assertNotIn(self.batch.name, self._home(self.outsider))

	def test_the_learner_home_lists_batches_before_courses(self):
		frappe.set_user(self.learner)
		kinds = [item["type"] for item in my_learning_home()]
		self.assertEqual(kinds, sorted(kinds, key=lambda kind: kind != "Batch"))
		self.assertIn("Batch", kinds)
		self.assertIn("Course", kinds)
