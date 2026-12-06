import io
import os
import zipfile
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms.assignment_attachment import upload_compressed_file
from lms.lms.grading_lock import grading_opens_on
from lms.lms.submission_grace import attach_archive, commit_archive, sha256
from lms.lms.test_helpers import BaseTestUtils


def zip_bytes(text: str) -> bytes:
	out = io.BytesIO()
	with zipfile.ZipFile(out, "w") as zf:
		zf.writestr("answer.txt", text)
	return out.getvalue()


class TestSubmissionGrace(BaseTestUtils):
	"""submit.py commits an archive's SHA-256 before the close; that very archive may
	then arrive, and be attached, up to 30 minutes after the commit."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("grace.student@example.com", "Grace", "Student", ["LMS Student"])
		cls.other = cls._create_user("grace.other@example.com", "Grace", "Other", ["LMS Student"])
		instructor = cls._create_user(
			"grace.instructor@example.com", "Grace", "Instructor", ["Course Creator"]
		)
		cls.assignment = cls._create_assignment(title="Submission Grace Assignment")
		frappe.db.set_value("LMS Assignment", cls.assignment.name, "type", "Assignment Kit")
		course = cls._create_course(title="Submission Grace Course", instructor=instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		for user in (cls.student, cls.other):
			cls._create_enrollment(user.name, course.name)

	def setUp(self):
		super().setUp()
		self._close_in(timedelta(hours=1))
		previous = getattr(frappe.local, "request", None)
		self.addCleanup(lambda: setattr(frappe.local, "request", previous))

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Assignment", self.assignment.name, "enable_scheduling", 0)
		super().tearDown()

	def _close_in(self, delta):
		frappe.db.set_value(
			"LMS Assignment",
			self.assignment.name,
			{
				"enable_scheduling": 1,
				"schedule_start": add_days(now_datetime(), -1),
				"schedule_end": now_datetime() + delta,
			},
		)

	def _commit(self, content, minutes_ago=10, user=None):
		"""A ticket issued `minutes_ago`, while the assignment was still open."""
		frappe.set_user(user or self.student.name)
		issued = now_datetime() - timedelta(minutes=minutes_ago)
		with patch("lms.lms.submission_grace.now_datetime", return_value=issued):
			return commit_archive(self.assignment.name, sha256(content))["ticket"]

	def _upload(self, content, ticket=None):
		frappe.set_user(self.student.name)
		data = {"file": (io.BytesIO(content), "work.zip")}
		frappe.local.request = Request(EnvironBuilder(method="POST", data=data).get_environ())
		file = upload_compressed_file(self.assignment.name, ticket)
		path = frappe.get_doc("File", file["name"]).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return file

	def _attach(self, file, ticket=None):
		frappe.set_user(self.student.name)
		return attach_archive(self.assignment.name, file["file_url"], ticket)

	def _files(self):
		return frappe.db.count("File", {"owner": self.student.name})

	def test_an_archive_committed_before_the_close_may_arrive_after_it(self):
		work = zip_bytes("finished at 11:57")
		ticket = self._commit(work)
		self._close_in(-timedelta(minutes=5))
		file = self._upload(work, ticket)
		self.assertEqual(file["sha256"], sha256(work))
		name = self._attach(file, ticket)
		self.assertEqual(
			frappe.db.get_value("LMS Assignment Submission", name, "assignment_attachment"), file["file_url"]
		)

	def test_the_same_ticket_carries_a_resend(self):
		work = zip_bytes("resent")
		ticket = self._commit(work)
		self._close_in(-timedelta(minutes=5))
		self._upload(work, ticket)
		self._attach(self._upload(work, ticket), ticket)

	def test_no_grace_without_a_valid_ticket(self):
		work = zip_bytes("late")
		committed = self._commit(work)
		cases = {
			"no ticket": (work, None),
			"changed archive": (zip_bytes("edited after the close"), committed),
			"older than 30 minutes": (work, self._commit(work, minutes_ago=35)),
			"another learner's": (work, self._commit(work, user=self.other.name)),
			"forged": (work, committed[:-4] + "0000"),
		}
		self._close_in(-timedelta(minutes=5))
		for case, (content, ticket) in cases.items():
			with self.subTest(case=case):
				before = self._files()
				with self.assertRaisesRegex(frappe.ValidationError, "ended"):
					self._upload(content, ticket)
				self.assertEqual(self._files(), before)

	def test_a_ticket_never_helps_attach_another_archive(self):
		work, other = zip_bytes("committed"), zip_bytes("uploaded in time, not committed")
		ticket = self._commit(work)
		file = self._upload(other)
		self._close_in(-timedelta(minutes=5))
		with self.assertRaisesRegex(frappe.ValidationError, "ended"):
			self._attach(file, ticket)

	def test_only_those_the_assignment_is_open_to_commit(self):
		# A site role alone doesn't open it: a TA of none of its batches.
		ta = self._create_user("grace.ta@example.com", "Grace", "Ta", ["Batch Evaluator"])
		frappe.set_user(ta.name)
		with self.assertRaises(frappe.PermissionError):
			commit_archive(self.assignment.name, sha256(b"x"))

	def test_nothing_is_committed_after_the_close(self):
		self._close_in(-timedelta(minutes=1))
		frappe.set_user(self.student.name)
		with self.assertRaisesRegex(frappe.ValidationError, "ended"):
			commit_archive(self.assignment.name, sha256(b"x"))

	def test_the_commit_says_when_the_archive_is_already_submitted(self):
		work = zip_bytes("submitted")
		self._attach(self._upload(work))
		frappe.set_user(self.student.name)
		self.assertTrue(commit_archive(self.assignment.name, sha256(work))["unchanged"])
		self.assertFalse(commit_archive(self.assignment.name, sha256(zip_bytes("new")))["unchanged"])
		self._close_in(-timedelta(minutes=1))
		self.assertTrue(commit_archive(self.assignment.name, sha256(work))["unchanged"])

	def test_grading_an_archive_opens_30_minutes_after_the_close(self):
		self._close_in(-timedelta(minutes=5))
		submission = {"assignment": self.assignment.name, "member": self.student.name}
		self.assertIsNotNone(grading_opens_on(submission))
		self._close_in(-timedelta(minutes=25))
		self.assertIsNotNone(grading_opens_on(submission))
		self._close_in(-timedelta(minutes=31))
		self.assertIsNone(grading_opens_on(submission))
