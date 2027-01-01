"""Course components and their packaged material.

A component is a part of a course (Theory, Practical). Its package is a ZIP of a main
PDF and the files that PDF links to. It is unpacked with its folders kept, under
<site>/private/course-packages/<course>/<component>/v<version>/, so the PDF's relative
links resolve, and served by CoursePackageRenderer at
/course-package/<component>/v<version>/<path>. Lessons store the unversioned URL; the
renderer redirects it to the current version, so a new upload never breaks a lesson
and no browser keeps an old copy.
"""

import json
import mimetypes
import os
import re
import shutil
from typing import Any
from urllib.parse import quote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import cint
from frappe.utils.response import send_private_file
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.utils import redirect
from werkzeug.wrappers import Response
from werkzeug.wsgi import wrap_file

from lms.lms.access.course import can_access_course, can_edit_course
from lms.lms.access.lesson import can_access_lesson
from lms.lms.course_package_pdf import read_outline
from lms.lms.enrollments.memberships import get_membership
from lms.lms.scorm.serve import SANDBOX_HEADERS

DOCTYPE = "LMS Course Component"
ROOT = "course-packages"  # under the site's private/
URL_PREFIX = "/course-package/"

ACCESS_TTL_SECONDS = 10 * 60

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
SAFE_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


# --- where things are -----------------------------------------------------------


def package_root() -> str:
	return os.path.realpath(frappe.get_site_path("private", ROOT))


def component_dir(row: frappe._dict) -> str:
	"""The component's folder, contained in the package root (a course name is data)."""
	root = package_root()
	path = os.path.realpath(os.path.join(root, row.course, row.name))
	if os.path.commonpath((root, path)) != root or path == root:
		frappe.throw(_("Invalid course or component name"))
	return path


def version_dir(row: frappe._dict, version: int) -> str:
	return os.path.join(component_dir(row), f"v{cint(version)}")


def package_url(component: str, path: str = "") -> str:
	return f"{URL_PREFIX}{component}/{path}"


# --- access ---------------------------------------------------------------------


def get_row(component: str, fields: list[str] | None = None) -> frappe._dict:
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


def require_author(course: str) -> None:
	if not can_edit_course(course):
		frappe.throw(_("You may not change this course's components."), frappe.PermissionError)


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


def clear_access_cache(component: str) -> None:
	frappe.cache.delete_keys(f"lms:course-package-access:{component}:")


def can_read_component(row: frappe._dict, user: str | None = None) -> bool:
	"""Who may open a component's files: its course's authors and, once a lesson uses it, the
	course's members and whoever can_access_lesson lets into a preview lesson using it. Locked
	lessons do not lock the files: they are reference material. A yes is cached per user, since
	a PDF and its links make many requests; a no is not, so enrolling lets the user in at once."""
	user = user or frappe.session.user
	key = _access_key(row.name, user)
	if frappe.cache.get_value(key):
		return True
	# A preview lesson lets in everyone it lets in at all, so one decides.
	lesson = frappe.db.get_value(
		"Course Lesson",
		{"course": row.course, "content": ["like", f"%{package_url(row.name)}%"]},
		"name",
		order_by="include_in_preview desc, name asc",
	)
	allowed = can_edit_course(row.course, user=user) or bool(
		lesson and (get_membership(row.course, user) or can_access_lesson(lesson, user=user))
	)
	if allowed:
		frappe.cache.set_value(key, 1, expires_in_sec=ACCESS_TTL_SECONDS)
	return allowed


def require_reader(component: str) -> frappe._dict:
	row = get_row(component)
	if not can_read_component(row):
		raise frappe.PermissionError
	return row


def may_open(row: frappe._dict, rel_path: str, author: bool | None = None) -> bool:
	"""Students open only the types the viewer shows; staff open everything."""
	if author is None:
		author = can_edit_course(row.course)
	return author or os.path.splitext(rel_path)[1].lower() in STUDENT_TYPES


def validate_chapter_component(chapter: Document, method: str | None = None) -> None:
	"""Course Chapter validate: a chapter's component belongs to its course."""
	if chapter.component and frappe.db.get_value(DOCTYPE, chapter.component, "course") != chapter.course:
		frappe.throw(_("The component must belong to the chapter's course."))


# --- reading the course's components --------------------------------------------


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - a guest reads only what a published course's preview lesson shows
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60)
def get_course_components(course: str) -> list[dict]:
	"""The course's components in order; the outline says which chapter is in which. None for
	a course the user cannot read."""
	if not isinstance(course, str) or not course or not can_access_course(course):
		return []
	author = can_edit_course(course)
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
	return components


