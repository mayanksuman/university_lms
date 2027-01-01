import io
import tarfile
import zipfile

import frappe

from lms.lms.submission_archive import download_submissions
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
