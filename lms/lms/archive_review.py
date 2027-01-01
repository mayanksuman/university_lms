"""An Assignment Kit submission's files, unpacked for review.

A grader reads an archive's files in the browser, and a learner sees the same view
of their graded work. The archive is unpacked into
private/assignment-archives/<submission>/, next to a <submission>.json stamp naming
the attachment it came from, so a replaced file is unpacked again.

Unpacking runs nightly, off-peak (`unpack_pending`, which also drops the folders of
deleted submissions). A submission opened before that is unpacked on the spot.
Files are served at /assignment-archive/<submission>/<path> to whoever may read the
submission, under the same rules as a course package's files.

A learner only views their files: nothing the review cannot show is served to
them, and none at all once the batch they made it in has ended (lms/lms/submission_access.py).
Their one download is the archive they submitted, from the submission itself.
"""

import json
import os
import shutil

import frappe
from frappe import _
from frappe.model.document import Document
from werkzeug.wrappers import Response

from lms.lms.assignment_attachment import stored_content
from lms.lms.assignment_kit.kit import SYSTEM_FILES
from lms.lms.assignment_kit.review import check_submission
from lms.lms.course_packages import CoursePackageRenderer
from lms.lms.group_work import work_of
from lms.lms.learner_access import can_read
from lms.lms.learner_methods import allow_learners
from lms.lms.submission_access import files_closed_to, is_learner_view
from lms.lms.submission_archive import uncompress

URL_PREFIX = "assignment-archive"
# What the review shows a learner, by extension ("" is an extensionless text such
# as a ReadMe); frontend/src/utils/packageLinks.ts fileView and utils/audio.ts.
PREVIEW_TYPES = {
	"",
	".pdf",
	".png",
	".jpg",
	".jpeg",
	".gif",
	".svg",
	".mp4",
	".webm",
	".ogv",
	".mov",
	".mp3",
	".wav",
	".ogg",
	".oga",
	".opus",
	".weba",
	".m4a",
	".aac",
	".ipynb",
	".py",
	".txt",
	".csv",
	".json",
	".xml",
	".md",
}


def _root() -> str:
	return frappe.get_site_path("private", "assignment-archives")


def _folder(submission: str) -> str:
	# Submission names are autonamed (ASG-SUB-00001); refuse anything that could leave the root.
	if not submission or submission != os.path.basename(submission) or submission.startswith("."):
		raise frappe.PermissionError
	return os.path.join(_root(), submission)


def _stamp(submission: str) -> dict:
	try:
		with open(f"{_folder(submission)}.json") as f:
			return json.load(f)
	except (OSError, ValueError):
		return {}


def is_current(doc: Document | dict) -> bool:
	"""Whether the folder holds this submission's present attachment."""
	return bool(doc.assignment_attachment) and _stamp(doc.name).get("source") == doc.assignment_attachment


def unpack(doc: Document | dict) -> None:
	"""Unpack the submission's archive, replacing an older unpacking. An archive that
	can't be read leaves an empty folder and its reason, shown to the reviewer."""
	folder = _folder(doc.name)
	files, error = _read(doc.assignment_attachment.split("?", 1)[0])
	tmp = f"{folder}.tmp-{frappe.generate_hash(length=8)}"
	try:
		os.makedirs(tmp)
		_write(files, tmp)
		shutil.rmtree(folder, ignore_errors=True)
		try:
			os.rename(tmp, folder)
		except OSError:
			# Another request unpacked the same archive at the same moment.
			if not os.path.isdir(folder):
				raise
	finally:
		shutil.rmtree(tmp, ignore_errors=True)
	with open(f"{folder}.json", "w") as f:
		json.dump({"source": doc.assignment_attachment, "error": error}, f)
	check_submission(doc, folder)


def _read(url: str) -> tuple[list[tuple[str, bytes]], str]:
	"""The archive's files, or none and the reason."""
	content = stored_content(url)
	if content is None:
		return [], _("The submitted file is missing.")
	try:
		return uncompress(content, os.path.basename(url)), ""
	except frappe.ValidationError as e:
		return [], str(e)
	except Exception:
		# A corrupt archive fails inside zipfile, tarfile or zstd.
		return [], _("The archive could not be read.")


