import io
import os
import zipfile
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate, set_request

from lms.lms import archive_review as ar
from lms.lms.roles import Role
from lms.tests.batch_assessment_helpers import batch_with
from lms.tests.test_helpers import BaseTestUtils


def zip_bytes(entries: dict) -> bytes:
	out = io.BytesIO()
	with zipfile.ZipFile(out, "w") as zf:
		for name, data in entries.items():
			zf.writestr(name, data)
	return out.getvalue()


WORK = {
	"report.pdf": b"%PDF-1.4 fake",
	"code/main.py": b"print(1)\n",
	"page.html": b"<script>alert(1)</script>",
	"data.bin": b"\x00\x01",
	"__MACOSX/._report.pdf": b"junk",
}


class TestArchiveReview(BaseTestUtils):
	"""An Assignment Kit submission is unpacked nightly, or on first opening, and its files
	are served to whoever may read the submission."""

	def setUp(self):
		super().setUp()
		# Submissions are made here without submit.py, which alone may set a kit's file.
		self.enterContext(
			patch("lms.lms.doctype.lms_assignment_submission.lms_assignment_submission.validate_file_content")
		)

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("review.student@example.com", "Review", "Student", [])
		cls.outsider = cls._create_user("review.outsider@example.com", "Review", "Outsider", [])
		cls.moderator = cls._create_user(
			"review.moderator@example.com", "Review", "Moderator", [Role.MODERATOR]
		)
		instructor = cls._create_user(
			"review.instructor@example.com", "Review", "Instructor", [Role.INSTRUCTOR]
		)
		cls.assignment = cls._create_assignment(title="Archive Review Assignment")
		frappe.db.set_value("LMS Assignment", cls.assignment.name, "type", "Assignment Kit")
		course = cls._create_course(title="Archive Review Course", instructor=instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)
		cls.batch = batch_with(
			cls.assignment.name, [cls.student.name], "Archive Review Batch", instructor.name
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(nowdate(), 10))
		super().tearDown()

	def _file(self, content, name="work.zip"):
		frappe.set_user(self.student.name)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_compressed_file, which owns the row the same way
		file = frappe.get_doc(
			{"doctype": "File", "file_name": name, "is_private": 1, "content": content}
		).insert(ignore_permissions=True)
		path = file.get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return file.file_url

	def _submit(self, content):
		url = self._file(content)
		doc = frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": self.assignment.name,
				"member": self.student.name,
				"assignment_attachment": url,
			}
		).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		self.addCleanup(lambda: ar._folder(doc.name) and _remove(doc.name))
		return doc

	def _files(self, user, submission):
		frappe.set_user(user)
		return ar.get_archive_files(submission)

	def _render(self, path, user):
		frappe.set_user(user)
		set_request(method="GET", path=f"/{path}")
		return ar.SubmissionArchiveRenderer(path=path).render()

	def test_the_learner_and_a_grader_see_the_files_unpacked_on_first_opening(self):
		doc = self._submit(zip_bytes(WORK))
		self.assertFalse(ar.is_current(doc))
		for user in (self.student.name, self.moderator.name):
			with self.subTest(user=user):
				listing = self._files(user, doc.name)
				self.assertEqual(
					[f["path"] for f in listing["files"]],
					["data.bin", "page.html", "report.pdf", "code/main.py"],
				)
				self.assertEqual(listing["error"], "")
		self.assertTrue(ar.is_current(doc))

	def test_the_learner_views_but_downloads_nothing_the_review_cannot_show(self):
		doc = self._submit(zip_bytes(WORK))
		mine = self._files(self.student.name, doc.name)
		self.assertFalse(mine["can_download"])
		self.assertEqual(
			{f["path"]: f["openable"] for f in mine["files"]},
			{"data.bin": False, "page.html": False, "report.pdf": True, "code/main.py": True},
		)
		for path in ("data.bin", "page.html"):
			with self.subTest(path=path), self.assertRaises(frappe.PermissionError):
				self._render(f"assignment-archive/{doc.name}/{path}", self.student.name)
		self.assertTrue(self._files(self.moderator.name, doc.name)["can_download"])
		self._render(f"assignment-archive/{doc.name}/data.bin", self.moderator.name)

	def test_nothing_is_open_to_the_learner_once_the_batch_ends(self):
		doc = self._submit(zip_bytes(WORK))
		self._files(self.student.name, doc.name)
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(nowdate(), -1))
		closed = self._files(self.student.name, doc.name)
		self.assertEqual((closed["closed"], closed["files"]), (True, []))
		with self.assertRaises(frappe.PermissionError):
			self._render(f"assignment-archive/{doc.name}/report.pdf", self.student.name)
		self.assertEqual(len(self._files(self.moderator.name, doc.name)["files"]), 4)

	def test_others_cannot_see_them(self):
		doc = self._submit(zip_bytes(WORK))
		with self.assertRaises(frappe.PermissionError):
			self._files(self.outsider.name, doc.name)
		ar.unpack(doc)
		with self.assertRaises(frappe.PermissionError):
			self._render(f"assignment-archive/{doc.name}/code/main.py", self.outsider.name)

	def test_a_replaced_archive_is_unpacked_again(self):
		doc = self._submit(zip_bytes(WORK))
		self._files(self.student.name, doc.name)
		doc.reload()
		doc.assignment_attachment = self._file(zip_bytes({"v2.txt": b"second"}), "work2.zip")
		frappe.set_user(self.student.name)
		doc.save()
		self.assertEqual([f["path"] for f in self._files(self.student.name, doc.name)["files"]], ["v2.txt"])

	def test_a_corrupt_archive_reports_why(self):
		doc = self._submit(b"PK\x03\x04 not really a zip")
		listing = self._files(self.student.name, doc.name)
		self.assertEqual(listing["files"], [])
		self.assertTrue(listing["error"])

	def test_the_nightly_run_unpacks_and_clears_what_is_gone(self):
		doc = self._submit(zip_bytes(WORK))
		ar.unpack_pending()
		self.assertTrue(ar.is_current(doc))
		frappe.delete_doc("LMS Assignment Submission", doc.name, force=True)
		ar.unpack_pending()
		self.assertFalse(os.path.exists(ar._folder(doc.name)))
		self.assertFalse(os.path.exists(f"{ar._folder(doc.name)}.json"))

	def test_files_are_served_with_markup_sandboxed(self):
		doc = self._submit(zip_bytes(WORK))
		ar.unpack(doc)
		page = self._render(f"assignment-archive/{doc.name}/page.html", self.moderator.name)
		self.assertIn("sandbox", page.headers.get("Content-Security-Policy", ""))
		code = self._render(f"assignment-archive/{doc.name}/code/main.py", self.student.name)
		self.assertEqual(code.headers.get("X-Content-Type-Options"), "nosniff")
		for path in ("../../site_config.json", "code/../../x"):
			with (
				self.subTest(path=path),
				self.assertRaises((frappe.PermissionError, frappe.PageDoesNotExistError)),
			):
				self._render(f"assignment-archive/{doc.name}/{path}", self.student.name)


def _remove(submission):
	import shutil

	shutil.rmtree(ar._folder(submission), ignore_errors=True)
	if os.path.exists(f"{ar._folder(submission)}.json"):
		os.remove(f"{ar._folder(submission)}.json")
