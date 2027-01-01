"""Uploading an archive: a kit submission from submit.py, and a teacher's base or test kit.

It is copied to disk piece by piece and never read whole into memory. Frappe's and LMS's own
uploads refuse archives from learners."""

import hashlib
import os
import tempfile
from typing import NoReturn

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from frappe.model.document import Document
from werkzeug.datastructures import FileStorage

from lms.lms.assignment_attachment import ARCHIVES
from lms.lms.learner_methods import allow_learners
from lms.lms.submission_grace import assert_open, check_archive_assignment, stop_if_replaced, ticket_time


def refuse_type() -> NoReturn:
	frappe.throw(_("Upload a .zip, .zst or .tar.gz archive."), title=_("Wrong File Type"))


@allow_learners
@frappe.whitelist(methods=["POST"])
def upload_compressed_file(assignment: str, ticket: str | None = None, batch: str | None = None) -> dict:
	"""Save the caller's .zip, .zst or .tar.gz for an Assignment Kit they may
	answer, as a private File of theirs; the submission then links its file_url.
	Only while the assignment is open, or within the grace of a submit.py ticket
	for this very archive (submission_grace.py)."""
	check_archive_assignment(assignment, batch)

	upload = frappe.request.files.get("file")
	name = (upload.filename or "") if upload else ""
	ext = next((ext for ext in ARCHIVES if name.lower().endswith(ext)), None)
	if not ext:
		refuse_type()
	received = receive_upload(upload, ARCHIVES[ext])
	try:
		# The upload took a while: a newer submit.py run may have started meanwhile.
		stop_if_replaced(ticket, assignment)
		assert_open(assignment, ticket_time(ticket, assignment, received.sha256))
		file = store_upload(received, name, ext)
	finally:
		received.discard()
	# submit.py checks the transfer against what was stored.
	return {"file_url": file.file_url, "sha256": received.sha256}


UPLOAD_CHUNK = 1024 * 1024
SIGNATURE_BYTES = 1024


class ReceivedUpload:
	"""An upload copied to a temporary file beside the private files: its path,
	size and hashes. `discard` removes the file unless store_upload took it."""

	def __init__(self, path: str, size: int, sha256: str, md5: str) -> None:
		self.path, self.size, self.sha256, self.md5 = path, size, sha256, md5

	def discard(self) -> None:
		if os.path.exists(self.path):
			os.remove(self.path)


def receive_upload(upload: FileStorage, signature: bytes | tuple[bytes, ...]) -> ReceivedUpload:
	"""Copy `upload` to disk piece by piece, never whole in memory. Its first bytes
	must be `signature`; past the
	site's file size limit it stops at once. Nothing is left behind on a refusal."""
	limit = get_max_file_size()
	sha, md5, size = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
	fd, path = tempfile.mkstemp(prefix=".upload-", dir=frappe.get_site_path("private", "files"))
	try:
		with os.fdopen(fd, "wb") as out:
			chunk = upload.stream.read(SIGNATURE_BYTES)
			if not chunk.startswith(signature):
				refuse_type()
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


def store_upload(received: ReceivedUpload, name: str, ext: str) -> Document:
	"""Make a received upload a private File of the caller's, without reading it into memory again. The bytes go to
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
		# nosemgrep: lms-unjustified-ignore-permissions - the caller's own upload, to a kit they may answer or edit, checked by each endpoint
		return file.insert(ignore_permissions=True)
	except BaseException:
		os.remove(disk_path)
		raise
