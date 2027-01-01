"""Fork: reading and writing archives, and every submitted file of an assignment in one."""

import hashlib
import io
import re
import tarfile
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import PurePosixPath
from typing import IO, Literal

import frappe
from compression import zstd
from frappe import _
from frappe.core.api.file import get_max_extract_members, get_max_extract_size

from lms.lms.files import get_upload, read_file_bytes

ArchiveFormat = Literal["zip", "zst"]
# A repeated file smaller than this is written again.
LINK_FROM = 64 << 10
# For a batch's archive: slow, and it finds learners' near-identical files far apart.
STRONG = {
	zstd.CompressionParameter.compression_level: 19,
	zstd.CompressionParameter.enable_long_distance_matching: 1,
	zstd.CompressionParameter.window_log: 27,
}


def safe_path(name: str) -> str | None:
	"""`name` as a relative archive path, or None if it is absolute, has a drive letter
	or a '..' component (refused, not stripped)."""
	name = name.replace("\\", "/")
	if name.startswith("/") or re.match(r"[A-Za-z]:", name) or "\0" in name:
		return None
	parts = [p for p in name.split("/") if p not in ("", ".")]
	return None if not parts or ".." in parts else "/".join(parts)


def _zip_name(info: zipfile.ZipInfo) -> str:
	# Many tools write UTF-8 names without the UTF-8 flag; zipfile decodes those as cp437.
	if info.flag_bits & 0x800:
		return info.filename
	try:
		return info.filename.encode("cp437").decode("utf-8")
	except UnicodeError:
		return info.filename


