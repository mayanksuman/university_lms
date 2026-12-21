from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime

from lms.lms.batch_assessment import (
	EXERCISE,
	QUIZ,
	ROW,
	evaluators_of,
	get_assigned_evaluator,
	get_batch_assessment_settings,
	get_my_window,
	save_batch_assessment_setting,
	search_graders,
)
from lms.lms.doctype.lms_quiz.lms_quiz import submit_quiz
from lms.lms.grading_lock import get_grading_lock
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_assignment, get_quiz_with_questions
from lms.patches.v2_0.batch_assessment_evaluators_to_list import execute as evaluators_to_list
from lms.patches.v2_0.move_assignment_settings_to_batches import execute as move_to_batches
from lms.tests.batch_assessment_helpers import batch_with, set_batch_assessment
from lms.tests.test_assignment_attachment import pdf_bytes

SUBMISSION = "LMS Assignment Submission"


class TestBatchAssessment(BaseTestUtils):
	"""An assessment's evaluators and submission window belong to each batch
	using it (lms/lms/batch_assessment.py); its batch's instructors set them."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.instructor = user("ba.instructor@example.com", "Ba", "Instructor", ["Course Creator"]).name
		cls.other_instructor = user("ba.other@example.com", "Bo", "Instructor", ["Course Creator"]).name
		cls.ta = user("ba.ta@example.com", "Ba", "Assistant", ["Batch Evaluator"]).name
		cls.other_ta = user("ba.other.ta@example.com", "Other", "Assistant", ["Batch Evaluator"]).name
		cls.student_a = user("ba.student.a@example.com", "Ana", "Learner", ["LMS Student"]).name
		cls.student_b = user("ba.student.b@example.com", "Ben", "Learner", ["LMS Student"]).name
		cls._require_no_moderators(cls.instructor, cls.other_instructor, cls.ta, cls.student_a)
		cls.assignment = cls._create_assignment(title="Batch Assignment Assignment").name
		cls.unlisted = cls._create_assignment(title="Batch Assignment Unlisted").name
		cls.batch_a = batch_with(cls.assignment, [cls.student_a], "Batch Assignment A", cls.instructor)
		cls.batch_b = batch_with(cls.assignment, [cls.student_b], "Batch Assignment B", cls.instructor)
		# The TA is batch A's Grader: the Batch Evaluator role alone reaches no batch.
		from lms.lms.people import GRADER

		batch = frappe.get_doc("LMS Batch", cls.batch_a)
		batch.append("people", {"member": cls.ta, "role": GRADER})
		batch.flags.ignore_validate = True
		batch.save()
		# A quiz marked automatically, an Open Ended quiz and a programming exercise, in batch A.
		cls.quiz = cls._create_quiz(cls._create_quiz_questions(), "Batch Assessment Quiz").name
		question = frappe.new_doc("LMS Question")
		question.update({"question": "Explain it.", "type": "Open Ended"})
		question.save()
		cls.open_question = question.name
		quiz = frappe.new_doc("LMS Quiz")
		quiz.update({"title": "Batch Assessment Open Quiz", "passing_percentage": 50})
		quiz.append("questions", {"question": question.name, "marks": 5})
		quiz.save()
		cls.open_quiz = quiz.name
		cls.exercise = cls._create_programming_exercise("Batch Assessment Exercise").name
		for doctype, name in ((QUIZ, cls.quiz), (QUIZ, cls.open_quiz), (EXERCISE, cls.exercise)):
			batch_with(name, [cls.student_a], "Batch Assignment A", cls.instructor, doctype=doctype)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _save(self, user, batch=None, doctype="LMS Assignment", name=None, **values):
		"""Save one assessment's settings as `user`; its row of the batch's settings."""
		frappe.set_user(user)
		name = name or self.assignment
		rows = save_batch_assessment_setting(batch or self.batch_a, doctype, name, **values)
		return next(row for row in rows if row["assessment_name"] == name)

	def _submit(self, member):
		frappe.set_user(member)
		doc = frappe.new_doc(SUBMISSION)
		doc.update({"assignment": self.assignment, "member": member, "answer": "answer"})
		return doc.insert().name

	def test_the_batch_instructor_sets_and_clears_them(self):
		start, end = "2026-01-01 09:00:00", "2026-01-08 09:00:00"
		row = self._save(self.instructor, evaluators=[self.ta], schedule_start=start, schedule_end=end)
		self.assertEqual(
			(row["assessment_type"], row["evaluators"], row["evaluator_name"]),
			("LMS Assignment", [self.ta], "Ba Assistant"),
		)
		self.assertEqual(str(row["schedule_end"]), end)
		row = self._save(self.instructor, evaluators=[], schedule_start="", schedule_end=None)
		self.assertEqual(
			[row[f] for f in ("evaluators", "schedule_start", "schedule_end")], [[], None, None]
		)

	def test_several_evaluators_share_the_label(self):
		row = self._save(self.instructor, evaluators=[self.ta, self.other_ta])
		self.assertEqual(row["evaluators"], [self.ta, self.other_ta])
		self.assertEqual(row["evaluator_name"], "Ba Assistant, Other Assistant")
		mine = self._submit(self.student_a)
		frappe.set_user(self.instructor)
		self.assertEqual(get_grading_lock(mine)["assigned_evaluator_name"], "Ba Assistant, Other Assistant")
		# A TA saving the close sends the evaluators back as they were: not a change.
		later = str(add_days(now_datetime(), 9)).split(".")[0]
		self._save(self.instructor, evaluators=[self.ta, self.other_ta], schedule_end=later)
		row = self._save(self.ta, evaluators=[self.ta, self.other_ta], schedule_end=later)
		self.assertEqual(row["evaluators"], [self.ta, self.other_ta])

	def test_a_ta_moves_only_an_open_assessments_close(self):
		frappe.set_user(self.instructor)
		self.assertTrue(
			all(row["can_edit"] and row["can_choose_evaluator"] for row in get_batch_assessment_settings(self.batch_a))
		)
		start = str(add_days(now_datetime(), -1)).split(".")[0]
		self._save(self.instructor, schedule_start=start, schedule_end=str(add_days(now_datetime(), 5)))
		# A TA (the Batch Evaluator role, on a published batch): any assessment still open.
		frappe.set_user(self.ta)
		editable = {
			row["assessment_name"]: row["can_edit"]
			for row in get_batch_assessment_settings(self.batch_a)
			if not row["can_choose_evaluator"]
		}
		self.assertEqual(
			editable,
			{self.assignment: True, self.quiz: True, self.open_quiz: True, self.exercise: True},
		)
		later = str(add_days(now_datetime(), 9)).split(".")[0]
		# Only the close moves: the opening they send is ignored, the evaluator refused.
		row = self._save(self.ta, schedule_start=None, schedule_end=later)
		self.assertEqual((str(row["schedule_start"]), str(row["schedule_end"])), (start, later))
		with self.assertRaises(frappe.PermissionError):
			self._save(self.ta, evaluators=[self.ta], schedule_end=later)
		with self.assertRaises(frappe.ValidationError):
			self._save(self.ta, schedule_end=None)
		row = self._save(self.ta, doctype=QUIZ, name=self.quiz, schedule_end=later)
		self.assertEqual(str(row["schedule_end"]), later)
		# Once it has closed, it is the instructors' again.
		self._save(self.instructor, schedule_start=start, schedule_end=str(add_days(now_datetime(), -1)))
		frappe.set_user(self.ta)
		row = next(r for r in get_batch_assessment_settings(self.batch_a) if r["assessment_name"] == self.assignment)
		self.assertFalse(row["can_edit"])
		with self.assertRaises(frappe.PermissionError):
			self._save(self.ta, schedule_end=later)
		for user in (self.other_instructor, self.student_a):
			with self.subTest(user=user):
				frappe.set_user(user)
				with self.assertRaises(frappe.PermissionError):
					get_batch_assessment_settings(self.batch_a)
				with self.assertRaises(frappe.PermissionError):
					self._save(user, schedule_end=later)

	def test_only_instructors_add_or_remove_the_batchs_assessments(self):
		# A TA tagged as the evaluator of the batch's course: they read the batch, and
		# only its instructors change it.
		self._create_evaluator(self.ta)
		frappe.db.set_value("Batch Course", {"parent": self.batch_a}, "evaluator", self.ta)
		frappe.set_user(self.ta)
		batch = frappe.get_doc("LMS Batch", self.batch_a)
		batch.append("assessment", {"assessment_type": "LMS Assignment", "assessment_name": self.unlisted})
		with self.assertRaises(frappe.PermissionError):
			batch.save()
		batch = frappe.get_doc("LMS Batch", self.batch_a)
		batch.assessment = batch.assessment[1:]
		with self.assertRaises(frappe.PermissionError):
			batch.save()
		frappe.set_user(self.instructor)
		batch = frappe.get_doc("LMS Batch", self.batch_a)
		batch.append("assessment", {"assessment_type": "LMS Assignment", "assessment_name": self.unlisted})
		batch.save()

	def test_what_can_be_saved(self):
		frappe.set_user(self.instructor)
		with self.assertRaisesRegex(frappe.ValidationError, "not part of this batch"):
			save_batch_assessment_setting(self.batch_a, "LMS Assignment", self.unlisted)
		with self.assertRaisesRegex(frappe.ValidationError, "can't grade"):
			self._save(self.instructor, evaluators=[self.student_a])
		with self.assertRaisesRegex(frappe.ValidationError, "close after they open"):
			self._save(
				self.instructor, schedule_start="2026-01-08 09:00:00", schedule_end="2026-01-01 09:00:00"
			)

	def test_each_batch_has_its_own_evaluator(self):
		self._save(self.instructor, evaluators=[self.ta])
		self._save(self.instructor, batch=self.batch_b, evaluators=[self.other_ta])
		mine, theirs = self._submit(self.student_a), self._submit(self.student_b)
		frappe.set_user(self.instructor)
		self.assertEqual(get_grading_lock(mine)["assigned_evaluator_name"], "Ba Assistant")
		self.assertEqual(get_grading_lock(theirs)["assigned_evaluator_name"], "Other Assistant")
		self._save(self.instructor, batch=self.batch_b, evaluators=[])
		self.assertIsNone(get_grading_lock(theirs)["assigned_evaluator_name"])

	def test_a_learner_submits_only_inside_their_batch_window(self):
		ended = add_days(now_datetime(), -1)
		set_batch_assessment(
			self.batch_a, self.assignment, schedule_start=add_days(ended, -7), schedule_end=ended
		)
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			self._submit(self.student_a)
		frappe.set_user(self.student_a)
		self.assertEqual(get_assignment(self.assignment)["schedule_block_reason"], "ended")
		theirs = self._submit(self.student_b)  # batch B has no window
		self.assertIsNone(get_assignment(self.assignment)["schedule_block_reason"])
		frappe.set_user(self.instructor)
		self.assertEqual(get_assignment(self.assignment)["enable_scheduling"], 0)
		self.assertEqual(get_assignment(self.assignment, submission=theirs)["enable_scheduling"], 0)

	def test_a_submission_refused_after_the_close_drops_its_upload(self):
		ended = add_days(now_datetime(), -1)
		set_batch_assessment(
			self.batch_a, self.assignment, schedule_start=add_days(ended, -7), schedule_end=ended
		)
		frappe.set_user(self.student_a)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		upload = frappe.get_doc(
			{"doctype": "File", "file_name": "late.pdf", "is_private": 1, "content": pdf_bytes()}
		).insert(ignore_permissions=True)
		doc = frappe.new_doc(SUBMISSION)
		doc.update({"assignment": self.assignment, "member": self.student_a, "assignment_attachment": upload.file_url})
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			doc.insert()
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("File", upload.name))  # until the request rolls back
		frappe.db.run_after_transaction_callbacks(frappe.db.after_rollback)
		self.assertFalse(frappe.db.exists("File", upload.name))

	def test_a_grader_sees_the_window_of_the_submissions_learner(self):
		mine = self._submit(self.student_a)
		ends = add_days(now_datetime(), 3)
		set_batch_assessment(
			self.batch_a, self.assignment, schedule_start=add_days(ends, -7), schedule_end=ends
		)
		frappe.set_user(self.instructor)
		payload = get_assignment(self.assignment, submission=mine)
		self.assertEqual((payload["enable_scheduling"], payload["schedule_end"]), (1, ends))

	def test_a_learner_in_two_batches_gets_the_named_ones_window(self):
		self._create_batch_enrollment(self.student_a, self.batch_b)
		now = now_datetime()
		set_batch_assessment(
			self.batch_a, self.assignment, schedule_start=add_days(now, -9), schedule_end=add_days(now, -2)
		)
		set_batch_assessment(
			self.batch_b, self.assignment, schedule_start=add_days(now, -1), schedule_end=add_days(now, 2)
		)
		with patch("lms.lms.submission_batch._request_hint", lambda: self.batch_a):
			with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
				self._submit(self.student_a)
		with patch("lms.lms.submission_batch._request_hint", lambda: self.batch_b):
			self.assertTrue(self._submit(self.student_a))

	def test_a_batch_window_overrides_the_assignments_own(self):
		ended = add_days(now_datetime(), -1)
		frappe.db.set_value(
			"LMS Assignment",
			self.assignment,
			{"enable_scheduling": 1, "schedule_start": add_days(ended, -7), "schedule_end": ended},
		)
		# Batch A sets no times: the assignment's window is in force.
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			self._submit(self.student_a)
		set_batch_assessment(self.batch_a, self.assignment, schedule_end=add_days(ended, 3))
		self.assertTrue(self._submit(self.student_a))
		frappe.set_user(self.student_a)
		self.assertIsNone(get_assignment(self.assignment)["schedule_block_reason"])
		# Someone in no batch using it, here the instructor, gets the assignment's own.
		frappe.set_user(self.instructor)
		self.assertEqual(get_assignment(self.assignment)["schedule_block_reason"], "ended")

	def test_the_picker_lists_only_users_who_can_grade(self):
		frappe.set_user(self.instructor)
		batch = {"batch": self.batch_a}
		names = [row[0] for row in search_graders("User", "ba.", page_len=50, filters=batch)]
		self.assertIn(self.ta, names)
		self.assertIn(self.instructor, names)
		self.assertNotIn(self.student_a, names)
		# Only those who reach the batch's work: other_ta is no Grader of it.
		self.assertNotIn(self.other_ta, names)
		for user in (self.student_a, self.ta, self.other_instructor):  # only its instructors search
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				search_graders("User", "", filters=batch)

	def test_the_patch_copies_the_assignments_evaluator_into_each_batch(self):
		if not frappe.db.has_column("LMS Assignment", "assigned_evaluator"):
			self.skipTest("a site from before the move still has the column; this one never had it")
		frappe.db.sql(
			"update `tabLMS Assignment` set assigned_evaluator = %s where name = %s",
			(self.ta, self.assignment),
		)
		move_to_batches()
		for batch in (self.batch_a, self.batch_b):
			row = frappe.db.get_value(
				ROW,
				{"batch": batch, "assessment_name": self.assignment},
				["name", "schedule_end"],
				as_dict=True,
			)
			# The window stays on the assignment, which a batch without times falls back to.
			self.assertEqual((evaluators_of([row.name]).get(row.name), row.schedule_end), ([self.ta], None))

	def test_the_patch_turns_a_settings_single_evaluator_into_a_list(self):
		if not frappe.db.has_column(ROW, "assigned_evaluator"):
			self.skipTest("this site never had the single evaluator column")
		name = set_batch_assessment(self.batch_a, self.assignment, evaluators=[])
		frappe.db.sql(f"update `tab{ROW}` set assigned_evaluator = %s where name = %s", (self.ta, name))
		evaluators_to_list()
		evaluators_to_list()  # twice: no second row
		self.assertEqual(evaluators_of([name])[name], [self.ta])

	def test_only_assessments_a_person_marks_take_an_evaluator(self):
		frappe.set_user(self.instructor)
		needs = {
			row["assessment_name"]: row["needs_evaluator"]
			for row in get_batch_assessment_settings(self.batch_a)
		}
		self.assertEqual(
			[needs[n] for n in (self.assignment, self.quiz, self.open_quiz, self.exercise)],
			[True, False, True, False],
		)
		for doctype, name in ((QUIZ, self.quiz), (EXERCISE, self.exercise)):
			with self.assertRaisesRegex(frappe.ValidationError, "marked automatically"):
				self._save(self.instructor, doctype=doctype, name=name, evaluators=[self.ta])
		self._save(self.instructor, doctype=QUIZ, name=self.open_quiz, evaluators=[self.ta])
		frappe.set_user(self.student_a)
		results = [
			{"question_name": self.open_question, "answer": ["Like so."], "marks": 0, "marks_out_of": 5}
		]
		submission = submit_quiz(self.open_quiz, frappe.as_json(results))["submission"]
		frappe.set_user(self.instructor)
		self.assertEqual(get_assigned_evaluator(submission), "Ba Assistant")

	def test_a_batch_window_overrides_a_quizs_own(self):
		now = now_datetime()
		frappe.db.set_value(
			"LMS Quiz",
			self.quiz,
			{"enable_scheduling": 1, "schedule_start": add_days(now, -9), "schedule_end": add_days(now, 9)},
		)
		self._save(self.instructor, doctype=QUIZ, name=self.quiz, schedule_end=str(add_days(now, -1)))
		frappe.set_user(self.student_a)
		payload = get_quiz_with_questions(self.quiz)["quiz"]
		self.assertEqual((payload["schedule_block_reason"], payload["questions"]), ("ended", []))
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			submit_quiz(self.quiz, "[]")
		# Not in batch A, here its author: the quiz's own window, open.
		frappe.set_user("Administrator")
		self.assertEqual(get_my_window(QUIZ, self.quiz)["schedule_block_reason"], None)
		# Someone the quiz isn't open to reads none of its windows.
		frappe.set_user(self.student_b)
		with self.assertRaises(frappe.PermissionError):
			get_my_window(QUIZ, self.quiz)

	def test_a_programming_exercise_takes_a_window_from_the_batch(self):
		frappe.set_user(self.student_a)
		self.assertEqual(get_my_window(EXERCISE, self.exercise)["enable_scheduling"], 0)
		ended = add_days(now_datetime(), -1)
		self._save(self.instructor, doctype=EXERCISE, name=self.exercise, schedule_end=str(ended))
		frappe.set_user(self.student_a)
		self.assertEqual(get_my_window(EXERCISE, self.exercise)["schedule_block_reason"], "ended")
		doc = frappe.new_doc("LMS Programming Exercise Submission")
		doc.update({"exercise": self.exercise, "member": self.student_a, "code": "print(1)"})
		doc.flags.graded_on_server = True  # as create_programming_exercise_submission saves it
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			doc.insert()
