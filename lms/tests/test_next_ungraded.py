import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms.grading_lock import next_ungraded_submission
from lms.lms.roles import Role
from lms.tests.batch_assessment_helpers import batch_with
from lms.tests.test_helpers import BaseTestUtils


class TestNextUngradedSubmission(BaseTestUtils):
	"""A grader's "Next" goes to the next ungraded submission of the same assignment
	from the same batch, by submission time, wrapping round."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.moderator = cls._create_user("next.moderator@example.com", "Next", "Moderator", [Role.MODERATOR])
		instructor = cls._create_user("next.instructor@example.com", "Next", "Instructor", [Role.INSTRUCTOR])
		cls.students = [
			cls._create_user(f"next.student{i}@example.com", "Next", f"Student{i}", []).name for i in range(5)
		]
		cls.assignment = cls._create_assignment(title="Next Ungraded Assignment")
		cls.other_assignment = cls._create_assignment(title="Next Ungraded Other Assignment")
		course = cls._create_course(title="Next Ungraded Course", instructor=instructor.name)
		for assignment in (cls.assignment, cls.other_assignment):
			cls._place_in_lesson(course.name, "LMS Assignment", assignment.name)
		for member in cls.students:
			cls._create_enrollment(member, course.name)
		# Students 0-3 in this batch, 4 in another.
		batch_with(cls.assignment.name, cls.students[:4], "Next Ungraded Batch", instructor.name)
		batch_with(cls.assignment.name, cls.students[4:], "Next Ungraded Other Batch", instructor.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _submit(self, member, minutes, status="Not Graded", assignment=None):
		doc = frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": (assignment or self.assignment).name,
				"member": member,
				"answer": "answer",
			}
		).insert()
		frappe.db.set_value(
			doc.doctype,
			doc.name,
			{"status": status, "creation": add_to_date(now_datetime(), minutes=minutes)},
			update_modified=False,
		)
		return doc.name

	def _next(self, submission, user=None):
		frappe.set_user(user or self.moderator.name)
		return next_ungraded_submission(submission)

	def test_it_goes_to_the_next_ungraded_in_the_batch_and_wraps_round(self):
		first = self._submit(self.students[0], 1)
		self._submit(self.students[1], 2, status="Pass")
		third = self._submit(self.students[2], 3)
		fourth = self._submit(self.students[3], 4)
		self._submit(self.students[4], 5)  # another batch
		self._submit(self.students[1], 6, assignment=self.other_assignment)
		self.assertEqual(self._next(first), third)
		self.assertEqual(self._next(third), fourth)
		self.assertEqual(self._next(fourth), first)

	def test_none_when_nothing_else_waits(self):
		only = self._submit(self.students[0], 1)
		self._submit(self.students[1], 2, status="Fail")
		self.assertIsNone(self._next(only))

	def test_a_learner_gets_nothing(self):
		mine = self._submit(self.students[0], 1)
		self._submit(self.students[1], 2)
		with self.assertRaises(frappe.PermissionError):
			self._next(mine, self.students[0])
