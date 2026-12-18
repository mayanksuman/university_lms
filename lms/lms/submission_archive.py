"""Safe archive reading and writing, and the download of every submission of an assignment.

Frappe's own `File.unzip` reads only zip, drops folders and makes File records, so
only its extraction limits (max_zip_extract_size / max_zip_extract_members) are reused.
"""

import hashlib
import io
import os
import re
import shutil
import tarfile
import time
import zipfile
from pathlib import PurePosixPath

import frappe
from compression import zstd
from frappe import _
from frappe.core.api.file import get_max_extract_members, get_max_extract_size

from lms.lms.assignment_attachment import FORMATS
from lms.lms.utils import PRIVILEGED_ROLES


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

	def add(name: str, stream) -> None:
		nonlocal total
		if not (path := safe_path(name)):
			return
		if len(files) >= max_members:
			frappe.throw(_("{0} contains more than {1} files.").format(file_name, max_members))
		data = stream.read(max_size - total + 1)
		total += len(data)
		if total > max_size:
			frappe.throw(_("{0} extracts to more than {1} MB.").format(file_name, max_size // 1048576))
		files.append((path, data))

	if zipfile.is_zipfile(io.BytesIO(content)):
		with zipfile.ZipFile(io.BytesIO(content)) as zf:
			for info in zf.infolist():
				if not info.is_dir():
					with zf.open(info) as f:
						add(_zip_name(info), f)
		return files
	try:
		with tarfile.open(fileobj=io.BytesIO(content), mode="r:*") as tf:
			for member in tf:
				if member.isreg():
					add(member.name, tf.extractfile(member))
		return files
	except tarfile.ReadError:
		pass
	if content.startswith(b"\x28\xb5\x2f\xfd"):
		# A single compressed file, not a tar: named after the archive without .zst.
		with zstd.ZstdFile(io.BytesIO(content)) as f:
			add(PurePosixPath(file_name).stem, f)
		return files
	frappe.throw(_("{0} is not a zip, tar or zst archive.").format(file_name))


def compress(files: list[tuple[str, bytes]], fmt: str) -> bytes:
	"""`files` as (path, bytes) packed into a zip (fmt "zip") or a .tar.zst (fmt "zst")."""
	buffer = io.BytesIO()
	if fmt == "zip":
		with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
			for path, data in files:
				zf.writestr(path, data)
	elif fmt == "zst":
		now = frappe.utils.now_datetime().timestamp()
		with tarfile.open(fileobj=buffer, mode="w:zst") as tf:
			for path, data in files:
				info = tarfile.TarInfo(path)
				info.size, info.mtime = len(data), now
				tf.addfile(info, io.BytesIO(data))
	else:
		raise ValueError(fmt)
	return buffer.getvalue()


# Nothing an archive holds extracts as executable, whatever the source file's mode.
FILE_MODE = 0o644


# Already compressed: a zip stores them as they are (Deflate would gain ~0-3% at most
# of the build's CPU time).
STORED_SUFFIXES = frozenset(
	(
		".7z .bz2 .docx .epub .gif .gz .jar .jpeg .jpg .mkv .mov .mp3 .mp4 .odg .odp .ods .odt "
		".ogg .pdf .png .pptx .rar .tgz .webm .webp .whl .xlsx .xz .zip .zst"
	).split()
)
# Smaller files are written again: a duplicate's record would save next to nothing.
DEDUPE_MIN = 64 << 10
# A .tar.zst: high level, and long-distance matching across files (students' near-identical
# code and notebooks). One thread: worker threads gained little and held tens of MB.
ZSTD_OPTIONS = {
	zstd.CompressionParameter.compression_level: 19,
	zstd.CompressionParameter.enable_long_distance_matching: 1,
	zstd.CompressionParameter.window_log: 27,
}
DUPLICATES_NOTE = "_duplicates.txt"


class ArchiveWriter:
	"""A zip or .tar.zst written straight to `path`, one entry at a time, so neither the
	archive nor a large source file is ever held in memory. Every entry is mode 0644.

	A file seen before (same bytes, at least DEDUPE_MIN) is held once: a .tar.zst links
	it to the first copy (a hard link, extracted as a file of its own); a zip lists it in
	_duplicates.txt in the first entry's top folder. A zip stores already-compressed files
	as they are."""

	def __init__(self, path: str, fmt: str):
		if fmt not in ("zip", "zst"):
			raise ValueError(fmt)
		self.path, self.fmt = path, fmt
		self.seen, self.duplicates, self.root = {}, [], ""

	def __enter__(self):
		if self.fmt == "zip":
			self.archive = zipfile.ZipFile(self.path, "w", zipfile.ZIP_DEFLATED, allowZip64=True)
		else:
			self.stream = zstd.ZstdFile(self.path, "w", options=ZSTD_OPTIONS)
			self.archive = tarfile.open(fileobj=self.stream, mode="w|")
		return self

	def __exit__(self, *exc):
		try:
			if self.duplicates and not exc[0]:
				lines = [
					"Each file on the left is the same as the one on the right, which this archive holds.",
					"",
				]
				lines += [f"{name} -> {first}" for name, first in self.duplicates]
				self._write_bytes(self.root + DUPLICATES_NOTE, ("\n".join(lines) + "\n").encode())
			self.archive.close()
		finally:
			if self.fmt == "zst":
				self.stream.close()

	def _first(self, arcname: str, digest: str | None) -> bool:
		"""Whether this is the first copy of these bytes; a later one is listed (zip) or linked (tar)."""
		if not self.root and "/" in arcname:
			self.root = arcname.split("/", 1)[0] + "/"
		if digest is None or digest not in self.seen:
			if digest:
				self.seen[digest] = arcname
			return True
		first = self.seen[digest]
		if self.fmt == "zip":
			self.duplicates.append((arcname, first))
		else:
			info = tarfile.TarInfo(arcname)
			info.type, info.linkname, info.mtime, info.mode = tarfile.LNKTYPE, first, time.time(), FILE_MODE
			self.archive.addfile(info)
		return False

	@staticmethod
	def _compression(arcname: str) -> int:
		suffix = PurePosixPath(arcname).suffix.lower()
		return zipfile.ZIP_STORED if suffix in STORED_SUFFIXES else zipfile.ZIP_DEFLATED

	def add_bytes(self, arcname: str, data: bytes) -> None:
		if self._first(arcname, hashlib.sha256(data).hexdigest() if len(data) >= DEDUPE_MIN else None):
			self._write_bytes(arcname, data)

	def _write_bytes(self, arcname: str, data: bytes) -> None:
		if self.fmt == "zip":
			info = zipfile.ZipInfo(arcname, time.localtime()[:6])
			info.external_attr, info.compress_type = (0o100000 | FILE_MODE) << 16, self._compression(arcname)
			self.archive.writestr(info, data)
		else:
			info = tarfile.TarInfo(arcname)
			info.size, info.mtime, info.mode = len(data), time.time(), FILE_MODE
			self.archive.addfile(info, io.BytesIO(data))

	def add_file(self, arcname: str, source: str) -> None:
		digest = None
		if os.path.getsize(source) >= DEDUPE_MIN:
			with open(source, "rb") as src:
				digest = hashlib.file_digest(src, "sha256").hexdigest()
		if not self._first(arcname, digest):
			return
		with open(source, "rb") as src:
			if self.fmt == "zip":
				info = zipfile.ZipInfo.from_file(source, arcname)
				info.external_attr, info.compress_type = (
					(0o100000 | FILE_MODE) << 16,
					self._compression(arcname),
				)
				with self.archive.open(info, "w", force_zip64=True) as dst:
					shutil.copyfileobj(src, dst, 1 << 20)
			else:
				info = self.archive.gettarinfo(source, arcname)
				info.mode, info.uid, info.gid, info.uname, info.gname = FILE_MODE, 0, 0, "", ""
				self.archive.addfile(info, src)


def _stored_source(file_url: str) -> str | bytes | None:
	"""The disk path of the File stored at exactly `file_url`, its bytes when it isn't on
	local disk, or None if no File is stored there."""
	rows = frappe.get_all("File", filters={"file_url": file_url}, fields=["name", "file_url"])
	# tabFile.file_url is case-insensitive; only the exact URL is the file.
	name = next((row.name for row in rows if row.file_url == file_url), None)
	if not name:
		return None
	file = frappe.get_doc("File", name)
	try:
		path = file.get_full_path()
		if path and os.path.isfile(path):
			return path
	except Exception:
		frappe.clear_last_message()
	content = file.get_content()
	return content.encode() if isinstance(content, str) else content


def assignment_entries(doc, submissions: list, users: dict, errors: list):
	"""(path in the archive, disk path or bytes) for each submitted file of assignment `doc`.

	A file is named <roll number or username>_<assignment>; an Assignment Kit submission becomes
	a folder of that name holding its extracted files. Files that are missing or can't be
	extracted go to `errors` (a broken archive is included as uploaded)."""
	for sub in submissions:
		user = users.get(sub.member)
		base = _file_part(f"{(user and (user.roll_number or user.username)) or sub.member}_{doc.name}")
		url = sub.assignment_attachment.split("?", 1)[0]
		source = _stored_source(url)
		if source is None:
			errors.append(f"{base}: file not found ({url})")
			continue
		original = url.rsplit("/", 1)[-1]
		if doc.type != "Assignment Kit":
			yield base + PurePosixPath(original).suffix, source
			continue
		if isinstance(source, str):
			with open(source, "rb") as f:
				source = f.read()
		try:
			extracted = uncompress(source, original)
		except Exception as e:
			frappe.clear_last_message()  # the reason goes to _errors.txt, not a popup
			errors.append(f"{base}: could not extract {original}: {e}")
			yield f"{base}/{original}", source
			continue
		for path, data in extracted:
			yield f"{base}/{path}", data


def _file_part(text: str) -> str:
	# A roll number like 2023/CS/01 must not become folders.
	return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", text).strip() or "_"


@frappe.whitelist()
def download_submissions(assignment: str, fmt: str = "zip"):
	"""Every submitted file of `assignment` the user may read, in one zip or .tar.zst.

	A file is named <roll number or username>_<assignment>; an Assignment Kit submission becomes
	a folder of that name holding its extracted files. Files that are missing or can't be
	extracted are listed in _errors.txt (a broken archive is included as uploaded)."""
	frappe.only_for(list(PRIVILEGED_ROLES))
	if fmt not in ("zip", "zst"):
		frappe.throw(_("Choose zip or zst."))
	doc = frappe.get_doc("LMS Assignment", assignment)
	doc.check_permission("read")
	if doc.type not in FORMATS:
		frappe.throw(_("Only uploaded files can be downloaded."))

	# get_list, not get_all: only the submissions this user may read.
	submissions = frappe.get_list(
		"LMS Assignment Submission",
		filters={"assignment": assignment, "assignment_attachment": ["is", "set"]},
		fields=["member", "assignment_attachment"],
	)
	users = {
		u.name: u
		for u in frappe.get_all(
			"User",
			filters={"name": ["in", [s.member for s in submissions] or [""]]},
			fields=["name", "username", "roll_number"],
		)
	}

	# shortcut: built in memory; fine for class-sized uploads, move onto ArchiveWriter if it gets large.
	errors = []
	files = [
		(path, _read(source) if isinstance(source, str) else source)
		for path, source in assignment_entries(doc, submissions, users, errors)
	]
	if errors:
		files.append(("_errors.txt", "\n".join(errors).encode() + b"\n"))

	frappe.response["filename"] = f"{doc.name}_submissions." + ("zip" if fmt == "zip" else "tar.zst")
	frappe.response["filecontent"] = compress(files, fmt)
	frappe.response["type"] = "download"


def _read(path: str) -> bytes:
	with open(path, "rb") as f:
		return f.read()
