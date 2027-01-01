import frappe

from lms.tests import test_batch_assessment as batches


class TestBatchThumbnail(batches.BatchAssessmentCase):
	def test_a_batch_without_an_image_gets_a_color_once(self):
		batch = frappe.get_doc("LMS Batch", self.batch)
		color = batch.card_gradient
		self.assertTrue(color)
		batch.save()
		self.assertEqual(batch.card_gradient, color)
		batch.update({"meta_image": "/files/x.png", "card_gradient": None})
		batch.save()
		self.assertFalse(batch.card_gradient)
