import hashlib
import io
import os
import zipfile
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from PIL import Image
from pypdf import PdfWriter
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms import assignment_attachment as attachment
from lms.lms.assignment_attachment import upload_compressed_file
from lms.lms.test_helpers import BaseTestUtils


def pdf_bytes() -> bytes:
	"""A real one-page PDF, different every call."""
	writer = PdfWriter()
	writer.add_blank_page(width=72, height=72)
	writer.add_metadata({"/Title": frappe.generate_hash()})
	buffer = io.BytesIO()
	writer.write(buffer)
	return buffer.getvalue()


def image_bytes(fmt: str) -> bytes:
	buffer = io.BytesIO()
	Image.new("RGB", (2, 2), "red").save(buffer, format=fmt)
	return buffer.getvalue()


def zip_bytes(*entries: tuple[str, str]) -> bytes:
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		for name, text in entries:
			# An OpenDocument's mimetype entry is stored uncompressed, first.
			compress = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
			archive.writestr(name, text, compress_type=compress)
	return buffer.getvalue()


PADDING = b"\0" * 256
SAMPLES = {
	"pdf": pdf_bytes,
	"png": lambda: image_bytes("PNG"),
	"jpg": lambda: image_bytes("JPEG"),
	"gif": lambda: image_bytes("GIF"),
	"webp": lambda: image_bytes("WEBP"),
	"bmp": lambda: image_bytes("BMP"),
	"svg": lambda: b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>',
	"docx": lambda: zip_bytes(("[Content_Types].xml", "<Types/>"), ("word/document.xml", "<w:document/>")),
	"odt": lambda: zip_bytes(
		("mimetype", "application/vnd.oasis.opendocument.text"), ("content.xml", "<x/>")
	),
	"zip": lambda: zip_bytes(("notes.txt", "not a document")),
	"doc": lambda: b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + PADDING,
	"mp3": lambda: b"ID3\x03\x00\x00\x00\x00\x00\x00" + PADDING,
	"aac": lambda: b"\xff\xf1\x50\x80" + PADDING,
	"m4a": lambda: b"\x00\x00\x00\x1cftypM4A \x00\x00\x00\x00M4A isommp42" + PADDING,
	"opus": lambda: b"OggS\x00\x02" + b"\0" * 22 + b"\x01\x13OpusHead" + PADDING,
	"vorbis": lambda: b"OggS\x00\x02" + b"\0" * 22 + b"\x01\x1e\x01vorbis" + PADDING,
	"wav": lambda: b"RIFF\x24\x00\x00\x00WAVEfmt " + PADDING,
	"zstd": lambda: b"\x28\xb5\x2f\xfd" + PADDING,
	"gzip": lambda: b"\x1f\x8b\x08\x00" + PADDING,
	"rar": lambda: b"Rar!\x1a\x07\x01\x00" + PADDING,
}


