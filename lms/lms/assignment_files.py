"""Fork: files an assignment gives its learners: what its question shows (images, videos, links
to uploads) and its reference files, for every type but the Assignment Kit, which hands out
its own kit.

An upload starts private and unattached, so only its uploader can open it. Saving the
assignment attaches the saver's uploads to it, and `serve_file` gives an attached file to
whoever may open the assignment: learners hold no File permission. A reference file taken off
the list is deleted: it shouldn't stay downloadable."""

import json
import re
from urllib.parse import quote, unquote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from werkzeug.wrappers import Response

from lms.lms.access.assessment import can_access_assessment
from lms.lms.doctype.course_lesson import course_lesson
from lms.lms.files import get_attachable_files, get_private_path
from lms.lms.learner_methods import allow_learners
from lms.lms.private_media import rewrite_private_media_links

ASSIGNMENT = "LMS Assignment"
FIELDS = ("question", "reference_files")
# A private upload's path in the question's HTML, relative or under this site's address.
PRIVATE_FILE = re.compile(r"""/private/files/[^"'\s<>?#]+""")


def reference_files(doc: Document | dict) -> list[dict]:
	"""`reference_files` as [{file_url, file_name}], whatever was stored."""
	rows = frappe.parse_json(doc.get("reference_files") or "[]")
	return [
		{"file_url": str(row.get("file_url") or ""), "file_name": str(row.get("file_name") or "")}
		for row in rows
		if isinstance(row, dict)
	]


def validate_assignment_files(doc: Document) -> None:
	"""From validate: a new reference file is the saver's own upload."""
	if not doc.has_value_changed("reference_files"):
		return
	rows = reference_files(doc)
	attachable = get_attachable_files([row["file_url"] for row in rows], doc, frappe.session.user)
	refused = [
		row["file_name"] or row["file_url"]
		for row in rows
		if row["file_url"] not in attachable or not PRIVATE_FILE.fullmatch(row["file_url"])
	]
	if refused:
		frappe.throw(
			_("Please upload {0} again. Only a file you uploaded can be attached.").format(
				", ".join(refused)
			),
			frappe.PermissionError,
		)
	doc.reference_files = json.dumps(rows) if rows else None


def attach_assignment_files(doc: Document) -> None:
	"""From on_update: attach the saver's uploads that the question and the reference files use,
	and delete the reference files taken off the list."""
	listed = [row["file_url"] for row in reference_files(doc)]
	for field, urls in (
		("reference_files", listed),
		("question", list(dict.fromkeys(PRIVATE_FILE.findall(doc.question or "")))),
	):
		for row in get_attachable_files(urls, doc, frappe.session.user).values():
			if not row.attached_to_name:
				attached = {
					"attached_to_doctype": ASSIGNMENT,
					"attached_to_name": doc.name,
					"attached_to_field": field,
				}
				frappe.db.set_value("File", row.name, attached)
	before = doc.get_doc_before_save()
	dropped = {row["file_url"] for row in reference_files(before or {})} - set(listed)
	if not dropped:
		return
	for name in frappe.get_all(
		"File",
		{
			"file_url": ["in", list(dropped)],
			"attached_to_doctype": ASSIGNMENT,
			"attached_to_name": doc.name,
			"attached_to_field": "reference_files",
		},
		pluck="name",
	):
		# nosemgrep: lms-unjustified-ignore-permissions - this assignment's own file, and the saver edits it
		frappe.delete_doc("File", name, ignore_permissions=True)


def serve_assignment_files(assignment: dict) -> dict:
	"""From get_assignment: its private files under `serve_file`."""
	endpoint = (
		f"/api/method/lms.lms.assignment_files.serve_file?assignment={quote(assignment['name'])}&file_url="
	)
	assignment["question"] = rewrite_private_media_links(assignment["question"], endpoint)
	assignment["reference_files"] = [
		{**row, "file_url": endpoint + quote(row["file_url"])} for row in reference_files(assignment)
	]
	return assignment


# The same ceiling as the lesson and quiz media endpoints: a 429 shows only as a broken image.
@allow_learners
@frappe.whitelist(methods=["GET"])
@rate_limit(limit=20000, seconds=60 * 60, user_based=True)
def serve_file(assignment: str, file_url: str) -> Response:
	"""Stream a file attached to an assignment to whoever may open the assignment."""
	if not can_access_assessment(ASSIGNMENT, assignment):
		raise frappe.PermissionError
	return serve_attached(unquote(file_url), ASSIGNMENT, assignment, FIELDS)


def serve_attached(file_url: str, doctype: str, name: str, fields: tuple[str, ...]) -> Response:
	"""Stream the private file at `file_url` if it is attached to that record's `fields`. The
	caller has checked who asks."""
	relative_path = get_private_path(file_url)
	attached = frappe.get_all(
		"File",
		{
			"file_url": file_url,
			"is_private": 1,
			"attached_to_doctype": doctype,
			"attached_to_name": name,
			"attached_to_field": ["in", fields],
		},
		["file_name", "file_url"],
	)
	# The filter ignores case; the bytes on disk belong to one exact path.
	file = next((row for row in attached if row.file_url == file_url), None)
	if not file:
		raise frappe.PermissionError
	download_name = course_lesson._download_name(file.file_name, relative_path)
	return course_lesson._serve_private_file(relative_path, download_name)