# --- authoring: components ------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def save_component(
	course: str,
	title: str,
	description: str | None = None,
	allow_download: int = 1,
	component: str | None = None,
) -> str:
	"""Creates a component of the course, or changes `component`. Returns its name."""
	if component:
		row = get_row(component, ["name", "course"])
		course = row.course
	require_author(course)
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
def delete_component(component: str) -> None:
	"""Deletes a component that no chapter or lesson uses, with its package."""
	row = get_row(component, ["name", "course"])
	require_author(row.course)
	if frappe.db.exists("Course Chapter", {"component": component}):
		frappe.throw(_("Move or delete this component's chapters first."))
	if lessons_using(component, row.course):
		frappe.throw(_("Lessons show this component's files: change or delete them first."))
	# nosemgrep: lms-unjustified-ignore-permissions - _require_author checked the course; the doctype grants System Manager only
	frappe.delete_doc(DOCTYPE, component, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def reorder_components(course: str, components: list | str) -> None:
	"""Components in this order; their chapters move with them."""
	require_author(course)
	if isinstance(components, str):
		components = json.loads(components)
	current = set(frappe.get_all(DOCTYPE, {"course": course}, pluck="name"))
	if not isinstance(components, list) or set(components) != current or len(components) != len(current):
		frappe.throw(_("List every component of the course once."))
	for position, name in enumerate(components, start=1):
		frappe.db.set_value(DOCTYPE, name, "position", position)
	regroup_chapters(course)


@frappe.whitelist(methods=["POST"])
def move_chapter(chapter: str, component: str | None = None, idx: int = 0) -> None:
	"""Puts a chapter in a component (or none) at a 0-based place in the course's
	order, then keeps each component's chapters together."""
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	if not course:
		raise frappe.DoesNotExistError
	require_author(course)
	component = component or None
	if component and frappe.db.get_value(DOCTYPE, component, "course") != course:
		frappe.throw(_("The component must belong to the chapter's course."))
	frappe.db.set_value("Course Chapter", chapter, "component", component)
	order = chapter_order(course)
	if chapter in order:
		order.remove(chapter)
	order.insert(max(0, min(cint(idx), len(order))), chapter)
	write_chapter_order(course, order)
	regroup_chapters(course)


def chapter_order(course: str) -> list[str]:
	return frappe.get_all(
		"Chapter Reference",
		{"parent": course, "parenttype": "LMS Course"},
		pluck="chapter",
		order_by="idx asc",
	)


def write_chapter_order(course: str, order: list[str]) -> None:
	for idx, chapter in enumerate(order, start=1):
		frappe.db.set_value(
			"Chapter Reference",
			{"chapter": chapter, "parent": course, "parenttype": "LMS Course"},
			"idx",
			idx,
		)


def regroup_chapters(course: str) -> None:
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
	order = chapter_order(course)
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
		write_chapter_order(course, grouped)


def remove_component_files(doc: Document) -> None:
	"""LMS Course Component.on_trash: its folder. Its package File is attached to it, so
	Frappe deletes that once the component is gone: deleting it here would fail, as the
	component still links to it."""
	shutil.rmtree(component_dir(doc), ignore_errors=True)


def delete_course_components(course: Document, method: str | None = None) -> None:
	"""LMS Course on_trash, after its chapters: the course's components and their files."""
	for component in frappe.get_all(DOCTYPE, {"course": course.name}, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - the course delete was authorised; its components go with it
		frappe.delete_doc(DOCTYPE, component, ignore_permissions=True)


def list_files(root: str) -> list[str]:
	"""Every file under root, as sorted paths relative to it with "/"."""
	files = []
	for folder, _dirs, names in os.walk(root):
		for name in names:
			files.append(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/"))
	return sorted(files)


# --- reading a package --------------------------------------------------------------


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_component(component: str) -> dict:
	"""A component's state; its authors also get the package's PDFs, the links that
	do not resolve, and lessons whose bookmark a new version dropped."""
	row = require_reader(component)
	result = {
		key: row[key] for key in ("name", "course", "title", "description", "status", "version", "main_file")
	}
	if not can_edit_course(row.course):
		return result
	extra = frappe.db.get_value(DOCTYPE, component, ["link_index", "lost_bookmarks"], as_dict=True)
	link_index = parse_json(extra.link_index) or {}
	package = (
		frappe.db.get_value("File", row.package, ["file_name", "file_size"], as_dict=True)
		if row.package
		else None
	)
	files = list_files(version_dir(row, row.version)) if row.version else []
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
		lost_bookmarks=parse_json(extra.lost_bookmarks) or [],
	)
	return result


def parse_json(value: str | dict | list | None) -> Any:
	if not value:
		return None
	return value if isinstance(value, dict | list) else json.loads(value)


@frappe.whitelist(methods=["POST"])
def set_main_file(component: str, path: str) -> None:
	"""Makes another PDF of the package the one lessons and bookmarks come from."""
	row = get_row(component)
	require_author(row.course)
	folder = version_dir(row, row.version)
	if not row.version or path not in list_files(folder) or not path.lower().endswith(".pdf"):
		frappe.throw(_("Pick a PDF of the package."))
	outline = read_outline(os.path.join(folder, path))
	frappe.db.set_value(
		DOCTYPE, component, {"main_file": path, "outline": json.dumps(outline) if outline else None}
	)


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - a guest reads only what a published course's preview lesson shows
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60)
def get_package_tree(component: str) -> dict:
	"""The package's files with their sizes. `openable` says whether this user may
	open the file (students: the types the viewer shows)."""
	row = require_reader(component)
	if not row.version:
		return {"version": 0, "files": []}
	root = version_dir(row, row.version)
	author = can_edit_course(row.course)
	files = [
		{
			"path": path,
			"size": os.path.getsize(os.path.join(root, path)),
			"openable": may_open(row, path, author),
		}
		for path in list_files(root)
	]
	return {"version": row.version, "files": files, "can_download": bool(author or row.allow_download)}


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - a guest reads only what a published course's preview lesson shows
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60)
def get_link_index(component: str, path: str) -> list:
	"""One PDF's links to package files and Movie annotations, for the viewer, which
	draws them itself: pdf.js shows no Movie, and this is the one place links resolve."""
	row = require_reader(component)
	links = (parse_json(frappe.db.get_value(DOCTYPE, component, "link_index")) or {}).get(path) or []
	root = version_dir(row, row.version)
	for link in links:
		link["folder"] = link["exists"] and os.path.isdir(os.path.join(root, link["target"]))
	return links


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - a guest reads only what a published course's preview lesson shows
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=1000, seconds=60 * 60)
def download_package(component: str) -> Response:
	"""The package ZIP. Frappe checks access; behind bench's nginx, nginx sends the
	bytes (send_private_file's X-Accel-Redirect), so no web worker is held."""
	row = require_reader(component)
	if not row.package or not row.version:
		raise frappe.DoesNotExistError
	if not row.allow_download and not can_edit_course(row.course):
		raise frappe.PermissionError
	file_url = frappe.db.get_value("File", row.package, "file_url")
	if not file_url or not file_url.startswith("/private/"):
		raise frappe.DoesNotExistError
	name = re.sub(r"[^\w .()-]+", "_", row.title).strip() or "package"
	return send_private_file(file_url.removeprefix("/private/"), filename=f"{name}.zip")


