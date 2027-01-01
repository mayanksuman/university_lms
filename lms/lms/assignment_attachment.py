"""Fork: an assignment's uploaded file is what its name says, and replaces the one before it."""

import io
import zipfile

import filetype
import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.files import get_upload, read_file_bytes

MIME_TYPES = {
	"Image": "image/",
	# filetype reads some .m4a and .weba files as video.
	"Audio": ("audio/", "video/mp4", "video/webm"),
	"Video": "video/",
}


# An Assignment Kit's archives, with what each starts with (a .zip may be empty).
ARCHIVES = {".zip": (b"PK\x03\x04", b"PK\x05\x06"), ".zst": b"\x28\xb5\x2f\xfd", ".tar.gz": b"\x1f\x8b"}


def stored_content(url: str | None) -> bytes | None:
	"""The bytes of the File at `url`, None when it is gone."""
	file = get_upload((url or "").split("?", 1)[0]) if url else None
	return read_file_bytes(file) if file and file.exists_on_disk() else None


def is_document(content: bytes) -> bool:
	"""A .docx, .odt or .doc."""
	if zipfile.is_zipfile(io.BytesIO(content)):
		names = zipfile.ZipFile(io.BytesIO(content)).namelist()
		return "word/document.xml" in names or content[38:77] == b"application/vnd.oasis.opendocument.text"
	return content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")


def has_content_of(kind: str, path: str, content: bytes) -> bool:
	if kind == "PDF":
		return b"%PDF-" in content[:1024]
	if kind == "Document":
		return is_document(content)
	if kind == "Assignment Kit":
		return any(path.endswith(ext) and content.startswith(start) for ext, start in ARCHIVES.items())
	if path.endswith(".svg"):
		return b"<svg" in content
	return (filetype.guess_mime(content) or "").startswith(MIME_TYPES[kind])


def validate_file_content(doc: Document, kind: str) -> None:
	"""Refuse a renamed file. Upstream's validate_file has checked the extension."""
	if kind == "Assignment Kit" and not doc.flags.attached_by_submit_py:
		frappe.throw(_("Submit an Assignment Kit by running submit.py inside the kit folder."))
	url = doc.assignment_attachment.split("?", 1)[0]
	if url.lower().startswith(("http://", "https://")):
		frappe.throw(_("Upload the file itself, not a link to it."), title=_("Wrong File Type"))
	file = get_upload(url)
	if file and not has_content_of(kind, url.lower(), read_file_bytes(file)):
		frappe.throw(_("This file is not what its name says. Upload another."), title=_("Wrong File Type"))


def delete_replaced_attachment(doc: Document) -> None:
	"""Delete the submission's File rows for the upload this save replaced. Frappe keeps the
	bytes while another File row uses them."""
	before = doc.get_doc_before_save()
	if not before or not before.assignment_attachment:
		return
	if before.assignment_attachment == doc.assignment_attachment:
		return
	attached = {
		"file_url": before.assignment_attachment,
		"attached_to_doctype": doc.doctype,
		"attached_to_name": doc.name,
		"attached_to_field": "assignment_attachment",
	}
	for name in frappe.get_all("File", attached, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - the member's own replaced upload, on a submission validate let them save
		frappe.delete_doc("File", name, ignore_permissions=True)
