import io
import zipfile

import frappe
from pypdf import PdfWriter

from lms.lms.assignment_attachment import has_content_of
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.tests.test_assignments import AssessmentTestCase
from lms.tests.test_files import ONE_PIXEL_PNG


def zipped(*entries):
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		for name, text in entries:
			archive.writestr(name, text)
	return buffer.getvalue()


def make_pdf():
	buffer = io.BytesIO()
	writer = PdfWriter()
	writer.add_blank_page(width=72, height=72)
	# Unique, or Frappe stores it under the URL of the same bytes uploaded before.
	writer.add_metadata({"/Title": frappe.generate_hash()})
	writer.write(buffer)
	return buffer.getvalue()


class TestAssignmentAttachment(AssessmentTestCase):
	def setUp(self):
		super().setUp()
		self.assignment = self._create_assignment(f"Upload {frappe.generate_hash(length=6)}").name
		self._place_in_lesson(self.course, "LMS Assignment", self.assignment)

	def submit(self, kind, file_name, content):
		frappe.db.set_value("LMS Assignment", self.assignment, "type", kind)
		frappe.set_user(self.student)
		file = frappe.get_doc(
			{"doctype": "File", "file_name": file_name, "is_private": 1, "content": content}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc_if_exists, "File", file.name, force=True)
		return file, save_own_submission(self.assignment, assignment_attachment=file.file_url)

	def test_a_file_must_be_what_its_name_says(self):
		docx = zipped(("[Content_Types].xml", "<Types/>"), ("word/document.xml", "<w:document/>"))
		odt = zipped(("mimetype", "application/vnd.oasis.opendocument.text"), ("content.xml", "<x/>"))
		m4a = b"\0\0\0\x1cftypM4A \0\0\0\0M4A isommp42" + b"\0" * 256
		for kind, name, content in (
			("PDF", "a.pdf", make_pdf()),
			("Image", "a.png", ONE_PIXEL_PNG),
			("Document", "a.docx", docx),
			("Document", "a.odt", odt),
			("Document", "a.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64),
			("Audio", "a.m4a", m4a),
		):
			with self.subTest(name=name):
				self.submit(kind, name, content)
		for kind, name, content in (
			("Image", "b.png", b"plain text"),
			("Document", "b.docx", zipped(("notes.txt", "x"))),
			("Audio", "b.m4a", make_pdf()),
		):
			with self.subTest(name=name), self.assertRaisesRegex(frappe.ValidationError, "its name says"):
				self.submit(kind, name, content)
		# Frappe refuses these two at upload; the check must not depend on that.
		self.assertFalse(has_content_of("PDF", "b.pdf", docx))
		self.assertTrue(has_content_of("Image", "a.svg", b"<?xml version='1.0'?><svg/>"))
		with self.assertRaisesRegex(frappe.ValidationError, "not a link"):
			save_own_submission(self.assignment, assignment_attachment="https://example.com/a.m4a")

	def test_a_new_upload_deletes_only_the_one_it_replaces(self):
		first, name = self.submit("PDF", "first.pdf", make_pdf())
		self.assertTrue(frappe.db.exists("File", {"file_url": first.file_url, "attached_to_name": name}))
		elsewhere = frappe.get_doc(
			{"doctype": "File", "file_url": first.file_url, "file_name": "first.pdf", "is_private": 1}
		).insert(ignore_permissions=True)
		second, _name = self.submit("PDF", "second.pdf", make_pdf())
		self.assertFalse(frappe.db.exists("File", {"file_url": first.file_url, "attached_to_name": name}))
		self.assertTrue(frappe.db.exists("File", elsewhere.name))
		self.assertTrue(frappe.db.exists("File", {"file_url": second.file_url, "attached_to_name": name}))