def _write(files: list[tuple[str, bytes]], folder: str) -> None:
	for path, data in files:
		if SYSTEM_FILES & set(path.split("/")):
			continue
		target = os.path.join(folder, *path.split("/"))
		try:
			os.makedirs(os.path.dirname(target), exist_ok=True)
			with open(target, "wb") as f:
				f.write(data)
		except OSError:
			# A name used as both a file and a folder: the first one wins.
			continue


def _archive_submissions() -> list:
	archives = frappe.get_all("LMS Assignment", filters={"type": "Assignment Kit"}, pluck="name")
	if not archives:
		return []
	return frappe.get_all(
		"LMS Assignment Submission",
		filters={"assignment": ["in", archives], "assignment_attachment": ["is", "set"]},
		fields=["name", "assignment", "assignment_attachment"],
	)


def unpack_pending() -> None:
	"""Nightly: unpack new or replaced archives, and remove the folders of
	submissions that are gone or no longer hold an archive."""
	rows = _archive_submissions()
	for row in rows:
		if is_current(row):
			continue
		try:
			unpack(row)
		except Exception:
			frappe.log_error(title=f"Could not unpack {row.name}")

	keep = {row.name for row in rows}
	if not os.path.isdir(_root()):
		return
	for entry in os.listdir(_root()):
		name = entry.removesuffix(".json")
		if name not in keep and ".tmp-" not in entry:
			path = os.path.join(_root(), entry)
			shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)


def _previewable(path: str) -> bool:
	return os.path.splitext(path)[1].lower() in PREVIEW_TYPES


def _readable_archive(submission: str) -> Document:
	if not frappe.db.exists("LMS Assignment Submission", submission) or not can_read(
		"LMS Assignment Submission", submission
	):
		frappe.throw(_("You cannot read this submission."), frappe.PermissionError)
	doc = work_of(frappe.get_doc("LMS Assignment Submission", submission))
	if (
		frappe.db.get_value("LMS Assignment", doc.assignment, "type") != "Assignment Kit"
		or not doc.assignment_attachment
	):
		frappe.throw(_("This submission has no archive to review."))
	return doc


@allow_learners
@frappe.whitelist(methods=["POST"])  # it may unpack the archive, and records what it finds
def get_archive_files(submission: str) -> dict:
	"""The archive's files ({path, size, openable}) for whoever may read the
	submission, unpacking it now if the nightly run hasn't yet. Staff may download
	each file; a learner views them, and nothing once their batch has ended."""
	doc = _readable_archive(submission)
	if files_closed_to(doc):
		return {"files": [], "error": "", "can_download": False, "closed": True}
	learner = is_learner_view(doc)
	if not is_current(doc):
		unpack(doc)
	folder = _folder(doc.name)
	files = []
	for base, dirs, names in os.walk(folder):
		dirs.sort()
		for name in sorted(names):
			path = os.path.join(base, name)
			rel = os.path.relpath(path, folder).replace(os.sep, "/")
			files.append(
				{
					"path": rel,
					"size": os.path.getsize(path),
					"openable": not learner or _previewable(rel),
				}
			)
	return {
		"files": files,
		"error": _stamp(doc.name).get("error", ""),
		"can_download": not learner,
		"closed": False,
	}


class SubmissionArchiveRenderer(CoursePackageRenderer):
	"""/assignment-archive/<submission>/<path>, served like a course package's files."""

	def can_render(self) -> bool:
		return self.path.startswith(f"{URL_PREFIX}/")

	def render(self) -> Response:
		submission, _sep, rel = self.path.removeprefix(f"{URL_PREFIX}/").partition("/")
		doc = _readable_archive(submission)
		if not rel or not is_current(doc):
			raise frappe.PageDoesNotExistError
		if files_closed_to(doc):
			raise frappe.PermissionError
		root = os.path.realpath(_folder(doc.name))
		path = self._find(root, rel)
		rel = os.path.relpath(path, root).replace(os.sep, "/")
		if is_learner_view(doc) and not _previewable(rel):
			raise frappe.PermissionError
		return self._serve(path, rel)
