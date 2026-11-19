"""Server-side rules for an assignment submission's uploaded file.

A submission keeps one file: when the learner uploads a new one, the file it
replaces is deleted (`remove_replaced_attachment`). Once graded, the learner
can't replace it or change their answer (`keep_graded_attachment`), so what was
graded is never lost.

The upload picker filters files by type only in the browser, so a submission
saved through the API skips it, and a renamed file passes an extension check.
`validate_attachment_type` reads the stored file and checks its signature (its
"magic number") against the formats each assignment type takes. Upstream's
extension check for Audio stays in the controller and runs first. Its own module
so the upstream controller gains only one-line hooks.
"""

import io
import zipfile

import frappe
from frappe import _

from lms.lms.utils import PRIVILEGED_ROLES


def _is_pdf(content: bytes) -> bool:
	# The PDF spec lets a reader find the header within the first 1024 bytes.
	return b"%PDF-" in content[:1024]


def _is_png(content: bytes) -> bool:
	return content.startswith(b"\x89PNG\r\n\x1a\n")


def _is_jpeg(content: bytes) -> bool:
	return content.startswith(b"\xff\xd8\xff")


def _zip_names(content: bytes) -> list[str]:
	if not content.startswith(b"PK\x03\x04"):
		return []
	try:
		return zipfile.ZipFile(io.BytesIO(content)).namelist()
	except zipfile.BadZipFile:
		return []


def _is_docx(content: bytes) -> bool:
	return "word/document.xml" in _zip_names(content)


def _is_odt(content: bytes) -> bool:
	# An OpenDocument file starts with an uncompressed `mimetype` entry naming its type.
	return content[30:38] == b"mimetype" and b"application/vnd.oasis.opendocument.text" in content[:100]


def _is_doc(content: bytes) -> bool:
	# Word 97-2003 is an OLE2 compound file.
	return content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")


def _is_m4a(content: bytes) -> bool:
	# AAC in an MP4 container: an `ftyp` box naming the M4A brand.
	return content[4:8] == b"ftyp" and b"M4A " in content[8:64]


def _is_opus(content: bytes) -> bool:
	# Opus in an Ogg container: the first page carries the OpusHead packet.
	return content.startswith(b"OggS") and b"OpusHead" in content[:64]


# Each assignment type's formats: the extensions it takes, and the check each
# extension's content must pass. Audio extensions also pass upstream's list.
FORMATS = {
	"PDF": {".pdf": _is_pdf},
	"Image": {
		".png": _is_png,
		".jpg": _is_jpeg,
		".jpeg": _is_jpeg,
	},
	"Document": {".docx": _is_docx, ".odt": _is_odt, ".doc": _is_doc},
	"Audio": {".m4a": _is_m4a, ".ogg": _is_opus},
}

MESSAGES = {
	"PDF": lambda: _("Only PDF files are allowed."),
	"Image": lambda: _("Upload a PNG or JPG image."),
	"Document": lambda: _("Only document file of type .doc, .docx or .odt are allowed."),
	"Audio": lambda: _("Upload AAC (.m4a) or Opus (.ogg) audio."),
}


def _stored_content(file_url: str) -> bytes | None:
	"""The bytes of the File stored at exactly `file_url`, or None if none is."""
	rows = frappe.get_all("File", filters={"file_url": file_url}, fields=["name", "file_url"])
	# tabFile.file_url is case-insensitive; only the exact URL is the file.
	name = next((row.name for row in rows if row.file_url == file_url), None)
	if not name:
		return None
	content = frappe.get_doc("File", name).get_content()
	return content.encode() if isinstance(content, str) else content


def validate_attachment_type(doc) -> None:
	"""Refuse a file whose extension or content isn't one of its assignment type's formats.

	A link to another site is refused: its content can't be checked. A local path
	no File backs serves nothing, so it has only its extension checked.
	"""
	if not doc.assignment_attachment or not doc.has_value_changed("assignment_attachment"):
		return
	kind = frappe.db.get_value("LMS Assignment", doc.assignment, "type")
	formats = FORMATS.get(kind)
	if not formats:
		return
	if doc.assignment_attachment.lower().startswith(("http://", "https://")):
		frappe.throw(_("Upload the file itself, not a link to it."), title=_("Wrong File Type"))
	path = doc.assignment_attachment.split("?", 1)[0].lower()
	check = next((check for ext, check in formats.items() if path.endswith(ext)), None)
	content = _stored_content(doc.assignment_attachment.split("?", 1)[0]) if check else None
	if not check or (content is not None and not check(content)):
		frappe.throw(MESSAGES[kind](), title=_("Wrong File Type"))


def keep_graded_attachment(doc) -> None:
	"""Refuse a learner's new file, or changed answer, on a graded submission."""
	if doc.is_new() or PRIVILEGED_ROLES & set(frappe.get_roles()):
		return
	before = doc.get_doc_before_save()
	if (
		before
		and before.status in ("Pass", "Fail")
		and (doc.has_value_changed("assignment_attachment") or doc.has_value_changed("answer"))
	):
		frappe.throw(_("This submission has been graded, so it can't be changed."))


def remove_replaced_attachment(doc) -> None:
	"""Delete the File the submission's attachment pointed at before this save.

	Only a File row attached to this submission's `assignment_attachment` is
	deleted, so a file used elsewhere (an image in the answer, another document)
	stays. Frappe removes the bytes on disk after commit, and only when no other
	File row uses the same URL.
	"""
	previous = doc.get_doc_before_save()
	old_url = previous.get("assignment_attachment") if previous else None
	if not old_url or old_url == doc.assignment_attachment:
		return
	replaced = frappe.get_all(
		"File",
		filters={
			"file_url": old_url,
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"attached_to_field": "assignment_attachment",
		},
		pluck="name",
	)
	for name in replaced:
		# nosemgrep: lms-unjustified-ignore-permissions - the learner saving the submission owns its attachment; only this submission's replaced file is removed
		frappe.delete_doc("File", name, ignore_permissions=True)
