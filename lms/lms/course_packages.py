"""Course components and their packaged material (spec-course-components.md).

A component is a part of a course (Theory, Practical). Its package is a ZIP of a main
PDF and the files that PDF links to. It is unpacked with its folders kept, under
<site>/private/course-packages/<course>/<component>/v<version>/, so the PDF's relative
links resolve, and served by CoursePackageRenderer at
/course-package/<component>/v<version>/<path>. Lessons store the unversioned URL; the
renderer redirects it to the current version, so a new upload never breaks a lesson
and no browser keeps an old copy.
"""

import json
import os
import posixpath
import re
import shutil
import stat
import time
import zipfile
from urllib.parse import quote, unquote

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, now_datetime
from frappe.utils.response import send_private_file
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.utils import redirect
from werkzeug.wrappers import Response
from werkzeug.wsgi import wrap_file

DOCTYPE = "LMS Course Component"
ROOT = "course-packages"  # under the site's private/
URL_PREFIX = "/course-package/"
UPLOADS = ".uploads"

PIECE_MAX_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_BYTES = 1024 * 1024 * 1024  # site config: course_package_max_bytes
STALE_UPLOAD_SECONDS = 24 * 60 * 60
# A job killed mid-way leaves Processing behind; a new upload may start after this.
PROCESSING_LOCK_SECONDS = 2 * 60 * 60
ACCESS_TTL_SECONDS = 10 * 60

# OS clutter in ZIPs made on macOS and Windows.
SKIPPED_NAMES = {"__MACOSX", ".DS_Store", "Thumbs.db", "desktop.ini"}
# Author-written markup: served inline only inside a sandbox, never through nginx,
# which would drop the sandbox header, nor send_private_file, which forces a download.
SANDBOXED_TYPES = {".html", ".htm", ".xhtml", ".svg", ".xml"}
# What a student may open: the types the viewer shows. Anything else (.gpkg, .tif,
# .shp …) comes only in the package download. "" is an extensionless text (ReadMe).
STUDENT_TYPES = {
	"",
	".pdf",
	".mp4",
	".webm",
	".ogv",
	".mov",
	".png",
	".jpg",
	".jpeg",
	".gif",
	".svg",
	".html",
	".htm",
	".ipynb",
	".py",
	".txt",
	".csv",
	".json",
	".xml",
	".md",
}
NO_SNIFF = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}

MAX_IMPORT_CHAPTERS = 500
MAX_IMPORT_LESSONS = 3000
MAX_TITLE = 140


# --- where things are -----------------------------------------------------------


def _package_root() -> str:
	return os.path.realpath(frappe.get_site_path("private", ROOT))


def _component_dir(row) -> str:
	"""The component's folder, contained in the package root (a course name is data)."""
	root = _package_root()
	path = os.path.realpath(os.path.join(root, row.course, row.name))
	if os.path.commonpath((root, path)) != root or path == root:
		frappe.throw(_("Invalid course or component name"))
	return path


def _version_dir(row, version: int) -> str:
	return os.path.join(_component_dir(row), f"v{cint(version)}")


def _uploads_dir() -> str:
	return os.path.join(_package_root(), UPLOADS)


def package_url(component: str, path: str = "") -> str:
	return f"{URL_PREFIX}{component}/{path}"


def _max_bytes() -> int:
	return cint(frappe.conf.get("course_package_max_bytes")) or DEFAULT_MAX_BYTES


# --- access ---------------------------------------------------------------------


def _row(component, fields=None):
	if not isinstance(component, str) or not component:
		frappe.throw(_("component must be a non-empty string"))
	row = frappe.db.get_value(
		DOCTYPE,
		component,
		fields
		or [
			"name",
			"course",
			"title",
			"description",
			"position",
			"allow_download",
			"package",
			"main_file",
			"status",
			"error",
			"version",
			"file_count",
			"expanded_bytes",
			"modified",
		],
		as_dict=True,
	)
	if not row:
		raise frappe.DoesNotExistError(_("Component {0} not found").format(component))
	return row


def _require_author(course: str):
	from lms.lms.permissions import can_author_course

	if not can_author_course(course):
		frappe.throw(_("You may not change this course's components."), frappe.PermissionError)


def is_author(course: str) -> bool:
	from lms.lms.permissions import can_author_course

	return can_author_course(course)


def lessons_using(component: str, course: str) -> list[str]:
	"""The course's lessons with a PDF block in this component's package."""
	return frappe.get_all(
		"Course Lesson",
		filters={"course": course, "content": ["like", f"%{package_url(component)}%"]},
		pluck="name",
		order_by="name asc",
	)


def _access_key(component: str, user: str) -> str:
	return f"lms:course-package-access:{component}:{user}"


def clear_access_cache(component: str):
	frappe.cache.delete_keys(f"lms:course-package-access:{component}:")


