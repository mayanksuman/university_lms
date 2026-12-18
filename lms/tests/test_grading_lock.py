import json

import frappe
from frappe.utils import add_days, now_datetime

from lms.lms.grading import clear_evaluation, grade_submission
from lms.lms.grading_lock import get_grading_lock
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.batch_assessment_helpers import batch_with, set_batch_assessment

SUBMISSION = "LMS Assignment Submission"


class GradingLockCase(BaseTestUtils):
	"""spec-grading-lock.md. TAs and the instructor author the assignment, which
	gives each of them review access to its submissions."""

	MAX_MARKS = 20

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.ta_a = user("gl.ta.a@example.com", "Asha", "Assistant", ["Batch Evaluator"])
		cls.ta_b = user("gl.ta.b@example.com", "Bilal", "Assistant", ["Batch Evaluator"])
		cls.instructor = user("gl.instructor@example.com", "Ines", "Instructor", ["Course Creator"])
		cls.student = user("gl.student@example.com", "Gl", "Student", ["LMS Student"])
		cls.assignment = cls._create_assignment(title=f"Grading Lock Assignment {cls.MAX_MARKS}")
		cls.assignment.reload()
		cls.assignment.set("authors", [{"author": u.name} for u in (cls.ta_a, cls.ta_b, cls.instructor)])
		cls.assignment.save()
		course = cls._create_course(title="Grading Lock Course", instructor=cls.instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)
		# The assigned evaluator and the submission window are the batch's.
		cls.batch = batch_with(
			cls.assignment.name,
			[cls.student.name],
			f"Grading Lock Batch {cls.MAX_MARKS}",
			cls.instructor.name,
			graders=[cls.ta_a.name, cls.ta_b.name],
		)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		frappe.db.set_value(
			"LMS Assignment",
			self.assignment.name,
			{"max_marks": self.MAX_MARKS, "passing_percentage": 40},
		)
		frappe.set_user(self.student.name)
		doc = frappe.new_doc(SUBMISSION)
		doc.update({"assignment": self.assignment.name, "member": self.student.name, "answer": "answer"})
		self.name = doc.insert().name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _stored(self, field="evaluator"):
		return frappe.db.get_value(SUBMISSION, self.name, field)

	def _save(self, user, **values):
		frappe.set_user(user.name)
		doc = frappe.get_doc(SUBMISSION, self.name)
		doc.update(values)
		return doc.save()

	def _refused(self, action):
		with self.assertRaisesRegex(frappe.PermissionError, "graded by"):
			action()


