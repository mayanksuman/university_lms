"""Fork: every submitted file of an assignment, in one archive."""

import io
import re
import tarfile
import zipfile
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import Literal

import frappe
from frappe import _

from lms.lms.files import get_upload, read_file_bytes

ArchiveFormat = Literal["zip", "zst"]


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


def file_part(text: str) -> str:
	"""`text` as one file name: a roll number like 2023/CS/01 makes no folders."""
	return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", text).strip() or "_"


def submitted_files(
	assignment: str, submissions: list[frappe._dict], errors: list[str]
) -> Iterator[tuple[str, bytes]]:
	"""Each of `submissions`' file, named <roll number or username>_<assignment>. One that is
	gone is named in `errors`."""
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
		yield name + PurePosixPath(url).suffix, read_file_bytes(file)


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
