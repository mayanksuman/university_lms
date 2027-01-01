import json

import frappe

from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils


def content(*urls: str, block_type: str = "attachment") -> str:
	blocks = [
		{"id": f"b{i}", "type": block_type, "data": {"file_url": url, "file_name": "book.pdf"}}
		for i, url in enumerate(urls)
	]
	return json.dumps({"time": 1, "blocks": blocks, "version": "2.29.0"})


class TestLessonLinks(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user("links.teacher@example.com", "Links", "Teacher", [Role.INSTRUCTOR])
		cls.course = cls._create_course(title="Lesson Links Course", instructor=cls.instructor.name)
		cls.chapter = cls._create_chapter("Reference Material", cls.course.name)

	def lesson(self, *urls):
		return self._create_lesson(
			f"Books {frappe.generate_hash(length=6)}", self.chapter.name, self.course.name, content(*urls)
		)

	def upload(self, lesson=None) -> str:
		# nosemgrep: lms-unjustified-ignore-permissions - a test fixture standing in for an upload
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"book-{frappe.generate_hash(length=6)}.txt",
				"is_private": 1,
				"content": frappe.generate_hash().encode(),
				"attached_to_doctype": "Course Lesson" if lesson else None,
				"attached_to_name": lesson,
				"attached_to_field": "content" if lesson else None,
			}
		).insert(ignore_permissions=True)
		return file.file_url

	def exists(self, url):
		return bool(frappe.db.exists("File", {"file_url": url}))

	def test_removing_the_block_deletes_the_lessons_file(self):
		lesson = self.lesson()
		url = self.upload(lesson.name)
		lesson.content = content(url)
		lesson.save()
		lesson.content = content()
		lesson.save()
		self.assertFalse(self.exists(url))

	def test_unattached_upload_by_the_editor_is_deleted(self):
		url = self.upload()
		lesson = self.lesson(url)
		lesson.content = content()
		lesson.save()
		self.assertFalse(self.exists(url))

	def test_file_kept_while_the_lesson_still_names_it(self):
		lesson = self.lesson()
		url = self.upload(lesson.name)
		lesson.content = content(url, url)
		lesson.save()
		lesson.content = content(url)
		lesson.save()
		self.assertTrue(self.exists(url))
		# Moved into an Upload block: still shown, so still needed.
		lesson.content = content(url, block_type="upload")
		lesson.save()
		self.assertTrue(self.exists(url))

	def test_file_kept_while_another_lesson_names_it(self):
		lesson = self.lesson()
		url = self.upload(lesson.name)
		lesson.content = content(url)
		lesson.save()
		self.lesson(url)
		lesson.content = content()
		lesson.save()
		self.assertTrue(self.exists(url))

	def test_another_lessons_file_row_is_left_alone(self):
		other = self.lesson()
		url = self.upload(other.name)
		lesson = self.lesson(url)
		lesson.content = content()
		lesson.save()
		self.assertTrue(self.exists(url))

	def test_upload_blocks_are_never_cleaned_up(self):
		lesson = self.lesson()
		url = self.upload(lesson.name)
		lesson.content = content(url, block_type="upload")
		lesson.save()
		lesson.content = content()
		lesson.save()
		self.assertTrue(self.exists(url))
