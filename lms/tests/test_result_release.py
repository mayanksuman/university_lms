import frappe

from lms.lms.batch_assessment import QUIZ
from lms.lms.batches.assessments import get_assessments
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_submission,
	grade_submission,
	save_own_submission,
)
from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import get_own_attempts
from lms.lms.gradebook import get_my_marks
from lms.tests import test_batch_assessment as batches


class TestResultRelease(batches.BatchAssessmentCase):
	def setUp(self):
		super().setUp()
		self._create_batch_enrollment(self.other_student, self.batch)
		frappe.get_doc("User", self.instructor).add_roles("LMS Evaluator")
		self.names = {}
		for student in (self.student, self.other_student):
			frappe.set_user(student)
			self.names[student] = save_own_submission(self.assignment, "My work")

	def grade(self, student, status="Pass"):
		frappe.set_user(self.instructor)
		grade_submission(self.names[student], status, "Well done")

	def seen_by(self, student):
		frappe.set_user(student)
		(row,) = get_assessments(self.batch)
		(assessment,) = get_my_marks(self.batch)["assessments"]
		submission = get_submission(self.names[student])
		return submission.status, submission.comments, row["status"], assessment["in_play"]

	def notices(self, student):
		return frappe.get_all("Notification Log", {"for_user": student}, pluck="subject")

	def test_marks_and_notices_wait_for_the_whole_batch(self):
		self.grade(self.student)
		held = "Awaiting results"
		self.assertEqual(self.seen_by(self.student), (held, None, held, False))
		self.assertEqual(self.notices(self.student), [])
		frappe.set_user(self.instructor)
		self.assertEqual(get_submission(self.names[self.student]).status, "Pass")
		self.grade(self.other_student, "Fail")
		self.assertEqual(self.seen_by(self.student), ("Pass", "Well done", "Pass", True))
		self.assertEqual(len(self.notices(self.student)), 1)
		self.assertIn("are out", self.notices(self.student)[0])
		self.assertIn("left a comment", self.notices(self.other_student)[0])
		# A changed grade is between its grader and its learner.
		self.grade(self.other_student, "Pass")
		self.assertEqual(len(self.notices(self.student)), 1)

	def test_another_batch_and_who_did_not_submit_hold_nothing_up(self):
		frappe.set_user("Administrator")
		late = self._user("Late")
		self._create_batch_enrollment(late, self.batch)
		other = self.batch_of(late)
		frappe.db.set_value("LMS Assignment Submission", self.names[self.other_student], "batch", other)
		self.grade(self.student)
		self.assertEqual(self.seen_by(self.student)[0], "Pass")

	def test_quiz_scores_wait_for_open_ended_marking(self):
		frappe.set_user("Administrator")
		quiz = self._create_quiz(
			self._create_quiz_questions(), title=f"Quiz {frappe.generate_hash(length=6)}"
		).name
		batch = self.batch_of(self.student, self.other_student, doctype=QUIZ, name=quiz)
		waiting = {}
		for student in (self.student, self.other_student):
			doc = frappe.get_doc(
				doctype="LMS Quiz Submission",
				quiz=quiz,
				member=student,
				batch=batch,
				score=5,
				score_out_of=10,
				percentage=50,
			)
			doc.db_insert()
			waiting[student] = doc.name
		frappe.get_doc(
			doctype="LMS Quiz Result",
			parent=waiting[self.other_student],
			parenttype="LMS Quiz Submission",
			parentfield="result",
			question_type="Open Ended",
		).db_insert()
		frappe.set_user(self.student)
		(attempt,) = get_own_attempts(quiz)
		self.assertEqual((attempt.score, attempt.held), (None, True))
		frappe.db.set_value(
			"LMS Quiz Submission", waiting[self.other_student], "evaluated_on", frappe.utils.now_datetime()
		)
		(attempt,) = get_own_attempts(quiz)
		self.assertEqual((attempt.score, "held" in attempt, "batch" in attempt), (5, False, False))
