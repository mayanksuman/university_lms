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

Frappe's upload_file refuses a .zip, .zst or .tar.gz from anyone without desk
access, which is every learner, so an Assignment Kit's file uploads through
`upload_compressed_file` instead.
"""

import hashlib
import io
import os
import tempfile
import zipfile

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError

from lms.lms.submission_grace import assert_open, check_archive_assignment, stop_if_replaced, ticket_time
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


def _is_zip(content: bytes) -> bool:
	# A local file header, or the end-of-central-directory record of an empty archive.
	return content.startswith((b"PK\x03\x04", b"PK\x05\x06"))


def _is_zstd(content: bytes) -> bool:
	return content.startswith(b"\x28\xb5\x2f\xfd")


def _is_gzip(content: bytes) -> bool:
	return content.startswith(b"\x1f\x8b")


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
	"Assignment Kit": {".zip": _is_zip, ".zst": _is_zstd, ".tar.gz": _is_gzip},
}

MESSAGES = {
	"PDF": lambda: _("Only PDF files are allowed."),
	"Image": lambda: _("Upload a PNG or JPG image."),
	"Document": lambda: _("Only document file of type .doc, .docx or .odt are allowed."),
	"Audio": lambda: _("Upload AAC (.m4a) or Opus (.ogg) audio."),
	"Assignment Kit": lambda: _("Upload a .zip, .zst or .tar.gz archive."),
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


def submit_py_only(doc) -> None:
	"""An Assignment Kit's file is set by a learner only through submit.py
	(submission_grace.attach_archive), not the UI, frappe.client or the desk."""
	if not doc.flags.attached_by_submit_py and not PRIVILEGED_ROLES & set(frappe.get_roles()):
		frappe.throw(_("Submit an Assignment Kit by running submit.py inside the kit folder."))


def validate_attachment_type(doc) -> None:
	"""Refuse a file whose extension or content isn't one of its assignment type's formats.

	A link to another site is refused: its content can't be checked. A local path
	no File backs serves nothing, so it has only its extension checked.
	"""
	if not doc.has_value_changed("assignment_attachment"):
		return
	if doc.is_new() and not doc.assignment_attachment:
		return  # sets no file: e.g. a group-mate's submission, made when their captain submits
	kind = frappe.db.get_value("LMS Assignment", doc.assignment, "type")
	if kind == "Assignment Kit":
		submit_py_only(doc)
	if not doc.assignment_attachment:
		return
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


@frappe.whitelist(methods=["POST"])
def upload_compressed_file(assignment: str, ticket: str | None = None, batch: str | None = None) -> dict:
	"""Save the caller's .zip, .zst or .tar.gz for an Assignment Kit they may
	answer, as a private File of theirs; the submission then links its file_url.
	Only while the assignment is open, or within the grace of a submit.py ticket
	for this very archive (submission_grace.py)."""
	check_archive_assignment(assignment, batch)

	upload = frappe.request.files.get("file")
	name = (upload.filename or "") if upload else ""
	ext = next((ext for ext in FORMATS["Assignment Kit"] if name.lower().endswith(ext)), None)
	if not ext:
		frappe.throw(MESSAGES["Assignment Kit"](), title=_("Wrong File Type"))
	received = receive_upload(upload, FORMATS["Assignment Kit"][ext], MESSAGES["Assignment Kit"])
	try:
		# The upload took a while: a newer submit.py run may have started meanwhile.
		stop_if_replaced(ticket, assignment)
		assert_open(assignment, ticket_time(ticket, assignment, received.sha256))
		file = store_upload(received, name, ext)
	finally:
		received.discard()
	# submit.py checks the transfer against what was stored.
	return {**file.as_dict(), "sha256": received.sha256}


UPLOAD_CHUNK = 1024 * 1024
SIGNATURE_BYTES = 1024


class ReceivedUpload:
	"""An upload copied to a temporary file beside the private files: its path,
	size and hashes. `discard` removes the file unless store_upload took it."""

	def __init__(self, path: str, size: int, sha256: str, md5: str):
		self.path, self.size, self.sha256, self.md5 = path, size, sha256, md5

	def discard(self) -> None:
		if os.path.exists(self.path):
			os.remove(self.path)


def receive_upload(upload, check, message) -> ReceivedUpload:
	"""Copy `upload` to disk piece by piece, never whole in memory. Its first bytes
	must pass `check` (a format signature), else `message()` is thrown; past the
	site's file size limit it stops at once. Nothing is left behind on a refusal."""
	limit = get_max_file_size()
	sha, md5, size = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
	fd, path = tempfile.mkstemp(prefix=".upload-", dir=frappe.get_site_path("private", "files"))
	try:
		with os.fdopen(fd, "wb") as out:
			chunk = upload.stream.read(SIGNATURE_BYTES)
			if not check(chunk):
				frappe.throw(message(), title=_("Wrong File Type"))
			while chunk:
				size += len(chunk)
				if size > limit:
					frappe.throw(
						_("File size exceeded the maximum allowed size of {0} MB").format(limit / 1048576),
						MaxFileSizeReachedError,
					)
				sha.update(chunk)
				md5.update(chunk)
				out.write(chunk)
				chunk = upload.stream.read(UPLOAD_CHUNK)
	except BaseException:
		os.remove(path)
		raise
	return ReceivedUpload(path, size, sha.hexdigest(), md5.hexdigest())


def store_upload(received: ReceivedUpload, name: str, ext: str):
	"""Make a received upload a private File of the caller's, under their own File
	permissions, without reading it into memory again. The bytes go to
	private/files (Frappe's v1 file storage, which the sites use) under a free
	name that keeps the archive extension whole (".tar.gz"), and the File row
	points at them."""
	stem, folder = name[: -len(ext)], frappe.get_site_path("private", "files")
	disk_name = name
	while os.path.exists(os.path.join(folder, disk_name)):
		disk_name = f"{stem}-{frappe.generate_hash(length=6)}{ext}"
	disk_path = os.path.join(folder, disk_name)
	os.replace(received.path, disk_path)
	frappe.db.after_rollback.add(lambda: os.path.exists(disk_path) and os.remove(disk_path))
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": name,
			"is_private": 1,
			"file_url": f"/private/files/{disk_name}",
			"file_size": received.size,
			"content_hash": received.md5,
		}
	)
	file.flags.copy_from_existing_file = True  # the bytes are on disk already: don't read them back
	try:
		return file.insert()
	except BaseException:
		os.remove(disk_path)
		raise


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