class TestAttachmentType(BaseTestUtils):
	"""The server checks a submitted file's content, not only its name, against
	the formats its PDF, Image, Document, Audio or Assignment Kit takes."""

	def setUp(self):
		super().setUp()
		# Assignment Kit submissions are made here as submit.py makes them (assignment_attachment.submit_py_only).
		self.enterContext(patch("lms.lms.assignment_attachment.submit_py_only"))

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("attach.student@example.com", "Attach", "Student", ["LMS Student"])
		cls.assignment = cls._create_assignment(title="Attachment Type Assignment")
		instructor = cls._create_user(
			"attach.instructor@example.com", "Attach", "Instructor", ["Course Creator"]
		)
		course = cls._create_course(title="Attachment Type Course", instructor=instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _upload(self, file_name, sample):
		frappe.set_user(self.student.name)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		file = frappe.get_doc(
			{"doctype": "File", "file_name": file_name, "is_private": 1, "content": SAMPLES[sample]()}
		).insert(ignore_permissions=True)
		path = file.get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return file.file_url

	def _submit(self, kind, attachment):
		frappe.db.set_value("LMS Assignment", self.assignment.name, "type", kind)
		frappe.set_user(self.student.name)
		doc = frappe.new_doc("LMS Assignment Submission")
		doc.update(
			{
				"assignment": self.assignment.name,
				"member": self.student.name,
				"assignment_attachment": attachment,
			}
		)
		return doc.insert()

	def test_each_type_takes_its_formats(self):
		for kind, file_name, sample in (
			("PDF", "answer.PDF", "pdf"),
			("Image", "answer.png", "png"),
			("Image", "answer.jpeg", "jpg"),
			("Document", "answer.docx", "docx"),
			("Document", "answer.odt", "odt"),
			("Document", "answer.doc", "doc"),
			("Audio", "answer.m4a", "m4a"),
			("Audio", "answer.ogg", "opus"),
			("Assignment Kit", "answer.zip", "zip"),
			("Assignment Kit", "answer.ZIP", "docx"),
			("Assignment Kit", "answer.zst", "zstd"),
			("Assignment Kit", "answer.tar.gz", "gzip"),
		):
			with self.subTest(file_name=file_name):
				doc = self._submit(kind, self._upload(file_name, sample))
				frappe.set_user("Administrator")
				doc.delete()

	def test_a_renamed_file_is_refused(self):
		# A non-PDF named .pdf never gets this far: Frappe's upload parses every PDF.
		for kind, file_name, sample in (
			("Image", "answer.png", "pdf"),
			("Image", "answer.webp", "png"),
			("Image", "answer.png", "webp"),
			("Document", "answer.docx", "odt"),
			("Document", "answer.docx", "zip"),
			("Document", "answer.doc", "pdf"),
			("Audio", "answer.m4a", "wav"),
			("Audio", "answer.ogg", "vorbis"),
			("Assignment Kit", "answer.zip", "zstd"),
			("Assignment Kit", "answer.zst", "zip"),
			("Assignment Kit", "answer.tar.gz", "zstd"),
		):
			with self.subTest(file_name=file_name, sample=sample):
				url = self._upload(file_name, sample)
				with self.assertRaises(frappe.ValidationError):
					self._submit(kind, url)

	def test_other_formats_are_refused(self):
		for kind, file_name, sample in (
			("Image", "answer.bmp", "bmp"),
			("Image", "answer.gif", "gif"),
			("Image", "answer.webp", "webp"),
			("Image", "answer.svg", "svg"),
			("Document", "answer.zip", "zip"),
			("Audio", "answer.wav", "wav"),
			("Audio", "answer.mp3", "mp3"),
			("Audio", "answer.aac", "aac"),
			("PDF", "answer.docx", "docx"),
			("Assignment Kit", "answer.gz", "gzip"),
			("Assignment Kit", "answer.rar", "rar"),
		):
			with self.subTest(file_name=file_name):
				url = self._upload(file_name, sample)
				with self.assertRaises(frappe.ValidationError):
					self._submit(kind, url)

	def test_a_link_to_another_site_is_refused(self):
		for url in ("https://example.com/report.pdf", "HTTP://example.com/report.pdf"):
			with self.subTest(url=url):
				with self.assertRaises(frappe.ValidationError):
					self._submit("PDF", url)

	def test_a_url_no_file_backs_has_only_its_extension_checked(self):
		doc = self._submit("PDF", "/files/missing.pdf")
		self.assertEqual(doc.assignment_attachment, "/files/missing.pdf")
		with self.assertRaises(frappe.ValidationError):
			self._submit("Image", "/files/missing.pdf")

	def test_an_unchanged_attachment_is_not_rechecked(self):
		# A file accepted before the type changed doesn't block a later comment save.
		doc = self._submit("PDF", self._upload("answer.pdf", "pdf"))
		frappe.db.set_value("LMS Assignment", self.assignment.name, "type", "Image")
		frappe.set_user("Administrator")
		doc.reload()
		doc.comments = "Seen"
		doc.save()


class TestUploadCompressedFile(BaseTestUtils):
	"""upload_file refuses archives from learners, so an Assignment Kit's file
	uploads through upload_compressed_file."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user(
			"archive.student@example.com", "Assignment Kit", "Student", ["LMS Student"]
		)
		cls.outsider = cls._create_user(
			"archive.outsider@example.com", "Assignment Kit", "Outsider", ["LMS Student"]
		)
		cls.assignment = cls._create_assignment(title="Compressed Upload Assignment")
		frappe.db.set_value("LMS Assignment", cls.assignment.name, "type", "Assignment Kit")
		instructor = cls._create_user(
			"archive.instructor@example.com", "Assignment Kit", "Instructor", ["Course Creator"]
		)
		course = cls._create_course(title="Compressed Upload Course", instructor=instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)

	def setUp(self):
		super().setUp()
		self.enterContext(patch("lms.lms.assignment_attachment.submit_py_only"))
		previous = getattr(frappe.local, "request", None)
		self.addCleanup(lambda: setattr(frappe.local, "request", previous))

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _upload_as(self, user, file_name, sample, assignment=None):
		data = {"file": (io.BytesIO(SAMPLES[sample]()), file_name)} if file_name else {}
		frappe.local.request = Request(EnvironBuilder(method="POST", data=data).get_environ())
		frappe.set_user(user)
		file = upload_compressed_file(assignment or self.assignment.name)
		path = frappe.get_doc("File", file["name"]).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return file

	def test_a_learner_uploads_and_submits_each_format(self):
		for file_name, sample in (("answer.zip", "zip"), ("answer.zst", "zstd"), ("answer.tar.gz", "gzip")):
			with self.subTest(file_name=file_name):
				file = self._upload_as(self.student.name, file_name, sample)
				self.assertEqual((file["is_private"], file["owner"]), (1, self.student.name))
				doc = frappe.get_doc(
					{
						"doctype": "LMS Assignment Submission",
						"assignment": self.assignment.name,
						"member": self.student.name,
						"assignment_attachment": file["file_url"],
					}
				).insert()
				frappe.set_user("Administrator")
				doc.delete()

	def test_a_renamed_or_other_file_is_refused(self):
		for file_name, sample in (
			("answer.zst", "zip"),
			("answer.zip", "pdf"),
			("answer.gz", "gzip"),
			("answer.rar", "rar"),
			(None, "zip"),
		):
			with self.subTest(file_name=file_name), self.assertRaises(frappe.ValidationError):
				self._upload_as(self.student.name, file_name, sample)

	def test_only_an_archive_assignment_takes_one(self):
		frappe.db.set_value("LMS Assignment", self.assignment.name, "type", "PDF")
		self.addCleanup(frappe.db.set_value, "LMS Assignment", self.assignment.name, "type", "Assignment Kit")
		with self.assertRaises(frappe.ValidationError):
			self._upload_as(self.student.name, "answer.zip", "zip")

	def test_a_learner_without_access_cannot_upload(self):
		with self.assertRaises(frappe.PermissionError):
			self._upload_as(self.outsider.name, "answer.zip", "zip")

	def _post(self, content: bytes, file_name="big.zip"):
		frappe.local.request = Request(
			EnvironBuilder(method="POST", data={"file": (io.BytesIO(content), file_name)}).get_environ()
		)
		frappe.set_user(self.student.name)

	def _leftovers(self):
		folder = frappe.get_site_path("private", "files")
		return [f for f in os.listdir(folder) if f.startswith(".upload-")]

	def test_an_upload_is_stored_whole_without_being_read_whole(self):
		content = SAMPLES["zip"]() + os.urandom(3 * attachment.UPLOAD_CHUNK)  # several pieces
		self._post(content)
		reads = []
		stream = frappe.request.files["file"].stream
		original = stream.read
		stream.read = lambda size=-1: reads.append(size) or original(size)
		file = upload_compressed_file(self.assignment.name)
		path = frappe.get_doc("File", file["name"]).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		self.assertTrue(reads and all(0 < size <= attachment.UPLOAD_CHUNK for size in reads), reads)
		with open(path, "rb") as f:
			self.assertEqual(f.read(), content)
		self.assertEqual(file["file_size"], len(content))
		self.assertEqual(file["content_hash"], hashlib.md5(content).hexdigest())
		self.assertEqual(file["sha256"], hashlib.sha256(content).hexdigest())

	def test_an_upload_over_the_limit_stops_and_leaves_nothing(self):
		content = SAMPLES["zip"]() + b"x" * 5000
		before = frappe.db.count("File", {"owner": self.student.name})
		self._post(content)
		with patch.object(attachment, "get_max_file_size", return_value=2048):
			with self.assertRaises(MaxFileSizeReachedError):
				upload_compressed_file(self.assignment.name)
		self.assertEqual(frappe.db.count("File", {"owner": self.student.name}), before)
		self.assertEqual(self._leftovers(), [])

	def test_a_wrong_type_leaves_nothing(self):
		self._post(b"not an archive at all", "fake.zip")
		with self.assertRaises(frappe.ValidationError):
			upload_compressed_file(self.assignment.name)
		self.assertEqual(self._leftovers(), [])

	def test_a_second_upload_of_the_same_name_keeps_its_extension(self):
		urls = []
		for _ in range(2):
			self._post(SAMPLES["gzip"](), "work.tar.gz")
			file = upload_compressed_file(self.assignment.name)
			path = frappe.get_doc("File", file["name"]).get_full_path()
			self.addCleanup(lambda p=path: os.path.exists(p) and os.remove(p))
			urls.append(file["file_url"])
		self.assertNotEqual(urls[0], urls[1])
		self.assertTrue(all(url.endswith(".tar.gz") for url in urls), urls)


class TestReplacedAttachment(BaseTestUtils):
	"""A new upload replaces the submission's file: the old File is deleted."""

	def setUp(self):
		super().setUp()
		# Assignment Kit submissions are made here as submit.py makes them (assignment_attachment.submit_py_only).
		self.enterContext(patch("lms.lms.assignment_attachment.submit_py_only"))

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("replace.student@example.com", "Replace", "Student", ["LMS Student"])
		cls.assignment = cls._create_assignment(title="Replaced Attachment Assignment")
		frappe.db.set_value("LMS Assignment", cls.assignment.name, "type", "PDF")
		instructor = cls._create_user(
			"replace.instructor@example.com", "Replace", "Instructor", ["Course Creator"]
		)
		course = cls._create_course(title="Replaced Attachment Course", instructor=instructor.name)
		cls._place_in_lesson(course.name, "LMS Assignment", cls.assignment.name)
		cls._create_enrollment(cls.student.name, course.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _upload(self, file_name):
		frappe.set_user(self.student.name)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": file_name,
				"is_private": 1,
				"content": pdf_bytes(),
			}
		).insert(ignore_permissions=True)
		return file

	def _submit(self, file):
		doc = frappe.new_doc("LMS Assignment Submission")
		doc.update(
			{
				"assignment": self.assignment.name,
				"member": self.student.name,
				"assignment_attachment": file.file_url,
			}
		)
		return doc.insert()

	def _attached_to(self, file):
		return frappe.db.get_value("File", file.name, "attached_to_name")

	def test_a_new_upload_deletes_the_replaced_file(self):
		first = self._upload("first.pdf")
		doc = self._submit(first)
		self.assertEqual(self._attached_to(first), doc.name)

		second = self._upload("second.pdf")
		doc.assignment_attachment = second.file_url
		doc.save()

		self.assertFalse(frappe.db.exists("File", first.name))
		self.assertEqual(self._attached_to(second), doc.name)

	def test_a_learner_cant_replace_a_graded_file(self):
		first = self._upload("graded.pdf")
		doc = self._submit(first)
		frappe.db.set_value("LMS Assignment Submission", doc.name, "status", "Pass")
		doc.reload()
		doc.assignment_attachment = self._upload("swapped.pdf").file_url
		with self.assertRaisesRegex(frappe.ValidationError, "graded"):
			doc.save()
		self.assertTrue(frappe.db.exists("File", first.name))

	def test_a_learner_cant_change_a_graded_answer(self):
		doc = self._submit(self._upload("answered.pdf"))
		frappe.db.set_value("LMS Assignment Submission", doc.name, "status", "Fail")
		doc.reload()
		doc.answer = "A better answer"
		with self.assertRaisesRegex(frappe.ValidationError, "graded"):
			doc.save()

	def test_saving_without_a_new_file_keeps_it(self):
		first = self._upload("kept.pdf")
		doc = self._submit(first)
		doc.answer = "A note"
		doc.save()
		self.assertTrue(frappe.db.exists("File", first.name))

	def test_a_file_attached_elsewhere_is_kept(self):
		first = self._upload("shared.pdf")
		doc = self._submit(first)
		frappe.db.set_value("File", first.name, "attached_to_field", "answer")

		doc.assignment_attachment = self._upload("next.pdf").file_url
		doc.save()

		self.assertTrue(frappe.db.exists("File", first.name))