# --- serving files ------------------------------------------------------------------


class CoursePackageRenderer(BaseRenderer):
	"""/course-package/<component>/[v<n>/]<path>: a package's files, to those who may
	read the component. The unversioned URL lessons store redirects to the current
	version; an old version's URL is gone."""

	def can_render(self) -> bool:
		return self.path.startswith("course-package/")

	def render(self) -> Response:
		component, _sep, rest = self.path.removeprefix("course-package/").partition("/")
		try:
			row = get_row(component, ["name", "course", "version"])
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

		root = os.path.realpath(version_dir(row, row.version))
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

	def _serve(self, path: str, rel: str) -> Response:
		extension = os.path.splitext(path)[1].lower()
		if extension in SANDBOXED_TYPES:
			# Inline, in an opaque origin: scripts run, the site's session is out of reach.
			f = open(path, "rb")
			response = Response(wrap_file(frappe.local.request.environ, f), direct_passthrough=True)
			response.mimetype = mimetypes.guess_type(path)[0] or "text/plain"
			response.headers.update(SANDBOX_HEADERS)
			response.headers.update(SAFE_HEADERS)
			response.headers["Cache-Control"] = "private, max-age=3600"
			return response
		private = os.path.realpath(frappe.get_site_path("private"))
		response = send_private_file(os.path.relpath(path, private), filename=os.path.basename(rel))
		response.headers.update(SAFE_HEADERS)
		return response