def uncompress(content: bytes, file_name: str) -> list[tuple[str, bytes]]:
	"""The regular files in a .zip, a tar (plain, .gz, .zst...) or a single-file .zst, as
	(relative path, bytes). Unsafe paths, links and devices are skipped. Throws when the
	content passes Frappe's unzip limits, counting real bytes, so a bomb stops early."""
	max_size, max_members = get_max_extract_size(), get_max_extract_members()
	files: list[tuple[str, bytes]] = []
	total = 0
	for name, stream in _members(content, file_name):
		if not (path := safe_path(name)):
			continue
		if len(files) >= max_members:
			frappe.throw(_("{0} contains more than {1} files.").format(file_name, max_members))
		data = stream.read(max_size - total + 1)
		total += len(data)
		if total > max_size:
			frappe.throw(_("{0} extracts to more than {1} MB.").format(file_name, max_size // 1048576))
		files.append((path, data))
	return files


def _members(content: bytes, file_name: str) -> Iterator[tuple[str, IO[bytes]]]:
	"""Each regular file's name and open stream, good until the next one is asked for."""
	if zipfile.is_zipfile(io.BytesIO(content)):
		yield from _zip_members(content)
		return
	try:
		archive = tarfile.open(fileobj=io.BytesIO(content), mode="r:*")
	except tarfile.ReadError:
		archive = None
	if archive:
		with archive:
			for member in archive:
				if member.isreg():
					yield member.name, archive.extractfile(member)
	elif content.startswith(b"\x28\xb5\x2f\xfd"):
		# A single compressed file, not a tar: named after the archive without .zst.
		with zstd.ZstdFile(io.BytesIO(content)) as f:
			yield PurePosixPath(file_name).stem, f
	else:
		frappe.throw(_("{0} is not a zip, tar or zst archive.").format(file_name))


def _zip_members(content: bytes) -> Iterator[tuple[str, IO[bytes]]]:
	with zipfile.ZipFile(io.BytesIO(content)) as zf:
		for info in zf.infolist():
			if not info.is_dir():
				with zf.open(info) as f:
					yield _zip_name(info), f


def compress(files: list[tuple[str, bytes]], fmt: ArchiveFormat) -> bytes:
	"""`files` as (path, bytes) in a .zip or a .tar.zst."""
	buffer = io.BytesIO()
	if fmt == "zip":
		with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
			for path, content in files:
				archive.writestr(path, content)
		return buffer.getvalue()
	now = frappe.utils.now_datetime().timestamp()
	with tarfile.open(fileobj=buffer, mode="w:zst") as archive:
		for path, content in files:
			info = tarfile.TarInfo(path)
			info.size, info.mtime = len(content), now
			archive.addfile(info, io.BytesIO(content))
	return buffer.getvalue()


def write_archive(path: str, files: Iterable[tuple[str, bytes]], fmt: ArchiveFormat) -> None:
	"""`compress` straight to disk, holding one of `files` at a time. A large file seen before,
	such as a group's in each member's submission, is kept once: a .tar.zst links to the first,
	a zip lists it in _duplicates.txt."""
	first: dict[bytes, str] = {}
	copies = []
	is_zip = fmt == "zip"
	with (
		zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
		if is_zip
		else tarfile.open(path, "w:zst", options=STRONG)
	) as archive:
		for name, content in files:
			original = name
			if len(content) >= LINK_FROM:
				original = first.setdefault(hashlib.sha256(content).digest(), name)
			if not is_zip:
				archive.addfile(_tar_entry(name, content, original), io.BytesIO(content))
			elif original == name:
				archive.writestr(name, content)
			else:
				copies.append(f"{name} = {original}")
		if copies:
			archive.writestr("_duplicates.txt", "\n".join(copies))


def _tar_entry(name: str, content: bytes, original: str) -> tarfile.TarInfo:
	info = tarfile.TarInfo(name)
	info.mtime = frappe.utils.now_datetime().timestamp()
	if original == name:
		info.size = len(content)
	else:
		info.type, info.linkname = tarfile.LNKTYPE, original
	return info


def file_part(text: str) -> str:
	"""`text` as one file name: a roll number like 2023/CS/01 makes no folders."""
	return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", text).strip() or "_"


def submitted_files(
	assignment: str, submissions: list[frappe._dict], errors: list[str]
) -> Iterator[tuple[str, bytes]]:
	"""Each of `submissions`' file, named <roll number or username>_<assignment>; an Assignment
	Kit's is unpacked into a folder of that name. One that is gone, or can't be unpacked and so
	comes as it was uploaded, is named in `errors`."""
	is_kit = frappe.db.get_value("LMS Assignment", assignment, "type") == "Assignment Kit"
	members = [submission.member for submission in submissions]
	users = {
		user.name: user.roll_number or user.username or user.name
		for user in frappe.get_all("User", {"name": ["in", members]}, ["name", "username", "roll_number"])
	}
	for submission in submissions:
		name = file_part(f"{users.get(submission.member, submission.member)}_{assignment}")
		url = submission.assignment_attachment.split("?", 1)[0]
		file = get_upload(url)
		if not file or not file.exists_on_disk():
			errors.append(f"{name}: file not found ({url})")
			continue
		content = read_file_bytes(file)
		if is_kit:
			yield from _unpacked(name, PurePosixPath(url).name, content, errors)
		else:
			yield name + PurePosixPath(url).suffix, content


def _unpacked(folder: str, file_name: str, content: bytes, errors: list[str]) -> Iterator[tuple[str, bytes]]:
	try:
		files = uncompress(content, file_name)
	except Exception as error:
		frappe.clear_last_message()  # told in `errors`, not in a popup
		errors.append(f"{folder}: could not unpack {file_name}: {error}")
		files = [(file_name, content)]
	for path, data in files:
		yield f"{folder}/{path}", data


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def download_submissions(assignment: str, fmt: ArchiveFormat = "zip") -> None:
	"""The files of the assignment's submissions that the caller reviews. _errors.txt lists
	the missing ones."""
	# get_list: only the submissions the caller may read.
	submissions = frappe.get_list(
		"LMS Assignment Submission",
		filters={"assignment": assignment, "assignment_attachment": ["is", "set"]},
		fields=["member", "assignment_attachment"],
		limit=0,
	)
	if not submissions:
		frappe.throw(_("There are no submitted files to download."))
	errors: list[str] = []
	# shortcut: built in memory, fine for a class's uploads; stream it to disk if they get large.
	files = list(submitted_files(assignment, submissions, errors))
	if errors:
		files.append(("_errors.txt", "\n".join(errors).encode()))
	frappe.response["filename"] = (
		f"{file_part(assignment)}_submissions.{'zip' if fmt == 'zip' else 'tar.zst'}"
	)
	frappe.response["filecontent"] = compress(files, fmt)
	frappe.response["type"] = "download"
