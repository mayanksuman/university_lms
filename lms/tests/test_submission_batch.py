"""Submissions belong to the batch they were made in (lms/lms/submission_batch.py)."""

import threading
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, now_datetime, nowdate

from lms.lms import gradebook, submission_batch
from lms.lms.people import GRADER
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.batch_assessment_helpers import set_batch_assessment
from lms.tests.test_coupon_redemption import THREAD_TIMEOUT, _delete_committed, _delete_committed_user

ASSIGNMENT_SUB = "LMS Assignment Submission"
QUIZ_SUB = "LMS Quiz Submission"
EXERCISE_SUB = "LMS Programming Exercise Submission"


class TestSubmissionBatch(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		h = frappe.generate_hash(length=6)
		self.h = h
		user = self._create_user
		self.instructor = user(f"sb-ins-{h}@example.com", "Ina", "Teach", ["Course Creator"]).name
		self.ta = user(f"sb-ta-{h}@example.com", "Tara", "Assist", ["Batch Evaluator"]).name
		self.ta2 = user(f"sb-ta2-{h}@example.com", "Theo", "Assist", ["Batch Evaluator"]).name
		self.old_ta = user(f"sb-oldta-{h}@example.com", "Olga", "Assist", ["Batch Evaluator"]).name
		self.learner = user(f"sb-learner-{h}@example.com", "Lea", "Repeat", ["LMS Student"]).name
		self.course = self._create_course(f"SB Course {h}", instructor=self.instructor).name
		self._create_evaluator(self.instructor)

		self.assignment = self._create_assignment(f"SB Assignment {h}").name
		self.kit = self._create_assignment(f"SB Kit {h}").name
		frappe.db.set_value(
			"LMS Assignment", self.kit, {"type": "Assignment Kit", "grading_method": "Automatic"}
		)
		self.choice_quiz = self._create_quiz(self._create_quiz_questions(), f"SB Choice Quiz {h}").name
		self.open_quiz, self.open_question = self._open_ended_quiz(f"SB Open Quiz {h}")
		self.exercise = self._create_programming_exercise(f"SB Exercise {h}").name
		self.items = [
			("LMS Assignment", self.assignment),
			("LMS Assignment", self.kit),
			("LMS Quiz", self.choice_quiz),
			("LMS Quiz", self.open_quiz),
			("LMS Programming Exercise", self.exercise),
		]
		self.old = self._batch(f"SB Old {h}", start=-200, end=-100, graders=[self.old_ta])
		self.new = self._batch(f"SB New {h}", start=-1, end=60, graders=[self.ta, self.ta2])

	# --- fixtures ---------------------------------------------------------------------

	def _open_ended_quiz(self, title):
		question = frappe.get_doc(
			{"doctype": "LMS Question", "question": "Why?", "type": "Open Ended"}
		).insert()
		quiz = frappe.get_doc(
			{
				"doctype": "LMS Quiz",
				"title": title,
				"passing_percentage": 50,
				"total_marks": 5,
				"questions": [{"question": question.name, "marks": 5}],
			}
		).insert()
		return quiz.name, question.name

	def _batch(self, title, start, end, graders):
		batch = self._create_batch(
			self.course, instructor=self.instructor, title=title, evaluator=self.instructor
		)
		batch.reload()
		batch.start_date, batch.end_date = add_days(nowdate(), start), add_days(nowdate(), end)
		for doctype, name in self.items:
			batch.append("assessment", {"assessment_type": doctype, "assessment_name": name})
		for user in graders:
			batch.append("people", {"member": user, "role": GRADER})
		batch.flags.ignore_validate = True
		batch.save()
		self._create_batch_enrollment(self.learner, batch.name)
		return batch.name

	def _freeze(self, batch):
		if not frappe.db.exists("LMS Batch Grading", batch):
			frappe.get_doc({"doctype": "LMS Batch Grading", "batch": batch}).insert(ignore_permissions=True)
		frappe.db.set_value("LMS Batch Grading", batch, "frozen", 1)

	def _submit(self, doctype, assessment, batch=None):
		"""A submission by the learner, made as Administrator; `batch` forces one."""
		frappe.set_user("Administrator")
		values = {"doctype": doctype, "member": self.learner, "batch": batch}
		if doctype == ASSIGNMENT_SUB:
			values.update(assignment=assessment, answer="Work", status="Not Graded")
		elif doctype == QUIZ_SUB:
			values.update(
				quiz=assessment,
				score_out_of=5,
				passing_percentage=50,
				result=[
					{
						"question_name": self.open_question if assessment == self.open_quiz else q,
						"answer": "x",
						"marks": 0,
						"marks_out_of": 5,
					}
					for q in (
						[self.open_question]
						if assessment == self.open_quiz
						else frappe.get_all(
							"LMS Quiz Question",
							{"parent": assessment, "parenttype": "LMS Quiz"},
							pluck="question",
						)[:1]
					)
				],
			)
		else:
			values.update(exercise=assessment, code="print(1)", status="Passed")
		doc = frappe.get_doc(values)
		doc.flags.graded_on_server = True
		doc.insert()
		frappe.db.set_value(doctype, doc.name, "owner", self.learner, update_modified=False)
		doc.reload()
		return doc

	def _can_read(self, doc, user):
		return frappe.has_permission(doc.doctype, "read", doc.name, user=user)

	def _listed(self, doctype, user):
		frappe.set_user(user)
		try:
			return set(frappe.get_list(doctype, pluck="name", limit_page_length=0))
		finally:
			frappe.set_user("Administrator")

	# --- which batch ------------------------------------------------------------------

	def test_a_new_submission_takes_the_learners_current_batch(self):
		self._freeze(self.old)
		doc = self._submit(ASSIGNMENT_SUB, self.assignment)
		self.assertEqual(doc.batch, self.new)

	def test_a_repeater_submits_again_in_the_new_batch(self):
		earlier = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.old)
		self._freeze(self.old)
		again = self._submit(ASSIGNMENT_SUB, self.assignment)  # no "already exists"
		self.assertEqual((earlier.batch, again.batch), (self.old, self.new))
		with self.assertRaises(frappe.ValidationError):
			self._submit(ASSIGNMENT_SUB, self.assignment)  # still one per batch

	def test_the_request_picks_between_two_running_batches(self):
		third = self._batch(f"SB Third {self.h}", start=-1, end=60, graders=[self.ta])
		frappe.local.form_dict["batch"] = third
		try:
			self.assertEqual(
				submission_batch.current_batch("LMS Assignment", self.assignment, self.learner), third
			)
		finally:
			frappe.local.form_dict.pop("batch", None)
		with self.assertRaises(frappe.ValidationError):
			self._submit(ASSIGNMENT_SUB, self.assignment, batch=f"not-a-batch-{self.h}")

	def test_a_batch_that_reopened_it_for_the_learner_wins(self):
		# Two running batches, both open; without a reopen the one that started last is picked.
		earlier = self._batch(f"SB Earlier {self.h}", start=-2, end=60, graders=[self.ta])
		pick = lambda: submission_batch.current_batch("LMS Assignment", self.assignment, self.learner)  # noqa: E731
		self.assertEqual(pick(), self.new)
		frappe.get_doc(
			{
				"doctype": "LMS Deadline Exemption",
				"batch": earlier,
				"member": self.learner,
				"assessment_type": "LMS Assignment",
				"assessment_name": self.assignment,
				"granted_by": self.instructor,
				"expires_on": add_to_date(now_datetime(), minutes=30),
			}
		).insert(ignore_permissions=True)
		self.assertEqual(pick(), earlier)

	# Both of setUp's batches are the learner's and neither is frozen: nothing may choose for them.

	def _told(self, batch):
		# Not form_dict itself: set_user, in the helpers, clears it.
		return patch.object(submission_batch, "_request_hint", lambda: batch)

	def test_work_in_several_batches_is_refused_until_the_request_names_one(self):
		for doctype, name in (
			(ASSIGNMENT_SUB, self.assignment),
			(QUIZ_SUB, self.choice_quiz),
			(EXERCISE_SUB, self.exercise),
		):
			for untold in (None, "", "not-theirs"):
				with self.subTest(doctype=doctype, batch=untold), self._told(untold):
					with self.assertRaisesRegex(frappe.ValidationError, "more than one of your batches"):
						self._submit(doctype, name)
			for batch in (self.old, self.new):
				with self.subTest(doctype=doctype, batch=batch), self._told(batch):
					self.assertEqual(self._submit(doctype, name).batch, batch)

	def test_a_quiz_doesnt_start_and_a_kit_isnt_built_until_told_the_batch(self):
		from lms.lms.assignment_kit.kit import with_batch
		from lms.lms.utils import get_quiz_with_questions

		frappe.set_user(self.learner)
		self.addCleanup(frappe.set_user, "Administrator")
		for start in (
			lambda: get_quiz_with_questions(self.choice_quiz),
			lambda: with_batch(b"", self.kit),
		):
			with self.assertRaisesRegex(frappe.ValidationError, "more than one of your batches"):
				start()
		with self._told(self.old):
			self.assertTrue(get_quiz_with_questions(self.choice_quiz)["questions_by_name"])

	def test_the_page_is_given_the_batches_to_choose_between(self):
		def choices():
			frappe.set_user(self.learner)
			found = submission_batch.get_batches_to_choose("LMS Assignment", self.assignment)
			frappe.set_user("Administrator")
			return [(row.name, row.title) for row in found]

		self.assertEqual(choices(), [(self.new, f"SB New {self.h}"), (self.old, f"SB Old {self.h}")])
		self._freeze(self.old)
		self.assertEqual(choices(), [])  # one left: nothing to ask

	def test_a_learner_whose_batches_are_all_frozen_is_refused(self):
		frappe.db.delete("LMS Batch Enrollment", {"batch": self.new, "member": self.learner})
		self._freeze(self.old)
		with self.assertRaises(frappe.PermissionError):
			self._submit(ASSIGNMENT_SUB, self.assignment)

	def test_work_on_an_assessment_no_batch_lists_has_no_batch(self):
		other = self._create_assignment(f"SB Unlisted {self.h}").name
		self.assertIsNone(self._submit(ASSIGNMENT_SUB, other).batch)

	def test_a_submissions_batch_never_changes(self):
		doc = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.old)
		doc.batch = self.new
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_an_exercise_resubmission_keeps_to_the_batch_window(self):
		from lms.lms.api import update_exercise_submission

		doc = self._submit(EXERCISE_SUB, self.exercise, batch=self.new)
		set_batch_assessment(
			self.new,
			self.exercise,
			doctype="LMS Programming Exercise",
			schedule_start=add_days(nowdate(), -10),
			schedule_end=add_days(nowdate(), -1),
		)
		frappe.set_user(self.learner)
		try:
			# Closed: refused by the window, before the code runs.
			with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
				update_exercise_submission(doc.name, "print(2)")
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(EXERCISE_SUB, doc.name, "code"), "print(1)")

	def test_a_kit_archive_is_compared_with_the_current_batchs_only(self):
		from lms.lms import submission_grace

		archive = frappe.get_doc(
			{"doctype": "File", "file_name": f"kit-{self.h}.tar.gz", "content": b"work", "is_private": 1}
		).insert(ignore_permissions=True)
		frappe.db.set_value("File", archive.name, "owner", self.learner, update_modified=False)
		earlier = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.old)
		frappe.db.set_value(ASSIGNMENT_SUB, earlier.name, "assignment_attachment", archive.file_url)
		self._freeze(self.old)
		frappe.set_user(self.learner)
		try:
			# The earlier batch's archive isn't "unchanged": submit.py must send it to the new batch.
			self.assertIsNone(submission_grace._attached_sha256(self.assignment))
		finally:
			frappe.set_user("Administrator")
		current = self._submit(ASSIGNMENT_SUB, self.assignment)
		frappe.db.set_value(ASSIGNMENT_SUB, current.name, "assignment_attachment", archive.file_url)
		frappe.set_user(self.learner)
		try:
			self.assertEqual(
				submission_grace._attached_sha256(self.assignment), submission_grace.sha256(b"work")
			)
		finally:
			frappe.set_user("Administrator")

	def test_quiz_attempts_count_per_batch(self):
		frappe.db.set_value("LMS Quiz", self.choice_quiz, "max_attempts", 1)
		self._submit(QUIZ_SUB, self.choice_quiz, batch=self.old)
		self._freeze(self.old)
		self.assertEqual(self._submit(QUIZ_SUB, self.choice_quiz).batch, self.new)

	# --- frozen work and marks --------------------------------------------------------

	def test_work_in_a_frozen_batch_cant_change_but_the_new_batchs_can(self):
		earlier = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.old)
		self._freeze(self.old)
		earlier.reload()
		earlier.answer = "Changed"
		with self.assertRaises(frappe.ValidationError):
			earlier.save()
		again = self._submit(ASSIGNMENT_SUB, self.assignment)
		again.answer = "Changed"
		again.save()

	def test_the_gradebook_reads_marks_by_assessment_batch_and_member(self):
		earlier = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.old)
		frappe.db.set_value(ASSIGNMENT_SUB, earlier.name, {"status": "Pass", "obtained_marks": 9})
		new_marks = gradebook.assessment_marks("LMS Assignment", self.assignment, [self.learner], self.new)
		self.assertEqual(new_marks[self.learner]["state"], "none")
		old_marks = gradebook.assessment_marks("LMS Assignment", self.assignment, [self.learner], self.old)
		self.assertEqual(old_marks[self.learner]["state"], "graded")

	# --- who sees what ----------------------------------------------------------------

	def test_a_ta_sees_only_their_current_batchs_work(self):
		earlier = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.old)
		current = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.new)
		self.assertFalse(self._can_read(earlier, self.ta))  # not their batch
		self.assertTrue(self._can_read(current, self.ta))
		self.assertTrue(self._can_read(earlier, self.old_ta))
		self._freeze(self.old)
		self.assertFalse(self._can_read(earlier, self.old_ta))  # their batch is frozen now
		self.assertTrue(self._can_read(earlier, self.instructor))  # instructors keep it
		listed = self._listed(ASSIGNMENT_SUB, self.ta)
		self.assertIn(current.name, listed)
		self.assertNotIn(earlier.name, listed)

	def test_a_ta_cant_grade_another_batchs_submission(self):
		from lms.lms.grading import grade_submission

		frappe.db.set_value("LMS Assignment", self.assignment, "max_marks", 10)
		earlier = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.old)
		frappe.set_user(self.ta)
		try:
			with self.assertRaises(frappe.PermissionError):
				grade_submission(earlier.name, obtained_marks=5)
		finally:
			frappe.set_user("Administrator")

	def test_a_ta_reads_all_their_batchs_work_and_changes_only_what_a_person_grades(self):
		subs = {
			"assignment": self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.new),
			"open quiz": self._submit(QUIZ_SUB, self.open_quiz, batch=self.new),
			"choice quiz": self._submit(QUIZ_SUB, self.choice_quiz, batch=self.new),
			"exercise": self._submit(EXERCISE_SUB, self.exercise, batch=self.new),
			"automatic kit": self._submit(ASSIGNMENT_SUB, self.kit, batch=self.new),
		}
		self.assertTrue(all(self._can_read(doc, self.ta) for doc in subs.values()))
		self.assertTrue(all(self._can_read(doc, self.instructor) for doc in subs.values()))
		listed = self._listed(QUIZ_SUB, self.ta) | self._listed(EXERCISE_SUB, self.ta)
		listed |= self._listed(ASSIGNMENT_SUB, self.ta)
		self.assertLessEqual({doc.name for doc in subs.values()}, listed)
		changes = {
			label
			for label, doc in subs.items()
			if frappe.has_permission(doc.doctype, "write", doc.name, user=self.ta)
		}
		self.assertEqual(changes, {"assignment"})  # an open quiz is marked through its own path

	def test_every_grader_sees_work_whoever_is_its_named_evaluator(self):
		# The named evaluator only says whose job it is.
		doc = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.new)
		set_batch_assessment(self.new, self.assignment, evaluators=[self.ta2])
		for ta in (self.ta, self.ta2):
			self.assertTrue(self._can_read(doc, ta))
			self.assertIn(doc.name, self._listed(ASSIGNMENT_SUB, ta))

	def test_a_learner_loses_their_frozen_batchs_work(self):
		earlier = self._submit(QUIZ_SUB, self.choice_quiz, batch=self.old)
		self._freeze(self.old)
		current = self._submit(QUIZ_SUB, self.choice_quiz)
		listed = self._listed(QUIZ_SUB, self.learner)
		self.assertIn(current.name, listed)
		self.assertNotIn(earlier.name, listed)
		self.assertFalse(self._can_read(earlier, self.learner))  # not by its link either
		self.assertTrue(self._can_read(current, self.learner))

	# --- existing rows ----------------------------------------------------------------

	def test_the_patch_gives_existing_submissions_their_batch(self):
		from lms.patches.v2_0 import set_submission_batch

		doc = self._submit(ASSIGNMENT_SUB, self.assignment, batch=self.new)
		frappe.db.set_value(ASSIGNMENT_SUB, doc.name, {"batch": None, "creation": add_days(nowdate(), -150)})
		set_submission_batch.execute()
		self.assertEqual(frappe.db.get_value(ASSIGNMENT_SUB, doc.name, "batch"), self.old)

	# --- a frozen batch is over ----------------------------------------------------------

	def test_a_frozen_batch_is_its_instructors_only(self):
		from lms.lms.utils import can_view_batch, get_batches

		self._freeze(self.old)
		frappe.set_user(self.learner)
		try:
			self.assertFalse(can_view_batch(self.old))
			self.assertTrue(can_view_batch(self.new))
			listed = {b.name for b in get_batches(filters={"enrolled": 1}, limit_page_length=0)}
			self.assertEqual(listed & {self.old, self.new}, {self.new})
			with self.assertRaises(frappe.PermissionError):
				gradebook.get_my_marks(self.old)
		finally:
			frappe.set_user("Administrator")
		self.assertFalse(frappe.has_permission("LMS Batch", "read", self.old, user=self.learner))
		self.assertNotIn(self.old, self._listed("LMS Batch", self.learner))
		self.assertFalse(frappe.has_permission("LMS Batch", "read", self.old, user=self.old_ta))
		self.assertNotIn(self.old, self._listed("LMS Batch", self.old_ta))
		self.assertTrue(frappe.has_permission("LMS Batch", "read", self.old, user=self.instructor))
		self.assertIn(self.old, self._listed("LMS Batch", self.instructor))