def can_read_component(row, user: str | None = None) -> bool:
	"""Who may open a component's files: its course's authors, and anyone
	can_access_lesson lets into a lesson that uses it (as serve_resource decides for a
	private lesson file). So enrolled members do; a guest does only through a published
	course's preview lesson. Locked lessons do not lock the files: they are reference
	material. A yes is cached per user, since a PDF and its links make many requests;
	a no is not, so enrolling or a new preview lesson lets the user in at once."""
	from lms.lms.permissions import can_access_lesson, can_author_course

	user = user or frappe.session.user
	key = _access_key(row.name, user)
	if frappe.cache.get_value(key):
		return True
	# Authors and members get every lesson of the course, and a preview lesson lets in
	# everyone it lets in at all, so one lesson decides: a preview one if there is one.
	lesson = frappe.db.get_value(
		"Course Lesson",
		{"course": row.course, "content": ["like", f"%{package_url(row.name)}%"]},
		"name",
		order_by="include_in_preview desc, name asc",
	)
	allowed = can_author_course(row.course, user=user) or bool(
		lesson and can_access_lesson(lesson, user=user)
	)
	if allowed:
		frappe.cache.set_value(key, 1, expires_in_sec=ACCESS_TTL_SECONDS)
	return allowed


def _require_reader(component: str):
	row = _row(component)
	if not can_read_component(row):
		raise frappe.PermissionError
	return row


def may_open(row, rel_path: str, author: bool | None = None) -> bool:
	"""Students open only the types the viewer shows; staff open everything."""
	if author is None:
		author = is_author(row.course)
	return author or os.path.splitext(rel_path)[1].lower() in STUDENT_TYPES


def validate_chapter_component(chapter):
	"""Course Chapter.validate: a chapter's component belongs to its course."""
	if chapter.component and frappe.db.get_value(DOCTYPE, chapter.component, "course") != chapter.course:
		frappe.throw(_("The component must belong to the chapter's course."))


# --- reading the course's components --------------------------------------------


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=2000, seconds=60 * 60)
def get_course_components(course: str) -> dict:
	"""The course's components in order and each chapter's component, for the outline.
	Empty for a course the user cannot read."""
	from lms.lms.permissions import can_access_course

	empty = {"components": [], "chapters": {}, "can_edit": False}
	if not isinstance(course, str) or not course or not can_access_course(course):
		return empty
	author = is_author(course)
	rows = frappe.get_all(
		DOCTYPE,
		filters={"course": course},
		fields=[
			"name",
			"course",
			"title",
			"description",
			"position",
			"allow_download",
			"status",
			"error",
			"version",
			"main_file",
		],
		order_by="position asc, creation asc",
	)
	components = []
	for row in rows:
		readable = bool(row.version) and (author or can_read_component(row))
		item = {
			"name": row.name,
			"title": row.title,
			"description": row.description,
			"position": row.position,
			"version": row.version,
			"main_file": row.main_file,
			"can_open": readable,
			"can_download": readable and (author or bool(row.allow_download)),
		}
		if author:
			item.update(allow_download=row.allow_download, status=row.status, error=row.error)
		components.append(item)
	chapters = dict(
		frappe.get_all(
			"Course Chapter",
			filters={"course": course, "component": ["is", "set"]},
			fields=["name", "component"],
			as_list=True,
		)
	)
	return {"components": components, "chapters": chapters, "can_edit": author}


# --- authoring: components ------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def save_component(
	course: str,
	title: str,
	description: str | None = None,
	allow_download: int = 1,
	component: str | None = None,
) -> str:
	if component:
		row = _row(component, ["name", "course"])
		course = row.course
	_require_author(course)
	if component:
		doc = frappe.get_doc(DOCTYPE, component)
	else:
		doc = frappe.new_doc(DOCTYPE)
		doc.course = course
		positions = frappe.get_all(DOCTYPE, {"course": course}, pluck="position")
		doc.position = max([cint(p) for p in positions] or [0]) + 1
	doc.title = title
	doc.description = description
	doc.allow_download = cint(allow_download)
	# nosemgrep: lms-unjustified-ignore-permissions - _require_author checked the course; the doctype grants System Manager only
	doc.save(ignore_permissions=True)
	return doc.name


