import os

import frappe
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.utils import add_to_date, now_datetime, nowdate

from lms.command_palette import is_visible
from lms.lms.access.assessment import can_access_assessment
from lms.lms.access.submission import open_to_caller
from lms.lms.batch_assessment import save_batch_assessment_setting
from lms.lms.batch_watch import send_weekly_reports
from lms.lms.batches.announcements import get_announcements
from lms.lms.batches.assessments import get_assessments
from lms.lms.batches.details import get_batch_details
from lms.lms.catalog.batches import get_batches
from lms.lms.discussions.access import can_participate
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.lms.evaluation_reminders import running_on
from lms.lms.frozen_batch import FrozenBatchError, is_frozen
from lms.lms.gradebook import (
	freeze_batch,
	get_gradebook,
	get_my_marks,
	save_grade_groups,
	save_grading,
	window_closed,
)
from lms.lms.home.learner import _batches
from lms.lms.learner_access import can_read, get_readable_list
from lms.lms.offline_class import (
	create_offline_class,
	get_my_attendance,
	get_offline_attendance,
	save_offline_attendance,
)
from lms.tests import test_batch_assessment as batches
from lms.tests.test_assignment_attachment import make_pdf
from lms.tests.test_batch_assessment import ASSIGNMENT, HOUR
from lms.tests.test_gradebook import GRADES

SUBMISSION = "LMS Assignment Submission"


class FrozenBatchCase(batches.BatchAssessmentCase):
	"""A batch with a learner's work, a class and a discussion, that `freeze` grades and freezes."""

	def setUp(self):
		super().setUp()
		frappe.db.set_value(ASSIGNMENT, self.assignment, {"max_marks": 10, "type": "PDF"})
		self._create_enrollment(self.student, self.course)
		frappe.set_user(self.student)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		self.file = frappe.get_doc(
			{"doctype": "File", "file_name": "work.pdf", "is_private": 1, "content": make_pdf()}
		).insert(ignore_permissions=True)
		path = self.file.get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		self.submission = save_own_submission(self.assignment, assignment_attachment=self.file.file_url)
		frappe.set_user(self.instructor)
		start = add_to_date(now_datetime(), hours=-2)
		self.live_class = create_offline_class(
			self.batch, "Class 1", str(start.date()), start.strftime("%H:%M:%S"), 60, "Asia/Kolkata"
		)["name"]
		frappe.set_user("Administrator")
		self.topic = frappe.get_doc(
			{
				"doctype": "Discussion Topic",
				"title": "Hello",
				"reference_doctype": "LMS Batch",
				"reference_docname": self.batch,
			}
		).insert()

	def grade(self, status="Pass"):
		frappe.db.set_value(SUBMISSION, self.submission, {"status": status, "obtained_marks": 8})

	def finalize(self):
		frappe.set_user(self.instructor)
		row = frappe.db.get_value("LMS Assessment", {"parent": self.batch})
		save_grade_groups(self.batch, [{"name": "All", "weight": 100, "best_of": 0}], {row: "All"})
		save_grading(self.batch, GRADES, scale_method="Custom", finalize=True)

	def freeze(self):
		self.grade()
		self.finalize()
		freeze_batch(self.batch)


