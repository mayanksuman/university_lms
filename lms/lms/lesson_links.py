"""Fork: files behind a lesson's Link File blocks (frontend utils/attachment.ts).

A Link File block holds a private file that learners download. When a save drops the
block, the file goes too, unless the lesson or any other lesson still names it. Run on
save, not when the block is removed in the editor, so an undo or an unsaved edit never
leaves a lesson pointing at a deleted file.
"""

import frappe
from frappe.model.document import Document
from frappe.query_builder.functions import Locate

from lms.lms.lessons.content import get_editorjs_blocks

BLOCK_TYPE = "attachment"
EDITORJS_FIELDS = ("content", "instructor_content")
# Every Course Lesson field that can name a file, Editor.js or not.
TEXT_FIELDS = ("content", "instructor_content", "body", "instructor_notes")


def link_file_urls(content: str | None) -> set[str]:
	"""The private file URLs of the Link File blocks in Editor.js content."""
	urls = set()
	for block in get_editorjs_blocks(content):
		if block.get("type") != BLOCK_TYPE:
			continue
		url = (block.get("data") or {}).get("file_url")
		if isinstance(url, str) and url.startswith("/private/files/"):
			urls.add(url)
	return urls


def remove_dropped_link_files(lesson: Document) -> None:
	"""Course Lesson on_update: delete the files of Link File blocks this save removed."""
	before = lesson.get_doc_before_save()
	if not before:
		return
	dropped = set()
	for field in EDITORJS_FIELDS:
		dropped |= link_file_urls(before.get(field))
	kept = [lesson.get(field) or "" for field in TEXT_FIELDS]
	for url in dropped:
		if any(url in text for text in kept) or named_by_other_lesson(url, lesson.name):
			continue
		delete_lesson_files(url, lesson.name)


def named_by_other_lesson(url: str, lesson: str) -> bool:
	table = frappe.qb.DocType("Course Lesson")
	for field in TEXT_FIELDS:
		rows = (
			frappe.qb.from_(table)
			.select(table.name, table[field])
			.where((table.name != lesson) & (Locate(url, table[field]) > 0))
			.run()
		)
		# LOCATE follows the column's collation; only an exact match counts.
		if any(url in (value or "") for _name, value in rows):
			return True
	return False


def delete_lesson_files(url: str, lesson: str) -> None:
	"""Delete the File rows this lesson's editor made for url: attached to the lesson, or
	uploaded unattached by the person saving it before the lesson's first save. Rows
	anyone else made for the same url are left alone, and Frappe keeps the bytes on disk
	while any row still names them."""
	rows = frappe.get_all(
		"File",
		filters={"file_url": url, "is_private": 1, "is_folder": 0},
		fields=["name", "file_url", "attached_to_doctype", "attached_to_name", "owner"],
	)
	for row in rows:
		if row.file_url != url:
			continue
		attached_here = row.attached_to_doctype == "Course Lesson" and row.attached_to_name == lesson
		uploaded_here = not row.attached_to_doctype and row.owner == frappe.session.user
		if attached_here or uploaded_here:
			# nosemgrep: lms-unjustified-ignore-permissions - the lesson's own file, and its saver edits the lesson
			frappe.delete_doc("File", row.name, ignore_permissions=True)
