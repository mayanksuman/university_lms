"""A submission belongs to the batch it was made in (lms.lms.submission_batch)."""

from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote

import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms.access.submission import can_review_submission
from lms.lms.batch_assessment import ASSIGNMENT, QUIZ
from lms.lms.batches.assessments import get_assessments
from lms.lms.dashboard.results import member_results
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_own_submission,
	grade_submission,
	save_own_submission,
)
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import (
	MaximumAttemptsExceededError,
	get_own_attempts,
)
from lms.lms.gradebook import learners_of, marks_in
from lms.lms.lessons.results import submission_meets_rule
from lms.lms.people import GRADER
from lms.lms.submission_batch import current_batch, get_batches_to_choose, mine
from lms.patches.v2_0 import set_submission_course_and_batch
from lms.tests.test_batch_assessment import BatchAssessmentCase
from lms.tests.test_helpers import submit_quiz_attempt

SUBMISSION = "LMS Assignment Submission"


class TestSubmissionBatch(BatchAssessmentCase):
	"""`self.batch` is last term's, run by `self.ta`; `repeat` enrolls the student in this term's,
	run by `self.other_ta`."""

	def repeat(self, doctype=ASSIGNMENT, name=None) -> str:
		frappe.set_user("Administrator")
		self.move(self.batch, -200, -100)
		new = self.batch_of(self.student, doctype=doctype, name=name)
		doc = frappe.get_doc("LMS Batch", new)
		doc.people = [row for row in doc.people if row.role != GRADER]
		doc.append("people", {"member": self.other_ta, "role": GRADER})
		doc.save()
		self.move(new, -1, 60)
		return new

	def come_from(self, batch) -> str:
		"""The student works from `batch`'s page for the rest of the test."""
		page = self.told(batch)
		page.start()
		self.addCleanup(page.stop)
		return batch

	def move(self, batch, start, end):
		today = frappe.utils.nowdate()
		dates = {"start_date": add_to_date(today, days=start), "end_date": add_to_date(today, days=end)}
		frappe.db.set_value("LMS Batch", batch, dates)

	def submit(self, text):
		frappe.set_user(self.student)
		return save_own_submission(self.assignment, text)

	def status_in(self, batch):
		frappe.set_user(self.student)
		return get_assessments(batch)[0].status

	def test_a_student_who_failed_submits_again_in_the_next_batch(self):
		earlier = self.submit("First try")
		frappe.set_user(self.ta)
		grade_submission(earlier, "Fail")
		new = self.come_from(self.repeat())
		frappe.set_user(self.student)
		self.assertIsNone(get_own_submission(self.assignment))  # the page offers a new one
		again = self.submit("Second try")
		self.assertNotEqual(again, earlier)
		self.assertEqual(
			frappe.get_all(
				SUBMISSION, {"name": ["in", [earlier, again]]}, ["batch", "status"], order_by="creation"
			),
			[{"batch": self.batch, "status": "Fail"}, {"batch": new, "status": "Not Graded"}],
		)
		# Still one per batch: saving again edits it.
		self.assertEqual(self.submit("Second try, edited"), again)
		with self.assertRaisesRegex(frappe.ValidationError, "already exists"):
			frappe.new_doc(SUBMISSION, assignment=self.assignment, member=self.student, answer="x").insert(
				ignore_permissions=True
			)

	def test_each_batch_shows_and_counts_only_its_own_work(self):
		earlier = self.submit("First try")
		frappe.set_user(self.ta)
		grade_submission(earlier, "Pass")
		new = self.repeat()
		self.assertEqual(self.status_in(new), "Not Attempted")
		self.assertEqual(self.status_in(self.batch), "Pass")
		frappe.set_user("Administrator")
		learners = learners_of(new)
		self.assertNotIn(self.student, marks_in(new, ASSIGNMENT, self.assignment, learners).by_member)
		self.assertIn(self.student, marks_in(self.batch, ASSIGNMENT, self.assignment, learners).by_member)
		key = ("assignment", self.assignment)
		seen = {
			batch: member_results([], [self.assignment], [], self.student, batch)[key]["status"]
			for batch in (self.batch, new)
		}
		self.assertEqual(seen, {self.batch: "passed", new: "not_attempted"})

	def test_the_new_batchs_ta_neither_reads_nor_grades_the_earlier_work(self):
		earlier = self.submit("First try")
		self.come_from(self.repeat())
		again = self.submit("Second try")
		for user, reviews in ((self.other_ta, again), (self.ta, earlier)):
			for name in (earlier, again):
				doc = frappe.get_doc(SUBMISSION, name)
				with self.subTest(user=user, earlier=name == earlier):
					self.assertEqual(
						can_review_submission(SUBMISSION, doc.as_dict(), user=user), name == reviews
					)
		frappe.set_user(self.other_ta)
		self.assertEqual(frappe.get_list(SUBMISSION, {"assignment": self.assignment}, pluck="name"), [again])
		with self.assertRaises(frappe.PermissionError):
			grade_submission(earlier, "Pass")

	def test_quiz_attempts_count_per_batch(self):
		frappe.set_user("Administrator")
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {frappe.generate_hash(length=6)}").name
		frappe.db.set_value("LMS Quiz", quiz, "max_attempts", 1)
		self.batch = self.batch_of(self.student, doctype=QUIZ, name=quiz)
		frappe.set_user(self.student)
		submit_quiz_attempt(quiz)
		with self.assertRaises(MaximumAttemptsExceededError):
			start_quiz_attempt(quiz)
		self.come_from(self.repeat(QUIZ, quiz))
		frappe.set_user(self.student)
		self.assertEqual(get_own_attempts(quiz), [])
		submit_quiz_attempt(quiz)
		self.assertEqual(len(get_own_attempts(quiz)), 1)
		with self.assertRaises(MaximumAttemptsExceededError):
			start_quiz_attempt(quiz)

	def test_an_attempt_left_open_in_the_earlier_batch_is_dropped(self):
		frappe.set_user("Administrator")
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {frappe.generate_hash(length=6)}").name
		self.batch = self.batch_of(self.student, doctype=QUIZ, name=quiz)
		frappe.set_user(self.student)
		start_quiz_attempt(quiz)
		self.assertTrue(start_quiz_attempt(quiz)["resumed"])
		last_term = {"creation": add_to_date(now_datetime(), days=-120)}
		frappe.db.set_value("LMS Quiz Attempt", {"quiz": quiz, "member": self.student}, last_term)
		self.come_from(self.repeat(QUIZ, quiz))
		frappe.set_user(self.student)
		self.assertFalse(start_quiz_attempt(quiz)["resumed"])
		self.assertTrue(start_quiz_attempt(quiz)["resumed"])

	def test_the_batch_whose_window_is_open_comes_first(self):
		new = self.repeat()
		pick = lambda: current_batch(ASSIGNMENT, self.assignment, self.student)  # noqa: E731
		self.assertEqual(pick(), new)
		frappe.set_user("Administrator")
		self.set(batch=new, schedule_end=now_datetime() - frappe.utils.datetime.timedelta(hours=1))
		self.assertEqual(pick(), self.batch)
		self.set(batch=self.batch, schedule_end=now_datetime() - frappe.utils.datetime.timedelta(hours=1))
		self.assertEqual(pick(), new)

	def test_work_no_batch_lists_has_no_batch(self):
		other = self._create_assignment(f"Unlisted {frappe.generate_hash(length=6)}").name
		self.assertIsNone(current_batch(ASSIGNMENT, other, self.student))

	def test_the_batch_whose_page_they_came_from_comes_first(self):
		new = self.repeat()
		frappe.set_user(self.student)
		pick = lambda: current_batch(ASSIGNMENT, self.assignment, self.student)  # noqa: E731
		for named, expected in ((self.batch, self.batch), (new, new), ("not-theirs", new)):
			request = SimpleNamespace(headers={"X-LMS-Batch": quote(named)})
			with self.subTest(named=named), patch.object(frappe, "request", request):
				self.assertEqual(pick(), expected)
		with patch.dict(frappe.form_dict, {"batch": self.batch}):  # the quiz page's beacon
			self.assertEqual(pick(), self.batch)
			frappe.set_user("Administrator")
			self.assertEqual(pick(), new)  # someone else's request says nothing about theirs

	def told(self, batch):
		# Not form_dict itself: set_user, in the helpers, clears it.
		return patch("lms.lms.submission_batch._named_in_request", lambda: batch)

	def test_work_in_several_batches_is_refused_until_the_request_names_one(self):
		new = self.repeat()
		for untold in (None, "", "not-theirs"):
			with self.subTest(batch=untold), self.told(untold):
				with self.assertRaisesRegex(frappe.ValidationError, "more than one of your batches"):
					self.submit("Whose?")
		for batch in (self.batch, new):
			with self.subTest(batch=batch), self.told(batch):
				self.assertEqual(frappe.db.get_value(SUBMISSION, self.submit("Mine"), "batch"), batch)
		with self.assertRaisesRegex(frappe.ValidationError, "more than one of your batches"):
			self.submit("Over which one?")

	def test_a_quiz_doesnt_start_until_told_the_batch(self):
		frappe.set_user("Administrator")
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {frappe.generate_hash(length=6)}").name
		self.batch = self.batch_of(self.student, doctype=QUIZ, name=quiz)
		new = self.repeat(QUIZ, quiz)
		frappe.set_user(self.student)
		with self.assertRaisesRegex(frappe.ValidationError, "more than one of your batches"):
			start_quiz_attempt(quiz)
		with self.told(new):
			self.assertTrue(start_quiz_attempt(quiz)["questions"])

	def test_the_page_is_given_the_batches_to_choose_between(self):
		frappe.set_user(self.student)
		self.assertEqual(get_batches_to_choose(ASSIGNMENT, self.assignment), [])
		new = self.repeat()
		frappe.set_user(self.student)
		found = [row.name for row in get_batches_to_choose(ASSIGNMENT, self.assignment)]
		self.assertEqual(found, [new, self.batch])

	def test_a_lesson_counts_the_current_batchs_work(self):
		earlier = self.submit("First try")
		frappe.set_user(self.ta)
		grade_submission(earlier, "Pass")
		counts = lambda: submission_meets_rule(  # noqa: E731
			SUBMISSION, mine(ASSIGNMENT, "assignment", self.assignment, self.student), "Passed"
		)
		self.assertTrue(counts())
		self.repeat()
		self.assertFalse(counts())

	def test_the_upgrade_keeps_each_submissions_batch(self):
		self.submit("First try")
		new = self.come_from(self.repeat())
		again = self.submit("Second try")
		frappe.set_user("Administrator")
		set_submission_course_and_batch.backfill(SUBMISSION)
		self.assertEqual(frappe.db.get_value(SUBMISSION, again, "batch"), new)