class TestFrozenBatch(FrozenBatchCase):
	def reaches(self, user, read, *args, **kwargs):
		"""What the user gets, or nothing when refused."""
		frappe.set_user(user)
		try:
			return read(*args, **kwargs)
		except frappe.PermissionError:
			return None
		finally:
			frappe.set_user("Administrator")

	def refused(self, user, change, *args, **kwargs):
		frappe.set_user(user)
		try:
			with self.assertRaises(FrozenBatchError):
				change(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def test_it_needs_a_final_scale_and_every_submission_graded(self):
		frappe.set_user(self.instructor)
		self.assertRaisesRegex(frappe.ValidationError, "Finalize", freeze_batch, self.batch)
		self.finalize()
		self.assertRaisesRegex(frappe.ValidationError, "must be graded", freeze_batch, self.batch)
		self.grade()
		frappe.db.set_value(SUBMISSION, self.submission, "auto_status", "Running")
		self.assertRaisesRegex(frappe.ValidationError, "must be graded", freeze_batch, self.batch)
		frappe.db.set_value(SUBMISSION, self.submission, "auto_status", None)
		for user in (self.ta, self.student):
			frappe.set_user(user)
			self.assertRaises(frappe.PermissionError, freeze_batch, self.batch)
		frappe.set_user(self.instructor)
		freeze_batch(self.batch)
		self.assertTrue(is_frozen(self.batch))
		self.assertTrue(get_gradebook(self.batch)["grading"]["frozen"])
		self.refused(self.instructor, freeze_batch, self.batch)

	def test_work_nobody_submitted_is_missed_once_its_window_closes(self):
		frappe.db.delete(SUBMISSION, {"name": self.submission})
		self.finalize()
		self.assertRaisesRegex(frappe.ValidationError, "must be graded", freeze_batch, self.batch)
		save_batch_assessment_setting(
			self.batch, ASSIGNMENT, self.assignment, schedule_end=now_datetime() - HOUR
		)
		self.assertTrue(window_closed(self.batch, ASSIGNMENT, self.assignment))
		freeze_batch(self.batch)

	def test_its_learners_and_graders_lose_it_and_its_editors_and_moderators_keep_it(self):
		names = lambda rows: [row["name"] for row in rows]  # noqa: E731
		doc = frappe.get_doc(SUBMISSION, self.submission)
		reads = {
			"page": lambda: get_batch_details(self.batch),
			"assessments": lambda: get_assessments(self.batch),
			"announcements": lambda: get_announcements(self.batch) == [],
			"discussion": lambda: can_participate("LMS Batch", self.batch),
			"topics": lambda: self.topic.name in get_readable_list("Discussion Topic", pluck="name"),
			"submission": lambda: can_read(SUBMISSION, self.submission),
			"submissions": lambda: self.submission in get_readable_list(SUBMISSION, pluck="name"),
			"class": lambda: can_read("LMS Live Class", self.live_class),
			"classes": lambda: self.live_class in get_readable_list("LMS Live Class", pluck="name"),
			"file": lambda: find_file_by_url(self.file.file_url),
		}
		everyone = {
			"Administrator": "editor",
			self.instructor: "editor",
			self.ta: "ta",
			self.student: "learner",
		}
		for user in everyone:
			for name, read in reads.items():
				with self.subTest("running", read=name, user=everyone[user]):
					self.assertTrue(self.reaches(user, read))
		self.freeze()
		for user, role in everyone.items():
			for name, read in reads.items():
				with self.subTest("frozen", read=name, user=role):
					self.assertEqual(bool(self.reaches(user, read)), role == "editor")
		self.assertNotIn(self.batch, names(self.reaches(self.student, get_batches, {"enrolled": 1})))
		self.assertIn(self.batch, names(self.reaches(self.instructor, get_batches, {"created": 1})))
		self.assertTrue(self.reaches(self.instructor, get_gradebook, self.batch))
		self.assertFalse(doc.is_new())

	def test_a_learner_reaches_nothing_of_it_from_elsewhere(self):
		self.assertTrue(self.reaches(self.student, get_my_marks, self.batch))
		self.assertTrue(self.reaches(self.student, get_my_attendance, self.batch))
		self.assertEqual(len(_batches(self.student)), 1)
		self.freeze()
		self.assertIsNone(self.reaches(self.student, get_my_marks, self.batch))
		self.assertIsNone(self.reaches(self.student, get_my_attendance, self.batch))
		self.assertEqual(_batches(self.student), [])
		row = {"doctype": "LMS Batch", "name": self.batch, "published": 1}
		self.assertFalse(self.reaches(self.student, is_visible, row, "LMS Batch", [], {}))
		table = frappe.qb.DocType(SUBMISSION)
		frappe.set_user(self.student)
		seen = (
			frappe.qb.from_(table).select(table.name).where(open_to_caller(table, SUBMISSION, self.student))
		)
		self.assertEqual(seen.run(), ())

	def test_a_second_upload_of_the_same_file_reopens_nothing(self):
		"""One left by a submission refused after the close shares the submitted file's address."""
		content = self.file.get_content()
		frappe.set_user(self.student)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		again = frappe.get_doc(
			{"doctype": "File", "file_name": "work.pdf", "is_private": 1, "content": content}
		).insert(ignore_permissions=True)
		self.assertEqual(again.file_url, self.file.file_url)
		self.assertIsNone(again.attached_to_name)
		self.assertTrue(again.is_downloadable())
		frappe.set_user("Administrator")
		dates = frappe.db.get_value("LMS Batch", self.batch, ["start_date", "end_date"], as_dict=True)
		yesterday = add_to_date(nowdate(), days=-1)
		frappe.db.set_value("LMS Batch", self.batch, {"start_date": yesterday, "end_date": yesterday})
		self.assertFalse(self.reaches(self.student, again.is_downloadable))
		frappe.db.set_value("LMS Batch", self.batch, dates)
		self.freeze()
		self.assertFalse(self.reaches(self.student, again.is_downloadable))
		self.assertFalse(self.reaches(self.student, find_file_by_url, again.file_url))

	def test_a_published_batch_leaves_the_public_page_and_list(self):
		frappe.db.set_value("LMS Batch", self.batch, "published", 1)
		listed = lambda: self.batch in [row["name"] for row in get_batches({"published": 1})]  # noqa: E731
		self.assertTrue(self.reaches(self.other_student, get_batch_details, self.batch))
		self.assertTrue(self.reaches(self.other_student, listed))
		self.freeze()
		self.assertFalse(self.reaches(self.other_student, get_batch_details, self.batch))
		self.assertFalse(self.reaches(self.other_student, listed))
		self.assertTrue(self.reaches("Administrator", listed))

	def test_it_lends_its_assessments_to_its_editors_alone(self):
		quiz = self._create_quiz(self._create_quiz_questions(), f"Q {self.batch}").name
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.append("assessment", {"assessment_type": "LMS Quiz", "assessment_name": quiz})
		batch.save()
		listed = lambda: quiz in frappe.get_list("LMS Quiz", pluck="name")  # noqa: E731
		for user in (self.instructor, self.ta, self.student):
			self.assertTrue(self.reaches(user, can_access_assessment, "LMS Quiz", quiz))
		self.assertTrue(self.reaches(self.ta, listed))
		self.freeze()
		self.assertTrue(self.reaches(self.instructor, can_access_assessment, "LMS Quiz", quiz))
		self.assertTrue(self.reaches(self.instructor, listed))
		for user in (self.ta, self.student):
			self.assertFalse(self.reaches(user, can_access_assessment, "LMS Quiz", quiz))
		self.assertFalse(self.reaches(self.ta, listed))
		later = self.batch_of(self.student, doctype="LMS Quiz", name=quiz)
		self.assertTrue(self.reaches(self.student, can_access_assessment, "LMS Quiz", quiz))
		self.assertFalse(is_frozen(later))

	def test_nothing_in_it_changes_for_anyone(self):
		self.freeze()
		frappe.set_user("Administrator")
		enrollment = frappe.db.get_value("LMS Batch Enrollment", {"batch": self.batch})
		saved = [
			("LMS Batch", self.batch, {"title": "New title"}),
			("LMS Batch", self.batch, {"frozen": 0}),
			("LMS Batch Enrollment", enrollment, {}),
			("LMS Live Class", self.live_class, {"title": "Moved"}),
			("LMS Batch Grading", self.batch, {"finalized": 0}),
			(SUBMISSION, self.submission, {"comments": "Better"}),
			("Discussion Topic", self.topic.name, {"title": "Bye"}),
		]
		for doctype, name, values in saved:
			with self.subTest(doctype, **values):
				doc = frappe.get_doc(doctype, name)
				doc.update(values)
				self.assertRaises(FrozenBatchError, doc.save)
		for doctype, name in {(row[0], row[1]) for row in saved} - {("LMS Batch", self.batch)}:
			with self.subTest("delete", doctype=doctype):
				self.assertRaises(FrozenBatchError, frappe.delete_doc, doctype, name)
		new = [
			{"doctype": "LMS Batch Enrollment", "batch": self.batch, "member": self.other_student},
			{"doctype": "LMS Batch Feedback", "batch": self.batch, "member": self.student},
			{"doctype": "Discussion Reply", "topic": self.topic.name, "reply": "<p>Hi</p>"},
			{"doctype": "LMS Live Class Participant", "live_class": self.live_class, "member": self.student},
		]
		for values in new:
			with self.subTest("new", doctype=values["doctype"]):
				self.assertRaises(FrozenBatchError, frappe.get_doc(values).insert)
		self.refused(self.instructor, save_batch_assessment_setting, self.batch, ASSIGNMENT, self.assignment)
		self.refused(self.instructor, save_offline_attendance, self.live_class, [enrollment], True)
		self.assertTrue(self.reaches(self.instructor, get_offline_attendance, self.live_class))

	def test_it_is_frozen_only_from_the_gradebook(self):
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.frozen = 1
		self.assertRaises(FrozenBatchError, batch.save)

	def test_a_repeater_works_in_the_new_batch_only(self):
		self._place_in_lesson(self.course, ASSIGNMENT, self.assignment)
		self.freeze()
		# The course still shows it, but work handed in there would be the frozen batch's again.
		frappe.db.set_value(ASSIGNMENT, self.assignment, "type", "Text")
		self.refused(self.student, save_own_submission, self.assignment, "<p>Again</p>")
		new = self.batch_of(self.student)
		frappe.set_user(self.student)
		again = save_own_submission(self.assignment, "<p>Again</p>")
		self.assertEqual(frappe.db.get_value(SUBMISSION, again, "batch"), new)
		self.assertNotEqual(again, self.submission)
		# A second record of the same file does not reopen the old one.
		self.assertIsNone(find_file_by_url(self.file.file_url))

	def test_no_reminders_or_reports_about_it(self):
		frappe.db.set_value("LMS Batch", self.batch, {"weekly_report": 1, "start_date": nowdate()})
		self.assertEqual(running_on({self.batch}, now_datetime()), {self.batch})
		self.freeze()
		self.assertEqual(running_on({self.batch}, now_datetime()), set())
		frappe.db.set_value("LMS Batch", {"name": ["!=", self.batch]}, "weekly_report", 0)
		frappe.db.delete("Email Queue")
		send_weekly_reports()
		self.assertFalse(frappe.db.count("Email Queue"))

	def test_deleting_it_takes_everything_of_it(self):
		self.freeze()
		for user in (self.ta, self.student):
			self.assertFalse(self.reaches(user, frappe.has_permission, "LMS Batch", "delete", self.batch))
		frappe.set_user(self.instructor)
		self.assertTrue(get_batch_details(self.batch)["can_delete"])
		frappe.delete_doc("LMS Batch", self.batch)
		for doctype, filters in {
			"LMS Batch": {"name": self.batch},
			"LMS Batch Enrollment": {"batch": self.batch},
			"LMS Batch Grading": {"batch": self.batch},
			"LMS Live Class": {"batch_name": self.batch},
			"Discussion Topic": {"name": self.topic.name},
			SUBMISSION: {"name": self.submission},
			"File": {"file_url": self.file.file_url},
		}.items():
			with self.subTest(doctype):
				self.assertFalse(frappe.db.exists(doctype, filters))

	def test_work_outlives_a_batch_that_was_not_frozen(self):
		frappe.delete_doc("LMS Batch", self.batch)
		self.assertTrue(frappe.db.exists(SUBMISSION, self.submission))
