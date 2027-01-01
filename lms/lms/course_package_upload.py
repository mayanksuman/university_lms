"""Uploading a course component's package in pieces, and unpacking it as the next version."""

import json
import os
import re
import shutil
import time
import zipfile
from typing import IO

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from lms.lms.course_bookmarks import refresh_lesson_pages
from lms.lms.course_package_pdf import index_links, read_outline
from lms.lms.course_packages import (
	DOCTYPE,
	clear_access_cache,
	component_dir,
	get_row,
	list_files,
	package_root,
	require_author,
	version_dir,
)
from lms.lms.scorm import storage

UPLOADS = ".uploads"
PIECE_MAX_BYTES = 25 * 1024 * 1024  # CHUNK_SIZE in chunkedUpload.ts
DEFAULT_MAX_BYTES = 1024 * 1024 * 1024  # site config: course_package_max_bytes
STALE_UPLOAD_SECONDS = 24 * 60 * 60
# A job killed mid-way leaves Processing behind; a new upload may start after this.
PROCESSING_LOCK_SECONDS = 2 * 60 * 60
# OS clutter in ZIPs made on Windows; storage.check_archive leaves out the macOS one.
SKIPPED_NAMES = {"Thumbs.db", "desktop.ini"}


def _uploads_dir() -> str:
	return os.path.join(package_root(), UPLOADS)


def _max_bytes() -> int:
	return cint(frappe.conf.get("course_package_max_bytes")) or DEFAULT_MAX_BYTES


@frappe.whitelist(methods=["POST"])
def upload_package_piece(
	component: str, upload_id: str, chunk_byte_offset: int, total_file_size: int
) -> dict:
	"""One piece of a package upload, as uploadInChunks (frontend/src/utils/chunkedUpload.ts)
	sends it. Pieces arrive in order; the last one files the ZIP and queues unpacking. Frappe's
	and LMS's own chunked uploads check the whole file against the site's max_file_size and read
	it into memory, so packages use this."""
	piece = frappe.request.files.get("file") if frappe.request else None
	if not piece:
		frappe.throw(_("No piece was sent."))
	return receive_piece(
		component, upload_id, chunk_byte_offset, total_file_size, piece.stream, piece.filename
	)


