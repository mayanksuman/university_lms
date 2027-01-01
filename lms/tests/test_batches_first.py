import frappe

from lms.lms.home.admin import admin_home
from lms.lms.home.learner import my_learning_home
from lms.tests import test_batch_assessment as batches


class TestBatchesFirst(batches.BatchAssessmentCase):
	def test_a_batchs_graders_see_it_on_their_home(self):
		for user, sees in ((self.instructor, True), (self.ta, True), (self.other_ta, False)):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(self.batch in [item["name"] for item in admin_home()["items"]], sees)

	def test_the_learner_home_lists_batches_before_a_newer_course(self):
		self._create_enrollment(self.student, self.course)
		frappe.set_user(self.student)
		kinds = [item["type"] for item in my_learning_home()]
		self.assertEqual(kinds, sorted(kinds))
		self.assertEqual(set(kinds), {"Batch", "Course"})