class TestGradingLockWithMarks(GradingLockCase):
	def _grade(self, user, marks=12):
		frappe.set_user(user.name)
		return grade_submission(self.name, marks)

	def _clear(self, user):
		frappe.set_user(user.name)
		return clear_evaluation(self.name)

	def test_the_first_grade_records_the_session_user_whatever_the_client_sent(self):
		self._save(self.ta_a, evaluator=self.ta_b.name, comments="Starting")
		self.assertIsNone(self._stored())
		self._grade(self.ta_a)
		self.assertEqual(self._stored(), self.ta_a.name)
		self._save(self.ta_a, evaluator=self.ta_b.name)
		self.assertEqual(self._stored(), self.ta_a.name)

	def test_another_ta_can_change_nothing(self):
		self._grade(self.ta_a)
		self._refused(lambda: self._grade(self.ta_b, 15))
		self._refused(lambda: self._clear(self.ta_b))
		self._refused(lambda: self._save(self.ta_b, comments="Mine now"))
		annotations = json.dumps({"1": [{"type": "ink"}]})
		self._refused(
			lambda: frappe.client.set_value(SUBMISSION, self.name, "evaluator_annotations", annotations)
		)
		frappe.set_user("Administrator")
		self.assertEqual(
			(self._stored("obtained_marks"), self._stored("comments"), self._stored("evaluator_annotations")),
			(12, None, None),
		)

	def test_a_save_that_changes_no_evaluation_field_is_not_refused(self):
		self._grade(self.ta_a)
		self._save(self.ta_b)

	def test_the_grader_keeps_editing_and_can_clear(self):
		self._grade(self.ta_a)
		self._grade(self.ta_a, 15)
		self._save(self.ta_a, comments="Well argued")
		self._clear(self.ta_a)
		self.assertIsNone(self._stored())

	def test_an_instructor_edit_keeps_the_grader(self):
		self._grade(self.ta_a)
		self._grade(self.instructor, 18)
		self._save(self.instructor, comments="Raised the marks")
		self.assertEqual(self._stored(), self.ta_a.name)
		self._grade(self.ta_a, 17)
		self._refused(lambda: self._grade(self.ta_b, 10))

	def _notifications(self):
		frappe.set_user("Administrator")
		return frappe.get_all(
			"Notification Log",
			filters={"document_name": self.name, "for_user": self.student.name},
			order_by="creation asc",
			fields=["from_user", "subject"],
		)

	def test_the_learner_is_notified_of_a_grade_by_whoever_gave_it(self):
		self._grade(self.ta_a)
		self._grade(self.instructor, 18)
		last = self._notifications()[-1]
		self.assertEqual(last.from_user, self.instructor.name)
		self.assertIn("has been graded", last.subject)

	def test_a_comment_edit_notifies_nothing_and_a_clear_says_withdrawn(self):
		self._grade(self.ta_a)
		count = len(self._notifications())
		self._save(self.ta_a, comments="A typo fixed")
		self.assertEqual(len(self._notifications()), count)
		self._clear(self.ta_a)
		self.assertIn("has been withdrawn", self._notifications()[-1].subject)

	def test_an_instructor_clear_lets_another_ta_grade_and_lock_it(self):
		self._grade(self.ta_a)
		self._clear(self.instructor)
		self.assertIsNone(self._stored())
		self._grade(self.ta_b)
		self.assertEqual(self._stored(), self.ta_b.name)
		self._refused(lambda: self._grade(self.ta_a, 5))

	def test_an_instructor_graded_evaluation_opens_while_an_evaluator_is_assigned(self):
		self._grade(self.instructor)
		self.assertEqual(self._stored(), self.instructor.name)
		self._refused(lambda: self._grade(self.ta_a, 5))
		frappe.set_user("Administrator")
		set_batch_assessment(self.batch, self.assignment.name, assigned_evaluator=self.ta_b.name)
		self._grade(self.ta_a, 5)
		self.assertEqual(self._stored(), self.instructor.name)
		self._save(self.ta_b, comments="Also fine")
		frappe.set_user("Administrator")
		set_batch_assessment(self.batch, self.assignment.name, assigned_evaluator=None)
		self._refused(lambda: self._grade(self.ta_a, 6))

	def test_assigning_an_evaluator_doesnt_open_a_ta_graded_evaluation(self):
		self._grade(self.ta_a)
		frappe.set_user("Administrator")
		set_batch_assessment(self.batch, self.assignment.name, assigned_evaluator=self.ta_b.name)
		self._refused(lambda: self._grade(self.ta_b, 5))

	def test_a_learner_save_on_a_locked_submission_works_as_today(self):
		# The lock never refuses the learner; their graded answer is kept as graded
		# (keep_graded_attachment), so this save changes nothing they wrote.
		self._grade(self.ta_a)
		self._save(self.student)
		self.assertEqual(self._stored("answer"), "answer")
		self.assertEqual(self._stored(), self.ta_a.name)

	def test_a_legacy_graded_submission_without_a_grader_is_not_locked(self):
		frappe.set_user("Administrator")
		frappe.db.set_value(
			SUBMISSION, self.name, {"status": "Pass", "obtained_marks": 12, "evaluator": None}
		)
		self._grade(self.ta_b, 15)
		self.assertIsNone(self._stored())

	def test_the_panel_is_told_whether_it_is_locked(self):
		self._grade(self.ta_a)
		frappe.set_user(self.ta_b.name)
		self.assertEqual(
			get_grading_lock(self.name),
			{
				"locked": True,
				"grader_name": "Asha Assistant",
				"opens_on": None,
				"assigned_evaluator_name": None,
			},
		)
		frappe.set_user(self.ta_a.name)
		self.assertEqual(
			get_grading_lock(self.name),
			{"locked": False, "grader_name": None, "opens_on": None, "assigned_evaluator_name": None},
		)
		frappe.set_user(self.instructor.name)
		self.assertFalse(get_grading_lock(self.name)["locked"])
		self.assertEqual(get_grading_lock(self.name)["grader_name"], "Asha Assistant")
		frappe.set_user(self.student.name)
		with self.assertRaises(frappe.PermissionError):
			get_grading_lock(self.name)


class TestGradingOpensAtClose(GradingLockCase):
	"""Nobody grades while learners can still change their work."""

	def _close(self, days):
		frappe.set_user("Administrator")
		end = add_days(now_datetime(), days)
		set_batch_assessment(
			self.batch, self.assignment.name, schedule_start=add_days(end, -30), schedule_end=end
		)

	def test_no_grade_before_submissions_close_but_comments_are_fine(self):
		self._close(2)
		for user in (self.ta_a, self.instructor):
			with self.subTest(user=user.name):
				frappe.set_user(user.name)
				with self.assertRaisesRegex(frappe.ValidationError, "Grading opens"):
					grade_submission(self.name, 12)
		self._save(self.ta_a, comments="Early feedback")
		frappe.set_user(self.ta_a.name)
		self.assertTrue(get_grading_lock(self.name)["opens_on"])

	def test_grading_works_once_submissions_close(self):
		self._close(-1)
		frappe.set_user(self.ta_a.name)
		self.assertEqual(grade_submission(self.name, 12)["status"], "Pass")
		self.assertIsNone(get_grading_lock(self.name)["opens_on"])


class TestGradingLockWithoutMarks(GradingLockCase):
	"""max_marks = 0: the status dropdown grades and clears, through an ordinary save."""

	MAX_MARKS = 0

	def test_setting_pass_is_the_first_grading_and_not_graded_is_a_clear(self):
		self._save(self.ta_a, status="Pass")
		self.assertEqual(self._stored(), self.ta_a.name)
		self._refused(lambda: self._save(self.ta_b, status="Fail"))
		self._refused(lambda: self._save(self.ta_b, status="Not Graded"))
		self._save(self.ta_a, status="Fail")
		self.assertEqual(self._stored(), self.ta_a.name)
		self._save(self.instructor, status="Not Graded")
		self.assertIsNone(self._stored())
		self._save(self.ta_b, status="Pass")
		self.assertEqual(self._stored(), self.ta_b.name)
