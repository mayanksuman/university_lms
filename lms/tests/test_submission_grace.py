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
from lms.lms.submission_grace import ReplacedRunError, _ticket, attach_archive, commit_archive, sha256
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.batch_assessment_helpers import batch_with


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
		frappe.cache.delete_keys("lms:submit_py_run:")  # Redis outlives each test's rollback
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

	def _upload(self, content, ticket=None, batch=None):
		frappe.set_user(self.student.name)
		data = {"file": (io.BytesIO(content), "work.zip")}
		frappe.local.request = Request(EnvironBuilder(method="POST", data=data).get_environ())
		file = self._in(batch, upload_compressed_file, self.assignment.name, ticket)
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

	def test_a_second_run_at_once_updates_the_first_runs_submission(self):
		from lms.lms import submission_batch

		first = self._attach(self._upload(zip_bytes("first")))
		second = self._upload(zip_bytes("second"))
		# The second run looked for a submission before the first run's was committed.
		real, calls = submission_batch.mine, []

		def stale(*args, **kwargs):
			calls.append(1)
			filters = real(*args, **kwargs)
			return filters | {"name": "not-committed-yet"} if len(calls) == 1 else filters

		# The real rollback is the request's; here it would undo the test's fixtures.
		with patch.object(submission_batch, "mine", stale), patch.object(frappe.db, "rollback") as rollback:
			name = self._attach(second)
		self.assertEqual((name, rollback.call_count), (first, 1))
		submissions = frappe.get_all(
			"LMS Assignment Submission",
			{"assignment": self.assignment.name, "member": self.student.name},
			pluck="assignment_attachment",
		)
		self.assertEqual(submissions, [second["file_url"]])

	def test_an_older_run_finishing_last_leaves_the_newer_upload(self):
		from lms.lms import submission_batch

		older = self._upload(zip_bytes("older"))
		newer = self._upload(zip_bytes("newer"))
		first = self._attach(newer)  # the newer run's save got in first
		real, calls = submission_batch.mine, []

		def stale(*args, **kwargs):
			calls.append(1)
			filters = real(*args, **kwargs)
			return filters | {"name": "not-committed-yet"} if len(calls) == 1 else filters

		with patch.object(submission_batch, "mine", stale), patch.object(frappe.db, "rollback"):
			name = self._attach(older)
		self.assertEqual(name, first)
		self.assertEqual(
			frappe.db.get_value("LMS Assignment Submission", first, "assignment_attachment"),
			newer["file_url"],
		)

	# --- a newer submit.py run stops an older one -----------------------------------------

	def _submission(self):
		return frappe.db.get_value(
			"LMS Assignment Submission",
			{"assignment": self.assignment.name, "member": self.student.name},
			"assignment_attachment",
		)

	def test_a_newer_run_stops_an_older_runs_upload(self):
		old, new = zip_bytes("old"), zip_bytes("new")
		old_ticket = self._commit(old, minutes_ago=0)
		new_ticket = self._commit(new, minutes_ago=0)  # run again while the old upload was arriving
		files = self._files()
		with self.assertRaises(ReplacedRunError):
			self._upload(old, old_ticket)
		self.assertEqual(self._files(), files)  # not stored
		file = self._upload(new, new_ticket)
		self._attach(file, new_ticket)
		self.assertEqual(self._submission(), file["file_url"])

	def test_a_newer_run_stops_an_older_runs_attach_and_drops_its_upload(self):
		old, new = zip_bytes("old"), zip_bytes("new")
		old_ticket = self._commit(old, minutes_ago=0)
		old_file = self._upload(old, old_ticket)
		new_ticket = self._commit(new, minutes_ago=0)
		# The real rollback is the request's; here it would undo the test's fixtures.
		with patch.object(frappe.db, "rollback"), patch.object(frappe.db, "commit"):
			with self.assertRaises(ReplacedRunError):
				self._attach(old_file, old_ticket)
		self.assertFalse(frappe.db.exists("File", old_file["name"]))
		self.assertIsNone(self._submission())
		new_file = self._upload(new, new_ticket)
		self._attach(new_file, new_ticket)
		self.assertEqual(self._submission(), new_file["file_url"])

	def test_a_run_that_finds_its_archive_already_in_stops_an_older_one(self):
		current, older = zip_bytes("current"), zip_bytes("older")
		self._attach(self._upload(current, self._commit(current, minutes_ago=0)))
		old_ticket = self._commit(older, minutes_ago=0)
		old_file = self._upload(older, old_ticket)
		frappe.set_user(self.student.name)
		self.assertTrue(commit_archive(self.assignment.name, sha256(current))["unchanged"])
		with patch.object(frappe.db, "rollback"), patch.object(frappe.db, "commit"):
			with self.assertRaises(ReplacedRunError):
				self._attach(old_file, old_ticket)
		frappe.set_user("Administrator")
		self.assertNotEqual(self._submission(), old_file["file_url"])

	def test_a_rerun_after_the_close_with_its_saved_ticket_is_not_stopped(self):
		work = zip_bytes("finished at 11:57")
		ticket = self._commit(work)
		self._close_in(-timedelta(minutes=5))
		frappe.set_user(self.student.name)
		with self.assertRaises(frappe.ValidationError):
			commit_archive(self.assignment.name, sha256(work))  # closed: starts no run
		file = self._upload(work, ticket)
		self._attach(file, ticket)
		self.assertEqual(self._submission(), file["file_url"])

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
				frappe.cache.delete_keys("lms:submit_py_run:")  # each case is the newest run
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

	# --- submit.py reports the batch its kit was downloaded for ---------------------------

	def test_an_archive_is_taken_only_for_the_batch_the_learner_takes_it_in(self):
		name, work = self.assignment.name, zip_bytes("in a batch")
		batch = batch_with(name, [self.student.name], "Grace Batch", "grace.instructor@example.com")
		others = batch_with(name, [self.other.name], "Grace Other Batch", "grace.instructor@example.com")
		frappe.set_user(self.student.name)
		for wrong in (None, "", others, "no-such-batch"):
			with self.subTest(batch=wrong):
				with self.assertRaisesRegex(frappe.PermissionError, "Download the kit again"):
					self._in(wrong, commit_archive, name, sha256(work))
				with self.assertRaisesRegex(frappe.PermissionError, "Download the kit again"):
					self._in(wrong, attach_archive, name, "/private/files/x.zip")
		ticket = self._in(batch, commit_archive, name, sha256(work))["ticket"]
		self.assertEqual(_ticket(ticket, name)["batch"], batch)

	def test_a_kit_for_a_batch_is_refused_from_a_learner_outside_it(self):
		batch = batch_with(
			self.assignment.name, [self.other.name], "Grace Batch", "grace.instructor@example.com"
		)
		frappe.set_user(self.student.name)  # takes it through the course
		with self.assertRaisesRegex(frappe.PermissionError, "Download the kit again"):
			self._in(batch, commit_archive, self.assignment.name, sha256(b"x"))

	def test_in_two_batches_the_kits_batch_decides(self):
		name = self.assignment.name
		batches = [
			batch_with(name, [self.student.name], title, "grace.instructor@example.com")
			for title in ("Grace Batch", "Grace Second Batch")
		]
		made_in = {}
		for batch in batches:
			file = self._upload(zip_bytes(batch), batch=batch)
			submission = self._in(batch, attach_archive, name, file["file_url"])
			made_in[frappe.db.get_value("LMS Assignment Submission", submission, "batch")] = submission
		self.assertEqual(set(made_in), set(batches))
		# A ticket for one batch says nothing in the other.
		ticket = self._in(batches[0], commit_archive, name, sha256(b"new"))["ticket"]
		with patch.dict(frappe.form_dict, {"batch": batches[1]}):
			self.assertIsNone(_ticket(ticket, name))

	def _in(self, batch, method, *args, **kwargs):
		"""As the request would call it: its fields are in form_dict too."""
		with patch.dict(frappe.form_dict, {"batch": batch}):
			return method(*args, batch=batch, **kwargs)