@frappe.whitelist(methods=["POST"])
def delete_component(component: str):
	row = _row(component, ["name", "course"])
	_require_author(row.course)
	if frappe.db.exists("Course Chapter", {"component": component}):
		frappe.throw(_("Move or delete this component's chapters first."))
	if lessons_using(component, row.course):
		frappe.throw(_("Lessons show this component's files: change or delete them first."))
	# nosemgrep: lms-unjustified-ignore-permissions - _require_author checked the course; the doctype grants System Manager only
	frappe.delete_doc(DOCTYPE, component, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def reorder_components(course: str, components: list | str):
	"""Components in this order; their chapters move with them."""
	_require_author(course)
	if isinstance(components, str):
		components = json.loads(components)
	current = set(frappe.get_all(DOCTYPE, {"course": course}, pluck="name"))
	if not isinstance(components, list) or set(components) != current or len(components) != len(current):
		frappe.throw(_("List every component of the course once."))
	for position, name in enumerate(components, start=1):
		frappe.db.set_value(DOCTYPE, name, "position", position)
	regroup_chapters(course)


@frappe.whitelist(methods=["POST"])
def move_chapter(chapter: str, component: str | None = None, idx: int = 0):
	"""Puts a chapter in a component (or none) at a 0-based place in the course's
	order, then keeps each component's chapters together."""
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	if not course:
		raise frappe.DoesNotExistError
	_require_author(course)
	component = component or None
	if component and frappe.db.get_value(DOCTYPE, component, "course") != course:
		frappe.throw(_("The component must belong to the chapter's course."))
	frappe.db.set_value("Course Chapter", chapter, "component", component)
	order = _chapter_order(course)
	if chapter in order:
		order.remove(chapter)
	order.insert(max(0, min(cint(idx), len(order))), chapter)
	_write_chapter_order(course, order)
	regroup_chapters(course)


def _chapter_order(course: str) -> list[str]:
	return frappe.get_all(
		"Chapter Reference",
		{"parent": course, "parenttype": "LMS Course"},
		pluck="chapter",
		order_by="idx asc",
	)


def _write_chapter_order(course: str, order: list[str]):
	for idx, chapter in enumerate(order, start=1):
		frappe.db.set_value(
			"Chapter Reference",
			{"chapter": chapter, "parent": course, "parenttype": "LMS Course"},
			"idx",
			idx,
		)


def regroup_chapters(course: str):
	"""Each component's chapters together, components in their order and chapters
	without one last, each keeping its place among its own. A course without
	components keeps its order as it is."""
	ranks = {
		name: rank
		for rank, name in enumerate(
			frappe.get_all(DOCTYPE, {"course": course}, pluck="name", order_by="position asc, creation asc")
		)
	}
	if not ranks:
		return
	order = _chapter_order(course)
	components = dict(
		frappe.get_all(
			"Course Chapter",
			filters={"name": ["in", order or [""]]},
			fields=["name", "component"],
			as_list=True,
		)
	)
	grouped = sorted(order, key=lambda c: ranks.get(components.get(c), len(ranks)))
	if grouped != order:
		_write_chapter_order(course, grouped)


# --- authoring: uploading a package --------------------------------------------


@frappe.whitelist(methods=["POST"])
def upload_package_piece(
	component: str, upload_id: str, offset: int, total_size: int, file_name: str | None = None
) -> dict:
	"""One piece of a package upload. Pieces arrive in order; the last one files the
	ZIP and queues unpacking. Frappe's own chunked upload checks the whole file
	against the site's max_file_size and reads it into memory, so packages use this."""
	piece = frappe.request.files.get("piece") if frappe.request else None
	if not piece:
		frappe.throw(_("No piece was sent."))
	return receive_piece(component, upload_id, offset, total_size, piece.stream, file_name)


def receive_piece(component, upload_id, offset, total_size, stream, file_name=None) -> dict:
	row = _row(component)
	_require_author(row.course)
	if row.status == "Processing" and _processing_recently(row):
		frappe.throw(_("This component's last upload is still being processed."))
	if not isinstance(upload_id, str) or not re.fullmatch(r"[0-9a-f]{32}", upload_id):
		frappe.throw(_("Invalid upload id"))
	offset, total_size = cint(offset), cint(total_size)
	if total_size <= 0 or total_size > _max_bytes():
		frappe.throw(_("A package may be at most {0} MB.").format(_max_bytes() // (1024 * 1024)))

	data = stream.read(PIECE_MAX_BYTES + 1)
	if not data or len(data) > PIECE_MAX_BYTES:
		frappe.throw(_("A piece must hold 1 byte to {0} MB.").format(PIECE_MAX_BYTES // (1024 * 1024)))

	uploads = _uploads_dir()
	os.makedirs(uploads, exist_ok=True)
	if offset == 0:
		_remove_stale_uploads(uploads)
	part = os.path.join(uploads, f"{row.name}-{upload_id}.part")
	received = os.path.getsize(part) if os.path.exists(part) else 0
	if offset != received:
		frappe.throw(_("The piece at {0} was expected, not {1}.").format(received, offset))
	if offset + len(data) > total_size:
		frappe.throw(_("The pieces are larger than the package."))
	with open(part, "ab" if offset else "wb") as f:
		f.write(data)
	received = offset + len(data)
	if received < total_size:
		return {"received": received}

	if not zipfile.is_zipfile(part):
		os.remove(part)
		frappe.throw(_("The package must be a ZIP file."))
	file = _file_from_part(part, row, file_name, upload_id)
	frappe.db.set_value(DOCTYPE, row.name, {"status": "Processing", "error": None})
	frappe.enqueue(
		"lms.lms.course_packages.process_package",
		queue="long",
		timeout=3600,
		enqueue_after_commit=True,
		component=row.name,
		file=file,
		user=frappe.session.user,
	)
	return {"received": received, "status": "Processing"}


def _processing_recently(row) -> bool:
	return (now_datetime() - row.modified).total_seconds() < PROCESSING_LOCK_SECONDS


def _remove_stale_uploads(uploads: str):
	"""Pieces of uploads nobody finished go once a day old; checked when one starts."""
	cutoff = time.time() - STALE_UPLOAD_SECONDS
	for name in os.listdir(uploads):
		path = os.path.join(uploads, name)
		if name.endswith(".part") and os.path.getmtime(path) < cutoff:
			os.remove(path)


def _file_from_part(part: str, row, file_name, upload_id: str) -> str:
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


def process_package(component: str, file: str, user: str | None = None):
	"""Background job: unpack the ZIP as the next version, index it and switch to it.
	A failure leaves the current version live and drops the new upload."""
	row = _row(component)
	version = cint(row.version) + 1
	target = _version_dir(row, version)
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


def _publish(component: str, user: str | None):
	frappe.publish_realtime(
		"lms_course_component", {"component": component}, user=user or frappe.session.user, after_commit=True
	)


def _delete_file(file: str | None):
	if file and frappe.db.exists("File", file):
		# nosemgrep: lms-unjustified-ignore-permissions - the component's own package file, replaced or rejected
		frappe.delete_doc("File", file, ignore_permissions=True)


def _remove_other_versions(row, keep: int):
	folder = _component_dir(row)
	for name in os.listdir(folder) if os.path.isdir(folder) else []:
		if name != f"v{keep}":
			shutil.rmtree(os.path.join(folder, name), ignore_errors=True)


def remove_component_files(doc):
	"""LMS Course Component.on_trash: its folder. Its package File is attached to it, so
	Frappe deletes that once the component is gone: deleting it here would fail, as the
	component still links to it."""
	shutil.rmtree(_component_dir(doc), ignore_errors=True)


def delete_course_components(course: str):
	"""LMS Course.on_trash, after its chapters: the course's components and their files."""
	for component in frappe.get_all(DOCTYPE, {"course": course}, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - the course delete was authorised; its components go with it
		frappe.delete_doc(DOCTYPE, component, ignore_permissions=True)


def _skipped(name: str) -> bool:
	return any(part in SKIPPED_NAMES for part in name.split("/"))


def _single_root(names: list[str]) -> str:
	"""The prefix to strip when every entry sits under one top-level folder."""
	tops = {name.split("/", 1)[0] for name in names}
	if len(tops) == 1 and all("/" in name for name in names):
		return f"{tops.pop()}/"
	return ""


def extract_package(zip_path: str, dest: str) -> tuple[int, int]:
	"""Unpacks into dest, a new folder: develop's archive limits, then every entry
	checked before anything is written. Returns the file count and expanded bytes."""
	from lms.lms.course_import_export import validate_archive

	with zipfile.ZipFile(zip_path) as zf:
		validate_archive(zf)
		members = []
		for info in zf.infolist():
			name = info.filename.replace("\\", "/")
			if stat.S_ISLNK(info.external_attr >> 16):
				frappe.throw(_("Invalid file path in package: {0}").format(info.filename))
			if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in name.split("/"):
				frappe.throw(_("Invalid file path in package: {0}").format(info.filename))
			if info.is_dir() or _skipped(name):
				continue
			members.append((name, info))
		if not members:
			frappe.throw(_("The package is empty."))

		prefix = _single_root([name for name, _info in members])
		os.makedirs(dest)
		root = os.path.realpath(dest)
		count = expanded = 0
		for name, info in members:
			target = os.path.realpath(os.path.join(root, name[len(prefix) :]))
			if os.path.commonpath((root, target)) != root or target == root:
				frappe.throw(_("Invalid file path in package: {0}").format(info.filename))
			os.makedirs(os.path.dirname(target), exist_ok=True)
			with zf.open(info) as src, open(target, "wb") as out:
				shutil.copyfileobj(src, out)
			count += 1
			expanded += info.file_size
	return count, expanded


def list_files(root: str) -> list[str]:
	"""Every file under root, as sorted paths relative to it with "/"."""
	files = []
	for folder, _dirs, names in os.walk(root):
		for name in names:
			files.append(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/"))
	return sorted(files)


def _folders(files: list[str]) -> set[str]:
	folders = set()
	for path in files:
		parts = path.split("/")[:-1]
		for i in range(1, len(parts) + 1):
			folders.add("/".join(parts[:i]))
	return folders


def _guess_main(pdfs: list[str]) -> str | None:
	at_root = [path for path in pdfs if "/" not in path]
	return at_root[0] if len(at_root) == 1 else None


# --- reading PDFs -------------------------------------------------------------------


def _reader(path: str):
	from pypdf import PdfReader

	return PdfReader(path, strict=False)


def read_outline(path: str) -> dict | None:
	"""The PDF's bookmarks as {pages, items: [{title, page, unique, children}]}; `unique`
	is whether no other bookmark has the same path of titles."""
	try:
		reader = _reader(path)
	except Exception:
		return None

	def page_of(item):
		try:
			page = reader.get_destination_page_number(item)
		except Exception:
			return None
		return page + 1 if isinstance(page, int) and page >= 0 else None

	def walk(items):
		nodes, i = [], 0
		while i < len(items):
			item = items[i]
			if isinstance(item, list):  # children without a parent entry
				nodes.extend(walk(item))
				i += 1
				continue
			node = {"title": str(item.title or "").strip(), "page": page_of(item), "children": []}
			if i + 1 < len(items) and isinstance(items[i + 1], list):
				node["children"] = walk(items[i + 1])
				i += 2
			else:
				i += 1
			nodes.append(node)
		return nodes

	try:
		items = walk(reader.outline)
	except Exception:
		items = []
	counts = {}

	def count(nodes, path):
		for node in nodes:
			key = (*path, node["title"])
			counts[key] = counts.get(key, 0) + 1
			count(node["children"], key)

	def mark(nodes, path):
		for node in nodes:
			key = (*path, node["title"])
			node["unique"] = counts[key] == 1
			mark(node["children"], key)

	count(items, ())
	mark(items, ())
	return {"pages": len(reader.pages), "items": items}


def resolve_link(from_pdf: str, target: str, files: list[str], folders: set[str] | None = None):
	"""A link's target as a package path: relative to the folder of the PDF holding it,
	never outside the package. Exact match first, then a unique match ignoring case.
	Returns (path, kind) with kind "file" or "folder", or (None, None).
	Mirrors frontend/src/utils/packageLinks.ts."""
	folders = folders if folders is not None else _folders(files)
	raw = re.sub(r"^(file:)?(\./)+", "", target.replace("\\", "/")).rstrip("/")
	if raw.startswith("file:"):
		raw = raw[5:]
	raw = unquote(raw)  # a URI link escapes its spaces
	if not raw or raw.startswith("/") or re.match(r"^[a-z][a-z0-9+.-]*:", raw, re.I):
		return None, None
	joined = posixpath.normpath(posixpath.join(posixpath.dirname(from_pdf), raw))
	if joined == ".." or joined.startswith("../"):
		return None, None
	for kind, pool in (("file", files), ("folder", folders)):
		if joined in pool:
			return joined, kind
	for kind, pool in (("file", files), ("folder", folders)):
		matches = [path for path in pool if path.lower() == joined.lower()]
		if len(matches) == 1:
			return matches[0], kind
	return None, None


def _filespec(spec) -> str | None:
	if spec is None:
		return None
	spec = spec.get_object() if hasattr(spec, "get_object") else spec
	if hasattr(spec, "get"):
		spec = spec.get("/UF") or spec.get("/F")
	return str(spec) if spec is not None else None


def _split_fragment(target: str) -> tuple[str, str | None]:
	path, _sep, fragment = target.partition("#")
	return path, fragment or None


def index_links(root: str, pdfs: list[str], files: list[str]) -> dict:
	"""Each PDF's links to package files, and its Movie annotations (pdf.js shows
	neither a Movie nor its file): {pdf: [{page, rect, kind, target, raw, dest, exists}]}.
	`rect` is in PDF user space, as the annotation stores it."""
	folders = _folders(files)
	index = {}
	for pdf in pdfs:
		try:
			reader = _reader(os.path.join(root, pdf))
			pages = list(reader.pages)
		except Exception:
			continue
		found = []
		for number, page in enumerate(pages, start=1):
			try:
				annotations = page.get("/Annots") or []
				annotations = annotations.get_object() if hasattr(annotations, "get_object") else annotations
			except Exception:
				continue
			for ref in annotations:
				try:
					entry = _link_entry(ref.get_object())
				except Exception:
					entry = None
				if not entry:
					continue
				kind, target, dest = entry
				path, fragment = _split_fragment(target)
				dest = dest or fragment
				resolved, _target_kind = resolve_link(pdf, path, files, folders)
				found.append(
					{
						"page": number,
						"rect": entry_rect(ref.get_object()),
						"kind": kind,
						"target": resolved or path,
						"raw": target,
						"dest": dest,
						"exists": bool(resolved),
					}
				)
		if found:
			index[pdf] = found
	return index


def entry_rect(annotation) -> list[float]:
	return [round(float(value), 2) for value in annotation.get("/Rect", [])][:4]


def _link_entry(annotation):
	"""(kind, target, dest) of a link to a file or a Movie annotation, else None."""
	subtype = annotation.get("/Subtype")
	if subtype == "/Movie":
		movie = annotation.get("/Movie")
		target = _filespec(movie.get_object().get("/F")) if movie is not None else None
		return ("movie", target, None) if target else None
	if subtype != "/Link" or "/A" not in annotation:
		return None
	action = annotation["/A"].get_object()
	kind = action.get("/S")
	if kind in ("/Launch", "/GoToR"):
		target = _filespec(action.get("/F"))
		dest = action.get("/D") if kind == "/GoToR" else None
		if isinstance(dest, str):
			dest = str(dest)  # a named destination
		elif dest is not None:
			# An explicit one: [page index, view …] in another file.
			try:
				first = dest[0]
				dest = f"page={int(first) + 1}" if isinstance(first, int) else None
			except Exception:
				dest = None
		return ("link", target, dest) if target else None
	if kind == "/URI":
		uri = str(action.get("/URI") or "")
		if not uri or uri.startswith("#") or re.match(r"^[a-z][a-z0-9+.-]*:", uri, re.I):
			return None
		return ("link", uri, None)
	return None


def refresh_lesson_pages(row, outline: dict | None) -> list[dict]:
	"""After a new version: each lesson opening the main PDF at a bookmark gets that
	bookmark's page again. Lessons whose bookmark is gone keep their page and are
	returned for the author to check."""
	if not row.main_file:
		return []
	url = package_url(row.name, row.main_file)
	pages = {}

	def collect(nodes, path):
		for node in nodes:
			key = (*path, node["title"])
			if node.get("unique") and node.get("page"):
				pages[key] = node["page"]
			collect(node["children"], key)

	collect((outline or {}).get("items") or [], ())
	lost = []
	for lesson in lessons_using(row.name, row.course):
		content = frappe.db.get_value("Course Lesson", lesson, "content")
		try:
			parsed = json.loads(content)
		except Exception:
			continue
		changed = False
		for block in parsed.get("blocks") or []:
			data = block.get("data") or {}
			bookmark = data.get("start_bookmark")
			if block.get("type") != "upload" or data.get("file_url") != url or not bookmark:
				continue
			page = pages.get(tuple(bookmark))
			if not page:
				lost.append({"lesson": lesson, "bookmark": bookmark})
				continue
			if cint(data.get("start_page")) != (page if page > 1 else 0):
				if page > 1:
					data["start_page"] = page
				else:
					data.pop("start_page", None)
				changed = True
		if changed:
			frappe.db.set_value("Course Lesson", lesson, "content", json.dumps(parsed))
	return lost


# --- reading a package --------------------------------------------------------------


@frappe.whitelist()
def get_component(component: str) -> dict:
	"""A component's state; its authors also get the package's PDFs, the links that
	do not resolve, and lessons whose bookmark a new version dropped."""
	row = _require_reader(component)
	result = {
		key: row[key] for key in ("name", "course", "title", "description", "status", "version", "main_file")
	}
	if not is_author(row.course):
		return result
	extra = frappe.db.get_value(DOCTYPE, component, ["link_index", "lost_bookmarks"], as_dict=True)
	link_index = _json(extra.link_index) or {}
	package = (
		frappe.db.get_value("File", row.package, ["file_name", "file_size"], as_dict=True)
		if row.package
		else None
	)
	files = list_files(_version_dir(row, row.version)) if row.version else []
	result.update(
		allow_download=row.allow_download,
		error=row.error,
		file_count=row.file_count,
		expanded_bytes=row.expanded_bytes,
		package=package,
		pdfs=[path for path in files if path.lower().endswith(".pdf")],
		links=sum(len(links) for links in link_index.values()),
		missing_links=[
			{"pdf": pdf, "page": link["page"], "target": link["target"], "kind": link["kind"]}
			for pdf, links in link_index.items()
			for link in links
			if not link["exists"]
		],
		lost_bookmarks=_json(extra.lost_bookmarks) or [],
	)
	return result


def _json(value):
	if not value:
		return None
	return value if isinstance(value, dict | list) else json.loads(value)


@frappe.whitelist(methods=["POST"])
def set_main_file(component: str, path: str):
	row = _row(component)
	_require_author(row.course)
	folder = _version_dir(row, row.version)
	if not row.version or path not in list_files(folder) or not path.lower().endswith(".pdf"):
		frappe.throw(_("Pick a PDF of the package."))
	outline = read_outline(os.path.join(folder, path))
	frappe.db.set_value(
		DOCTYPE, component, {"main_file": path, "outline": json.dumps(outline) if outline else None}
	)


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=2000, seconds=60 * 60)
def get_package_tree(component: str) -> dict:
	"""The package's files with their sizes. `openable` says whether this user may
	open the file (students: the types the viewer shows)."""
	row = _require_reader(component)
	if not row.version:
		return {"version": 0, "files": []}
	root = _version_dir(row, row.version)
	author = is_author(row.course)
	files = [
		{
			"path": path,
			"size": os.path.getsize(os.path.join(root, path)),
			"openable": may_open(row, path, author),
		}
		for path in list_files(root)
	]
	return {"version": row.version, "files": files, "can_download": bool(author or row.allow_download)}


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=2000, seconds=60 * 60)
def get_link_index(component: str, path: str) -> list:
	"""One PDF's links to package files and Movie annotations, for the viewer, which
	draws them itself: pdf.js shows no Movie, and this is the one place links resolve."""
	row = _require_reader(component)
	links = (_json(frappe.db.get_value(DOCTYPE, component, "link_index")) or {}).get(path) or []
	root = _version_dir(row, row.version)
	for link in links:
		link["folder"] = link["exists"] and os.path.isdir(os.path.join(root, link["target"]))
	return links


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=1000, seconds=60 * 60)
def download_package(component: str):
	"""The package ZIP. Frappe checks access; behind bench's nginx, nginx sends the
	bytes (send_private_file's X-Accel-Redirect), so no web worker is held."""
	row = _require_reader(component)
	if not row.package or not row.version:
		raise frappe.DoesNotExistError
	if not row.allow_download and not is_author(row.course):
		raise frappe.PermissionError
	file_url = frappe.db.get_value("File", row.package, "file_url")
	if not file_url or not file_url.startswith("/private/"):
		raise frappe.DoesNotExistError
	name = re.sub(r"[^\w .()-]+", "_", row.title).strip() or "package"
	return send_private_file(file_url.removeprefix("/private/"), filename=f"{name}.zip")


# --- chapters and lessons from bookmarks ------------------------------------------


def default_levels(items: list[dict]) -> tuple[int, int]:
	"""Chapters at the shallowest level with at least three entries that have children
	(the slides' modules; the lab manual's labs, under its two parts), lessons one
	below. Failing that, the shallowest level with any; a flat outline gives chapters
	at level 1."""
	with_children = {}

	def walk(nodes, depth):
		for node in nodes:
			if node["children"]:
				with_children[depth] = with_children.get(depth, 0) + 1
				walk(node["children"], depth + 1)

	walk(items, 1)
	levels = sorted(with_children)
	chosen = next((level for level in levels if with_children[level] >= 3), levels[0] if levels else 1)
	return chosen, chosen + 1


def _existing_keys(row) -> set[str]:
	"""What lessons of this component already open: a bookmark path, or a page."""
	keys = set()
	prefix = package_url(row.name)
	for content in frappe.get_all(
		"Course Lesson",
		filters={"course": row.course, "content": ["like", f"%{prefix}%"]},
		pluck="content",
	):
		try:
			blocks = json.loads(content).get("blocks") or []
		except Exception:
			continue
		for block in blocks:
			data = block.get("data") or {}
			if block.get("type") == "upload" and str(data.get("file_url") or "").startswith(prefix):
				keys.add(_bookmark_key(data.get("start_bookmark"), data.get("start_page")))
	return keys


def _bookmark_key(path, page) -> str:
	if path:
		return json.dumps(list(path))
	return f"page:{max(cint(page), 1)}"


@frappe.whitelist()
def preview_bookmark_import(component: str) -> dict:
	row = _row(component)
	_require_author(row.course)
	outline = _json(frappe.db.get_value(DOCTYPE, component, "outline"))
	if row.status == "Processing" or not row.main_file or not outline:
		frappe.throw(_("Upload a package with a main PDF that has bookmarks first."))
	chapter_level, lesson_level = default_levels(outline["items"])
	return {
		"main_file": row.main_file,
		"pages": outline["pages"],
		"items": outline["items"],
		"chapter_level": chapter_level,
		"lesson_level": lesson_level,
		"existing": sorted(_existing_keys(row)),
	}


def _clean_entry(entry: dict, pages: int) -> dict:
	title = str(entry.get("title") or "").strip()[:MAX_TITLE]
	if not title:
		frappe.throw(_("Every chapter and lesson needs a title."))
	page = cint(entry.get("page")) or 1
	if not 1 <= page <= pages:
		frappe.throw(_("Page {0} is not in the PDF.").format(page))
	path = entry.get("path") or []
	if not isinstance(path, list) or len(path) > 20 or not all(isinstance(t, str) for t in path):
		frappe.throw(_("Invalid bookmark"))
	return {"title": title, "page": page, "path": path if entry.get("unique") else []}


@frappe.whitelist(methods=["POST"])
def import_bookmarks(component: str, chapters: list | str) -> dict:
	"""Creates the chapters and lessons the author confirmed. Never deletes or changes
	one: a bookmark a lesson of this component already opens is skipped."""
	row = _row(component)
	_require_author(row.course)
	outline = _json(frappe.db.get_value(DOCTYPE, component, "outline"))
	if not row.main_file or not outline:
		frappe.throw(_("Upload a package with a main PDF that has bookmarks first."))
	if isinstance(chapters, str):
		chapters = json.loads(chapters)
	if not isinstance(chapters, list) or len(chapters) > MAX_IMPORT_CHAPTERS:
		frappe.throw(_("Invalid chapters"))
	if sum(len(c.get("lessons") or []) for c in chapters if isinstance(c, dict)) > MAX_IMPORT_LESSONS:
		frappe.throw(_("Too many lessons"))

	url = package_url(row.name, row.main_file)
	existing = _existing_keys(row)
	created_chapters, created_lessons, skipped = [], 0, 0
	for chapter in chapters:
		if not isinstance(chapter, dict):
			frappe.throw(_("Invalid chapters"))
		title = str(chapter.get("title") or "").strip()[:MAX_TITLE]
		if not title:
			frappe.throw(_("Every chapter and lesson needs a title."))
		lessons = []
		for lesson in chapter.get("lessons") or []:
			clean = _clean_entry(lesson, outline["pages"])
			key = _bookmark_key(clean["path"], clean["page"])
			if key in existing:
				skipped += 1
				continue
			existing.add(key)
			lessons.append(clean)
		if not lessons:
			continue
		doc = frappe.new_doc("Course Chapter")
		doc.update({"course": row.course, "title": title, "component": row.name})
		doc.insert()
		for idx, lesson in enumerate(lessons, start=1):
			_add_lesson(doc.name, row.course, lesson, url, idx)
		created_chapters.append(doc.name)
		created_lessons += len(lessons)

	if created_chapters:
		_place_chapters(row, created_chapters)
		from lms.lms.utils import get_lesson_count

		frappe.db.set_value("LMS Course", row.course, "lessons", get_lesson_count(row.course))
		clear_access_cache(row.name)
	return {"chapters": len(created_chapters), "lessons": created_lessons, "skipped": skipped}


def _add_lesson(chapter: str, course: str, lesson: dict, url: str, idx: int):
	data = {"file_url": url, "file_type": "PDF"}
	if lesson["page"] > 1:
		data["start_page"] = lesson["page"]
	if lesson["path"]:
		data["start_bookmark"] = lesson["path"]
	content = {
		"time": int(time.time() * 1000),
		"blocks": [{"id": frappe.generate_hash(length=10), "type": "upload", "data": data}],
		"version": "2.29.0",
	}
	doc = frappe.new_doc("Course Lesson")
	doc.update(
		{"title": lesson["title"], "chapter": chapter, "course": course, "content": json.dumps(content)}
	)
	doc.insert()
	frappe.get_doc(
		{
			"doctype": "Lesson Reference",
			"lesson": doc.name,
			"idx": idx,
			"parent": chapter,
			"parenttype": "Course Chapter",
			"parentfield": "lessons",
		}
	).insert()


def _place_chapters(row, created: list[str]):
	"""New chapters after the component's last one, else at the end."""
	order = _chapter_order(row.course)
	own = set(frappe.get_all("Course Chapter", {"course": row.course, "component": row.name}, pluck="name"))
	at = max((i for i, chapter in enumerate(order) if chapter in own), default=len(order) - 1) + 1
	order[at:at] = created
	for chapter in created:
		frappe.get_doc(
			{
				"doctype": "Chapter Reference",
				"chapter": chapter,
				"parent": row.course,
				"parenttype": "LMS Course",
				"parentfield": "chapters",
				"idx": len(order),
			}
		).insert()
	_write_chapter_order(row.course, order)
	regroup_chapters(row.course)


# --- serving files ------------------------------------------------------------------


class CoursePackageRenderer(BaseRenderer):
	"""/course-package/<component>/[v<n>/]<path>: a package's files, to those who may
	read the component. The unversioned URL lessons store redirects to the current
	version; an old version's URL is gone."""

	def can_render(self):
		return self.path.startswith("course-package/")

	def render(self):
		component, _sep, rest = self.path.removeprefix("course-package/").partition("/")
		try:
			row = _row(component, ["name", "course", "version"])
		except frappe.DoesNotExistError:
			raise frappe.PageDoesNotExistError from None
		if not row.version or not rest:
			raise frappe.PageDoesNotExistError
		if not can_read_component(row):
			raise frappe.PermissionError

		match = re.fullmatch(r"v(\d+)/(.+)", rest)
		if not match:
			query = frappe.local.request.query_string.decode()
			location = package_url(component, f"v{row.version}/{quote(rest)}")
			response = redirect(f"{location}?{query}" if query else location)
			response.headers["Cache-Control"] = "no-store"
			return response
		if cint(match.group(1)) != cint(row.version):
			raise frappe.PageDoesNotExistError

		root = os.path.realpath(_version_dir(row, row.version))
		path = self._find(root, match.group(2))
		rel = os.path.relpath(path, root).replace(os.sep, "/")
		if not may_open(row, rel):
			raise frappe.PermissionError
		return self._serve(path, rel)

	def _find(self, root: str, rel: str) -> str:
		requested = os.path.realpath(os.path.join(root, rel))
		if os.path.commonpath((root, requested)) != root:
			raise frappe.PermissionError
		# bench's nginx strips ".html" from URLs (a permanent redirect), so the page
		# arrives without it.
		for candidate in (requested, f"{requested}.html", f"{requested}.htm"):
			if os.path.isfile(candidate):
				resolved = os.path.realpath(candidate)
				if os.path.commonpath((root, resolved)) != root:
					raise frappe.PermissionError
				return resolved
		frappe.local.no_cache = 1
		raise frappe.PageDoesNotExistError

	def _serve(self, path: str, rel: str):
		import mimetypes

		from lms.lms.scorm_player import SANDBOX_HEADERS

		extension = os.path.splitext(path)[1].lower()
		if extension in SANDBOXED_TYPES:
			# Inline, in an opaque origin: scripts run, the site's session is out of reach.
			f = open(path, "rb")
			response = Response(wrap_file(frappe.local.request.environ, f), direct_passthrough=True)
			response.mimetype = mimetypes.guess_type(path)[0] or "text/plain"
			response.headers.update(SANDBOX_HEADERS)
			response.headers.update(NO_SNIFF)
			response.headers["Cache-Control"] = "private, max-age=3600"
			return response
		private = os.path.realpath(frappe.get_site_path("private"))
		response = send_private_file(os.path.relpath(path, private), filename=os.path.basename(rel))
		response.headers.update(NO_SNIFF)
		return response
