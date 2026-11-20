"""Safe archive reading and writing, and the download of every submission of an assignment.

Frappe's own `File.unzip` reads only zip, drops folders and makes File records, so
only its extraction limits (max_zip_extract_size / max_zip_extract_members) are reused.
"""

import io
import re
import tarfile
import zipfile
from compression import zstd
from pathlib import PurePosixPath

import frappe
from frappe import _
from frappe.core.api.file import get_max_extract_members, get_max_extract_size

from lms.lms.assignment_attachment import FORMATS, _stored_content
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
			frappe.throw(
				_("{0} extracts to more than {1} MB.").format(file_name, max_size // 1048576)
			)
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


def _file_part(text: str) -> str:
	# A roll number like 2023/CS/01 must not become folders.
	return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", text).strip() or "_"


@frappe.whitelist()
def download_submissions(assignment: str, fmt: str = "zip"):
	"""Every submitted file of `assignment` the user may read, in one zip or .tar.zst.

	A file is named <roll number or username>_<assignment>; an Archive submission becomes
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

	# shortcut: built in memory; fine for class-sized uploads, stream to a temp file if it gets large.
	files, errors = [], []
	for sub in submissions:
		user = users.get(sub.member)
		base = _file_part(f"{(user and (user.roll_number or user.username)) or sub.member}_{doc.name}")
		url = sub.assignment_attachment.split("?", 1)[0]
		content = _stored_content(url)
		if content is None:
			errors.append(f"{base}: file not found ({url})")
			continue
		original = url.rsplit("/", 1)[-1]
		if doc.type != "Archive":
			files.append((base + PurePosixPath(original).suffix, content))
			continue
		try:
			files += [(f"{base}/{path}", data) for path, data in uncompress(content, original)]
		except Exception as e:
			frappe.clear_last_message()  # the reason goes to _errors.txt, not a popup
			errors.append(f"{base}: could not extract {original}: {e}")
			files.append((f"{base}/{original}", content))
	if errors:
		files.append(("_errors.txt", "\n".join(errors).encode() + b"\n"))

	frappe.response["filename"] = f"{doc.name}_submissions." + ("zip" if fmt == "zip" else "tar.zst")
	frappe.response["filecontent"] = compress(files, fmt)
	frappe.response["type"] = "download"
