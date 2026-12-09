"""Files an assignment gives its students: what its question shows (images, videos,
links to uploads) and its reference files (`reference_files`), for every submission
type but the Assignment Kit, which hands out its own kit.

An upload starts private and unattached, so only its uploader can open it. Saving
the assignment attaches the session user's uploads to it (`attached_to_field`
"question" or "reference_files"), and from then on whoever may open the assignment
may download them (File.has_permission follows the assignment's read permission). A
reference file taken off the list is deleted: it shouldn't stay downloadable.
"""

import json
import re

import frappe
from frappe import _

from lms.lms.utils import get_attachable_files

ASSIGNMENT = "LMS Assignment"
# A local file's path in the question's HTML, relative or under this site's address.
LOCAL_FILE = re.compile(r"""/(?:private/)?files/[^"'\s<>?#]+""")


def reference_files(doc) -> list[dict]:
	"""`reference_files` as [{file_url, file_name}], whatever was stored."""
	try:
		rows = json.loads(doc.get("reference_files") or "[]")
	except (TypeError, ValueError):
		rows = doc.get("reference_files")
	return [
		{"file_url": str(row.get("file_url") or ""), "file_name": str(row.get("file_name") or "")}
		for row in rows or []
		if isinstance(row, dict)
	]


def question_files(doc) -> list[str]:
	return list(dict.fromkeys(LOCAL_FILE.findall(doc.get("question") or "")))


def validate_assignment_files(doc) -> None:
	"""LMS Assignment validate: reference files are uploads of this site that the saver
	made for this assignment (or that are attached to it already)."""
	if not doc.has_value_changed("reference_files"):
		return
	rows = reference_files(doc)
	urls = [row["file_url"] for row in rows]
	if any(not re.fullmatch(LOCAL_FILE, url) for url in urls):
		frappe.throw(_("Upload reference files here; link to other sites from the question."))
	private = [url for url in urls if url.startswith("/private/")]
	attachable = get_attachable_files(private, doc, frappe.session.user)
	missing = set(private) - set(attachable)
	refused = [row["file_name"] or row["file_url"] for row in rows if row["file_url"] in missing]
	if refused:
		frappe.throw(
			_("Please upload {0} again. Only a file you uploaded can be attached.").format(
				", ".join(refused)
			),
			frappe.PermissionError,
		)
	doc.reference_files = json.dumps(rows) if rows else None


def attach_assignment_files(doc) -> None:
	"""LMS Assignment on_update: attach the saver's uploads that the question and the
	reference files use, and delete reference files taken off the list."""
	user = frappe.session.user
	for field, urls in (
		("reference_files", [row["file_url"] for row in reference_files(doc)]),
		("question", question_files(doc)),
	):
		for row in get_attachable_files(urls, doc, user).values():
			if not row.attached_to_name:
				frappe.db.set_value(
					"File",
					row.name,
					{
						"attached_to_doctype": ASSIGNMENT,
						"attached_to_name": doc.name,
						"attached_to_field": field,
					},
				)
	before = doc.get_doc_before_save()
	if not before:
		return
	kept = {row["file_url"] for row in reference_files(doc)}
	for row in reference_files(before):
		if row["file_url"] in kept:
			continue
		for name in frappe.get_all(
			"File",
			{
				"file_url": row["file_url"],
				"attached_to_doctype": ASSIGNMENT,
				"attached_to_name": doc.name,
				"attached_to_field": "reference_files",
			},
			pluck="name",
		):
			# nosemgrep: lms-unjustified-ignore-permissions - this assignment's own file, saver may edit it
			frappe.delete_doc("File", name, ignore_permissions=True)
