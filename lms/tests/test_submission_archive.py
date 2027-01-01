import io
import os
import tarfile
import zipfile
from unittest.mock import patch

import frappe
from compression import zstd

from lms.lms.submission_archive import download_submissions, uncompress
from lms.tests import test_assignment_attachment as attachments
from lms.tests.test_assignments import AssessmentTestCase


def read(content, name):
	if name.endswith(".zip"):
		with zipfile.ZipFile(io.BytesIO(content)) as archive:
			return {member: archive.read(member) for member in archive.namelist()}
	with tarfile.open(fileobj=io.BytesIO(content)) as archive:
		return {member.name: archive.extractfile(member).read() for member in archive}


class TestSubmissionArchive(AssessmentTestCase):
	submit = attachments.TestAssignmentAttachment.submit

	def setUp(self):
		super().setUp()
		self.assignment = self._create_assignment(f"Archive {frappe.generate_hash(length=6)}").name
		self._place_in_lesson(self.course, "LMS Assignment", self.assignment)

	def download(self, fmt="zip"):
		download_submissions(self.assignment, fmt)
		return read(frappe.response["filecontent"], frappe.response["filename"])

	def test_staff_download_every_file_they_review(self):
		frappe.db.set_value("User", self.student, "roll_number", "2026/CS/01")
		mate = self._user("Mate")
		self._create_enrollment(mate, self.course)
		pdf = attachments.make_pdf()
		self.submit("PDF", "mine.pdf", pdf)
		student, self.student = self.student, mate
		lost, _submission = self.submit("PDF", "lost.pdf", attachments.make_pdf())
		self.student = student
		lost.delete_file_from_filesystem()
		frappe.set_user(self.evaluator)
		for fmt in ("zip", "zst"):
			files = self.download(fmt)
			self.assertEqual(files.pop(f"2026-CS-01_{self.assignment}.pdf"), pdf)
			self.assertEqual(list(files), ["_errors.txt"])
			self.assertIn(lost.file_url.encode(), files["_errors.txt"])
		for user, error in (
			(self.student, frappe.PermissionError),
			(self.other_instructor, frappe.ValidationError),
		):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(error):
				self.download()

	def test_a_kits_submission_is_unpacked_and_a_broken_one_comes_as_uploaded(self):
		buffer = io.BytesIO()
		with zipfile.ZipFile(buffer, "w") as archive:
			archive.writestr("src/a.py", "1")
		broken = b"\x28\xb5\x2f\xfd garbage"
		self.submit("PDF", "mine.pdf", attachments.make_pdf())
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Assignment", self.assignment, "type", "Assignment Kit")
		name = frappe.db.get_value("LMS Assignment Submission", {"assignment": self.assignment})
		base = f"{frappe.db.get_value('User', self.student, 'username')}_{self.assignment}"
		for file_name, content in (("work.zip", buffer.getvalue()), ("work.zst", broken)):
			file = frappe.get_doc(
				{"doctype": "File", "file_name": file_name, "content": content, "is_private": 1}
			).insert()
			self.addCleanup(file.delete_file_from_filesystem)
			frappe.db.set_value("LMS Assignment Submission", name, "assignment_attachment", file.file_url)
			files = self.download()
			if content != broken:
				self.assertEqual(files, {f"{base}/src/a.py": b"1"})
		self.assertEqual(files[f"{base}/{os.path.basename(file.file_url)}"], broken)
		self.assertIn(b"could not unpack", files["_errors.txt"])


def make_zip(files):
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		for name, data in files.items():
			archive.writestr(name, data)
	return buffer.getvalue()


def make_tar(mode, files):
	"""With a link out of the archive beside the files."""
	buffer = io.BytesIO()
	with tarfile.open(fileobj=buffer, mode=mode) as archive:
		for name, data in files.items():
			info = tarfile.TarInfo(name)
			info.size = len(data)
			archive.addfile(info, io.BytesIO(data))
		link = tarfile.TarInfo("code/link")
		link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
		archive.addfile(link)
	return buffer.getvalue()


class TestUncompress(AssessmentTestCase):
	def test_every_format_is_read_without_its_unsafe_entries(self):
		safe = {"code/main.py": b"print(1)", "README.md": b"hi"}
		unsafe = dict.fromkeys(("../evil.txt", "/abs.txt", "C:/win.txt", "a/../../up.txt"), b"x")
		for name, content in (
			("a.zip", make_zip(safe | unsafe)),
			("a.tar.gz", make_tar("w:gz", safe | unsafe)),
			("a.tar.zst", make_tar("w:zst", safe | unsafe)),
		):
			with self.subTest(name=name):
				self.assertEqual(dict(uncompress(content, name)), safe)
		self.assertEqual(uncompress(zstd.compress(b"data"), "notes.txt.zst"), [("notes.txt", b"data")])
		with self.assertRaises(frappe.ValidationError):
			uncompress(b"not an archive", "a.zip")

	def test_a_bomb_stops_at_the_limits(self):
		bomb = make_tar("w:zst", {"big.bin": bytes(10_000)})
		with (
			patch("lms.lms.submission_archive.get_max_extract_size", return_value=1000),
			self.assertRaisesRegex(frappe.ValidationError, "extracts to more than"),
		):
			uncompress(bomb, "bomb.tar.zst")
		with (
			patch("lms.lms.submission_archive.get_max_extract_members", return_value=2),
			self.assertRaisesRegex(frappe.ValidationError, "more than 2 files"),
		):
			uncompress(make_zip(dict.fromkeys("abc", b"")), "many.zip")