class TestOneAssignmentSubmissionPerBatch(BaseTestUtils):
	"""Two saves of a learner's assignment at once (submit.py run twice, two tabs), each on
	its own connection and each having read before either saves. They commit, so this
	skips BaseTestUtils' savepoint and cleans up itself."""

	def setUp(self):
		super(BaseTestUtils, self).setUp()
		h = frappe.generate_hash(length=6)
		self.learner = self._create_user(f"race-{h}@example.com", "Rae", "Twice", ["LMS Student"]).name
		self.assignment = self._create_assignment(f"Race Assignment {h}").name
		frappe.db.commit()  # nosemgrep: the workers' connections must see the fixtures

	def tearDown(self):
		for name in frappe.get_all(ASSIGNMENT_SUB, {"assignment": self.assignment}, pluck="name"):
			_delete_committed(ASSIGNMENT_SUB, name)
		_delete_committed("LMS Assignment", self.assignment)
		_delete_committed_user(self.learner)
		frappe.db.commit()  # nosemgrep
		super(BaseTestUtils, self).tearDown()

	def test_two_saves_at_once_make_one_submission(self):
		site, outcomes = frappe.local.site, []
		have_read = threading.Barrier(2)

		def save():
			try:
				frappe.init(site=site)
				frappe.connect()
				try:
					frappe.set_user("Administrator")
					# The request's snapshot, taken before the other save commits.
					frappe.db.count(ASSIGNMENT_SUB, {"assignment": self.assignment})
					have_read.wait(timeout=THREAD_TIMEOUT)
					values = {"assignment": self.assignment, "member": self.learner, "answer": "Work"}
					frappe.get_doc({"doctype": ASSIGNMENT_SUB, **values}).insert()
					frappe.db.commit()  # nosemgrep
					outcomes.append("saved")
				finally:
					frappe.destroy()
			except submission_batch.DuplicateSubmissionError:
				outcomes.append("refused")
			except Exception as e:  # surfaced in the assertion
				outcomes.append(repr(e))
				have_read.abort()

		threads = [threading.Thread(target=save) for _ in range(2)]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join(timeout=THREAD_TIMEOUT)
			self.assertFalse(thread.is_alive(), "a save did not finish")
		self.assertEqual(sorted(outcomes), ["refused", "saved"])
		self.assertEqual(frappe.db.count(ASSIGNMENT_SUB, {"assignment": self.assignment}), 1)
