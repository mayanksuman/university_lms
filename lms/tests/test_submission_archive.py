import io
import os
import tarfile
import zipfile
from unittest.mock import patch

import frappe
from compression import zstd

from lms.lms.submission_archive import compress, download_submissions, uncompress
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.test_assignment_attachment import pdf_bytes


def make_zip(entries: dict[str, bytes]) -> bytes:
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as zf:
		for name, data in entries.items():
			zf.writestr(name, data)
	return buffer.getvalue()


def make_tar(mode: str, entries: dict[str, bytes], symlink: str | None = None) -> bytes:
	buffer = io.BytesIO()
	with tarfile.open(fileobj=buffer, mode=mode) as tf:
		for name, data in entries.items():
			info = tarfile.TarInfo(name)
			info.size = len(data)
			tf.addfile(info, io.BytesIO(data))
		if symlink:
			link = tarfile.TarInfo(symlink)
			link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
			tf.addfile(link)
	return buffer.getvalue()


UNSAFE = {"../evil.txt": b"x", "/abs.txt": b"x", "C:/win.txt": b"x", "a/../../up.txt": b"x"}


class TestUncompress(BaseTestUtils):
	def test_reads_every_format_and_skips_unsafe_entries(self):
		safe = {"code/main.py": b"print(1)", "README.md": b"hi"}
		for label, content, name in (
			("zip", make_zip(safe | UNSAFE), "a.zip"),
			("tar.gz", make_tar("w:gz", safe | UNSAFE, symlink="code/link"), "a.tar.gz"),
			("tar.zst", make_tar("w:zst", safe | UNSAFE, symlink="code/link"), "a.tar.zst"),
		):
			with self.subTest(label):
				self.assertEqual(dict(uncompress(content, name)), safe)

	def test_a_single_zst_file_is_named_after_the_archive(self):
		self.assertEqual(uncompress(zstd.compress(b"data"), "notes.txt.zst"), [("notes.txt", b"data")])

	def test_other_content_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			uncompress(b"not an archive", "a.zip")

	def test_a_bomb_stops_at_the_size_limit(self):
		bomb = make_tar("w:zst", {"big.bin": b"\0" * 10_000})
		with patch("lms.lms.submission_archive.get_max_extract_size", return_value=1000):
			with self.assertRaisesRegex(frappe.ValidationError, "extracts to more than"):
				uncompress(bomb, "bomb.tar.zst")

	def test_too_many_files_are_refused(self):
		with patch("lms.lms.submission_archive.get_max_extract_members", return_value=2):
			with self.assertRaisesRegex(frappe.ValidationError, "more than 2 files"):
				uncompress(make_zip({"a": b"", "b": b"", "c": b""}), "many.zip")

	def test_compress_round_trips(self):
		files = [("x/a.txt", b"A"), ("b.bin", b"\x00\x01")]
		for fmt in ("zip", "zst"):
			with self.subTest(fmt):
				self.assertEqual(uncompress(compress(files, fmt), f"out.{fmt}"), files)


class TestDownloadSubmissions(BaseTestUtils):
	def setUp(self):
		super().setUp()
		# Assignment Kit submissions are made here as submit.py makes them (assignment_attachment.submit_py_only).
		self.enterContext(patch("lms.lms.assignment_attachment.submit_py_only"))

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.with_roll = cls._create_user("dl.roll@example.com", "Roll", "Student", ["LMS Student"])
		cls.no_roll = cls._create_user("dl.noroll@example.com", "NoRoll", "Student", ["LMS Student"])
		frappe.db.set_value("User", cls.with_roll.name, "roll_number", "2026/CS/01")
		frappe.db.set_value("User", cls.no_roll.name, "roll_number", None)
		cls.instructor = cls._create_user("dl.instructor@example.com", "Dl", "Instructor", ["Moderator"])
		cls.assignment = cls._create_assignment(title="Download Assignment")
		course = cls._create_course(title="Download Course", instructor=cls.instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		for student in (cls.with_roll, cls.no_roll):
			cls._create_enrollment(student.name, course.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.delete("LMS Assignment Submission", {"assignment": self.assignment.name})
		super().tearDown()

	def _submit(self, kind, student, file_name, content):
		frappe.db.set_value("LMS Assignment", self.assignment.name, "type", kind)
		frappe.set_user(student.name)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		file = frappe.get_doc(
			{"doctype": "File", "file_name": file_name, "is_private": 1, "content": content}
		).insert(ignore_permissions=True)
		self.addCleanup(lambda p=file.get_full_path(): os.path.exists(p) and os.remove(p))
		frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": self.assignment.name,
				"member": student.name,
				"assignment_attachment": file.file_url,
			}
		).insert()

	def _download(self, fmt="zip"):
		frappe.set_user(self.instructor.name)
		download_submissions(self.assignment.name, fmt)
		return dict(uncompress(frappe.response["filecontent"], frappe.response["filename"]))

	def test_plain_files_are_named_by_roll_number_or_username(self):
		self._submit("PDF", self.with_roll, "mine.pdf", pdf_bytes())
		self._submit("PDF", self.no_roll, "other.pdf", pdf_bytes())
		username = frappe.db.get_value("User", self.no_roll.name, "username")
		self.assertEqual(
			set(self._download()),
			{f"2026-CS-01_{self.assignment.name}.pdf", f"{username}_{self.assignment.name}.pdf"},
		)

	def test_archives_become_a_folder_per_learner(self):
		self._submit("Assignment Kit", self.with_roll, "work.tar.zst", make_tar("w:zst", {"src/a.py": b"1"}))
		self._submit("Assignment Kit", self.no_roll, "work.zip", make_zip({"b.py": b"2"}))
		username = frappe.db.get_value("User", self.no_roll.name, "username")
		for fmt in ("zip", "zst"):
			with self.subTest(fmt):
				self.assertEqual(
					self._download(fmt),
					{
						f"2026-CS-01_{self.assignment.name}/src/a.py": b"1",
						f"{username}_{self.assignment.name}/b.py": b"2",
					},
				)

	def test_a_broken_archive_is_shipped_as_uploaded_and_reported(self):
		self._submit("Assignment Kit", self.with_roll, "work.zst", b"\x28\xb5\x2f\xfd" + b"garbage")
		files = self._download()
		self.assertIn(f"2026-CS-01_{self.assignment.name}/work.zst", files)
		self.assertIn(b"could not extract work.zst", files["_errors.txt"])

	def test_students_cannot_download(self):
		frappe.set_user(self.with_roll.name)
		with self.assertRaises(frappe.PermissionError):
			download_submissions(self.assignment.name)
