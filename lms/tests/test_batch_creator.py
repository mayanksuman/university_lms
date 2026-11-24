"""Who may create a batch, and who it lists as instructor (lms/lms/batch_creator.py): instructors are the batch's Editors."""

import frappe
from frappe.utils import add_days, nowdate

from lms.lms.permissions import can_instruct_batch
from lms.lms.test_helpers import BaseTestUtils


class TestBatchCreator(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("bcr.instructor@example.com", "Ivy", "Instructor", ["Course Creator"]).name
		cls.colleague = user("bcr.colleague@example.com", "Cal", "Colleague", ["Course Creator"]).name
		cls.ta = user("bcr.ta@example.com", "Tia", "Assist", ["Batch Evaluator"]).name
		cls.moderator = user("bcr.moderator@example.com", "Mo", "Derator", ["Moderator"]).name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _make(self, user, title, instructors):
		frappe.set_user(user)
		batch = frappe.new_doc("LMS Batch")
		batch.update(
			{
				"title": title,
				"start_date": nowdate(),
				"end_date": add_days(nowdate(), 10),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"description": "d",
				"batch_details": "d",
				"instructors": [{"instructor": i} for i in instructors],
			}
		)
		return batch.insert()

	def _instructors(self, batch):
		return [row.instructor for row in batch.instructors]

	def test_an_instructors_batch_lists_them_and_stays_theirs(self):
		batch = self._make(self.instructor, "BCR For A Colleague", [self.colleague])
		self.assertEqual(self._instructors(batch), [self.colleague, self.instructor])
		self.assertTrue(can_instruct_batch(batch.name, user=self.instructor))

	def test_listing_themselves_adds_no_duplicate(self):
		batch = self._make(self.instructor, "BCR Self Listed", [self.instructor])
		self.assertEqual(self._instructors(batch), [self.instructor])

	def test_a_moderator_is_not_added(self):
		batch = self._make(self.moderator, "BCR By Moderator", [self.colleague])
		self.assertEqual(self._instructors(batch), [self.colleague])

	def test_a_batch_evaluator_cannot_create_a_batch(self):
		with self.assertRaises(frappe.PermissionError):
			self._make(self.ta, "BCR By TA", [self.colleague])

	def test_an_existing_batch_is_left_alone(self):
		batch = self._make(self.instructor, "BCR Edit Later", [self.instructor, self.colleague])
		batch.instructors = [row for row in batch.instructors if row.instructor == self.colleague]
		batch.save()
		self.assertEqual(self._instructors(batch), [self.colleague])

	def _insert(self, title, **values):
		"""As the New Batch form saves one (frappe.client.insert): no field defaults
		filled first, unlike frappe.new_doc, which puts a Select's first option in."""
		frappe.set_user(self.instructor)
		return frappe.get_doc(
			{
				"doctype": "LMS Batch",
				"title": title,
				"start_date": nowdate(),
				"end_date": add_days(nowdate(), 10),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"description": "d",
				"batch_details": "d",
				"instructors": [{"instructor": self.instructor}],
				**values,
			}
		).insert()

	def test_a_batch_without_an_image_gets_a_random_color_as_a_course_does(self):
		colors = frappe.get_meta("LMS Batch").get_field("card_gradient").options.split("\n")
		picked = {self._insert(f"BCR No Image {i}").card_gradient for i in range(12)}
		self.assertTrue(picked <= set(colors))
		self.assertGreater(len(picked), 1)  # random, not always the first option
		# A color chosen, or an image, is kept as it is.
		self.assertEqual(self._insert("BCR Teal", card_gradient="Teal").card_gradient, "Teal")
		self.assertFalse(self._insert("BCR With Image", meta_image="/files/b.png").card_gradient)