def receive_piece(
	component: str, upload_id: str, offset: int, total_size: int, stream: IO, file_name: str | None = None
) -> dict:
	row = get_row(component)
	require_author(row.course)
	if row.status == "Processing" and _processing_recently(row):
		frappe.throw(_("This component's last upload is still being processed."))
	if not isinstance(upload_id, str) or not re.fullmatch(r"[0-9a-f]{32}", upload_id):
		frappe.throw(_("Invalid upload id"))
	total_size = cint(total_size)
	if total_size <= 0 or total_size > _max_bytes():
		frappe.throw(_("A package may be at most {0} MB.").format(_max_bytes() // (1024 * 1024)))
	part = os.path.join(_uploads_dir(), f"{row.name}-{upload_id}.part")
	received = _append_piece(part, cint(offset), total_size, stream)
	if received < total_size:
		return {"received": received}

	if not zipfile.is_zipfile(part):
		os.remove(part)
		frappe.throw(_("The package must be a ZIP file."))
	file = _file_from_part(part, row, file_name, upload_id)
	frappe.db.set_value(DOCTYPE, row.name, {"status": "Processing", "error": None})
	frappe.enqueue(
		"lms.lms.course_package_upload.process_package",
		queue="long",
		timeout=3600,
		enqueue_after_commit=True,
		component=row.name,
		file=file,
		user=frappe.session.user,
	)
	return {"received": received, "status": "Processing"}


def _append_piece(part: str, offset: int, total_size: int, stream: IO) -> int:
	"""Adds one piece to the upload's file, and returns how much of it is there."""
	data = stream.read(PIECE_MAX_BYTES + 1)
	if not data or len(data) > PIECE_MAX_BYTES:
		frappe.throw(_("A piece must hold 1 byte to {0} MB.").format(PIECE_MAX_BYTES // (1024 * 1024)))
	if offset == 0:
		os.makedirs(os.path.dirname(part), exist_ok=True)
		_remove_stale_uploads(os.path.dirname(part))
	received = os.path.getsize(part) if os.path.exists(part) else 0
	if offset != received:
		frappe.throw(_("The piece at {0} was expected, not {1}.").format(received, offset))
	if offset + len(data) > total_size:
		frappe.throw(_("The pieces are larger than the package."))
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - the component's own name and a checked upload id, under the uploads folder
	with open(part, "ab") as f:
		f.write(data)
	return offset + len(data)


def _processing_recently(row: frappe._dict) -> bool:
	return (now_datetime() - row.modified).total_seconds() < PROCESSING_LOCK_SECONDS


def _remove_stale_uploads(uploads: str) -> None:
	"""Pieces of uploads nobody finished go once a day old; checked when one starts."""
	cutoff = time.time() - STALE_UPLOAD_SECONDS
	for name in os.listdir(uploads):
		path = os.path.join(uploads, name)
		if name.endswith(".part") and os.path.getmtime(path) < cutoff:
			os.remove(path)


def _file_from_part(part: str, row: frappe._dict, file_name: str | None, upload_id: str) -> str:
	"""Moves the joined ZIP into private/files and makes its File from the path, never
	by loading a package of hundreds of MB into memory."""
	display = os.path.basename(str(file_name or "")).strip() or f"{row.title}.zip"
	if not display.lower().endswith(".zip"):
		display += ".zip"
	stored = f"{frappe.scrub(row.title)[:40] or 'package'}-{upload_id[:12]}.zip"
	os.replace(part, frappe.get_site_path("private", "files", stored))
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": display,
			"file_url": f"/private/files/{stored}",
			"is_private": 1,
			"attached_to_doctype": DOCTYPE,
			"attached_to_name": row.name,
			"file_size": os.path.getsize(frappe.get_site_path("private", "files", stored)),
		}
	)
	# The bytes are on disk already: skip the in-memory ingestion and its size cap.
	file.flags.copy_from_existing_file = True
	# nosemgrep: lms-unjustified-ignore-permissions - _require_author checked the course; this is the package the author uploaded
	file.insert(ignore_permissions=True)
	return file.name


# --- unpacking --------------------------------------------------------------------


def process_package(component: str, file: str, user: str | None = None) -> None:
	"""Background job: unpack the ZIP as the next version, index it and switch to it.
	A failure leaves the current version live and drops the new upload."""
	row = get_row(component)
	version = cint(row.version) + 1
	target = version_dir(row, version)
	tmp = f"{target}.tmp-{frappe.generate_hash(length=8)}"
	frappe.db.savepoint("course_package")
	try:
		zip_path = frappe.get_doc("File", file).get_full_path()
		count, expanded = extract_package(zip_path, tmp)
		files = list_files(tmp)
		pdfs = [path for path in files if path.lower().endswith(".pdf")]
		main = row.main_file if row.main_file in pdfs else _guess_main(pdfs)
		outline = read_outline(os.path.join(tmp, main)) if main else None
		link_index = index_links(tmp, pdfs, files)
		if os.path.exists(target):
			shutil.rmtree(target)
		os.rename(tmp, target)
	except Exception as e:
		shutil.rmtree(tmp, ignore_errors=True)
		frappe.db.rollback(save_point="course_package")
		message = str(e) if isinstance(e, frappe.ValidationError) else _("The package could not be read.")
		frappe.log_error(title=f"Course package not unpacked: {component}")
		_delete_file(file)
		frappe.db.set_value(DOCTYPE, component, {"status": "Failed", "error": message})
		_publish(component, user)
		return

	old_package = row.package
	values = {
		"version": version,
		"package": file,
		"status": "Ready",
		"error": None,
		"file_count": count,
		"expanded_bytes": expanded,
		"main_file": main,
		"outline": json.dumps(outline) if outline else None,
		"link_index": json.dumps(link_index),
	}
	frappe.db.set_value(DOCTYPE, component, values)
	row.update(values)
	frappe.db.set_value(DOCTYPE, component, "lost_bookmarks", json.dumps(refresh_lesson_pages(row, outline)))
	if old_package and old_package != file:
		_delete_file(old_package)
	_remove_other_versions(row, version)
	clear_access_cache(component)
	_publish(component, user)


def _publish(component: str, user: str | None) -> None:
	frappe.publish_realtime(
		"lms_course_component", {"component": component}, user=user or frappe.session.user, after_commit=True
	)


def _delete_file(file: str | None) -> None:
	if file and frappe.db.exists("File", file):
		# nosemgrep: lms-unjustified-ignore-permissions - the component's own package file, replaced or rejected
		frappe.delete_doc("File", file, ignore_permissions=True)


def _remove_other_versions(row: frappe._dict, keep: int) -> None:
	folder = component_dir(row)
	for name in os.listdir(folder) if os.path.isdir(folder) else []:
		if name != f"v{keep}":
			shutil.rmtree(os.path.join(folder, name), ignore_errors=True)


def _guess_main(pdfs: list[str]) -> str | None:
	at_root = [path for path in pdfs if "/" not in path]
	return at_root[0] if len(at_root) == 1 else None


def _single_root(names: list[str]) -> str:
	"""The prefix to strip when every entry sits under one top-level folder."""
	tops = {name.split("/", 1)[0] for name in names}
	if len(tops) == 1 and all("/" in name for name in names):
		return f"{tops.pop()}/"
	return ""


def extract_package(zip_path: str | IO, dest: str) -> tuple[int, int]:
	"""Unpacks into dest, a new folder, under the limits and path checks of a SCORM package.
	Returns the file count and expanded bytes."""
	with zipfile.ZipFile(zip_path) as archive:
		members = [
			(name, info)
			for name, info in storage.check_archive(archive)
			if not info.is_dir() and name.rsplit("/", 1)[-1] not in SKIPPED_NAMES
		]
		if not members:
			frappe.throw(_("The package is empty."))
		prefix = _single_root([name for name, _info in members])
		os.makedirs(dest)
		deadline = time.monotonic() + storage.MAX_SECONDS
		budget = left = storage.get_max_expanded_bytes()
		for name, info in members:
			target = os.path.join(dest, name.removeprefix(prefix))
			left -= storage.write_member(archive, info, target, left, deadline)
	return len(members), budget - left
