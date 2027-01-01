"""Chapters and lessons made from the bookmarks of a course package's main PDF, and kept at
their pages when a new version of the package moves them."""

import json
import time

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms.course_package_pdf import walk_outline
from lms.lms.course_packages import (
	DOCTYPE,
	chapter_order,
	get_row,
	lessons_using,
	package_url,
	parse_json,
	regroup_chapters,
	require_author,
	write_chapter_order,
)
from lms.lms.lessons.editing import create_lesson
from lms.lms.lessons.outline import update_lesson_count

MAX_IMPORT_CHAPTERS = 500
MAX_IMPORT_LESSONS = 3000
MAX_TITLE = 130  # lesson names carry a number before the title, in 140 characters


def default_levels(items: list[dict]) -> tuple[int, int]:
	"""Chapters at the shallowest level with at least three entries that have children
	(the slides' modules; the lab manual's labs, under its two parts), lessons one
	below. Failing that, the shallowest level with any; a flat outline gives chapters
	at level 1."""
	with_children = {}

	def walk(nodes: list[dict], depth: int) -> None:
		for node in nodes:
			if node["children"]:
				with_children[depth] = with_children.get(depth, 0) + 1
				walk(node["children"], depth + 1)

	walk(items, 1)
	levels = sorted(with_children)
	chosen = next((level for level in levels if with_children[level] >= 3), levels[0] if levels else 1)
	return chosen, chosen + 1


def _existing_keys(row: frappe._dict) -> set[str]:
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


def _bookmark_key(path: list[str] | None, page: int | None) -> str:
	if path:
		return json.dumps(list(path))
	return f"page:{max(cint(page), 1)}"


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def preview_bookmark_import(component: str) -> dict:
	"""The main PDF's bookmarks, the levels to take chapters and lessons from, and those in use."""
	row = get_row(component)
	require_author(row.course)
	outline = parse_json(frappe.db.get_value(DOCTYPE, component, "outline"))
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


def _clean_title(entry: dict) -> str:
	title = str(entry.get("title") or "").strip()[:MAX_TITLE]
	if not title:
		frappe.throw(_("Every chapter and lesson needs a title."))
	return title


def _clean_entry(entry: dict, pages: int) -> dict:
	title = _clean_title(entry)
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
	row = get_row(component)
	require_author(row.course)
	outline = parse_json(frappe.db.get_value(DOCTYPE, component, "outline"))
	if not row.main_file or not outline:
		frappe.throw(_("Upload a package with a main PDF that has bookmarks first."))
	url = package_url(row.name, row.main_file)
	existing = _existing_keys(row)
	created, lessons, skipped = [], 0, 0
	for chapter in _check_chapters(chapters):
		title = _clean_title(chapter)
		new = []
		for lesson in chapter.get("lessons") or []:
			clean = _clean_entry(lesson, outline["pages"])
			key = _bookmark_key(clean["path"], clean["page"])
			if key in existing:
				skipped += 1
				continue
			existing.add(key)
			new.append(clean)
		if not new:
			continue
		doc = frappe.new_doc("Course Chapter")
		doc.update({"course": row.course, "title": title, "component": row.name})
		doc.insert()
		for lesson in new:
			_add_lesson(doc.name, lesson, url)
		created.append(doc.name)
		lessons += len(new)
	if created:
		_place_chapters(row, created)
		update_lesson_count(row.course)
	return {"chapters": len(created), "lessons": lessons, "skipped": skipped}


def _check_chapters(chapters: list | str) -> list[dict]:
	if isinstance(chapters, str):
		chapters = json.loads(chapters)
	if (
		not isinstance(chapters, list)
		or len(chapters) > MAX_IMPORT_CHAPTERS
		or not all(isinstance(chapter, dict) for chapter in chapters)
	):
		frappe.throw(_("Invalid chapters"))
	if sum(len(chapter.get("lessons") or []) for chapter in chapters) > MAX_IMPORT_LESSONS:
		frappe.throw(_("Too many lessons"))
	return chapters


def _add_lesson(chapter: str, lesson: dict, url: str) -> None:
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
	create_lesson(chapter, lesson["title"], content)


def _place_chapters(row: frappe._dict, created: list[str]) -> None:
	"""New chapters after the component's last one, else at the end."""
	order = chapter_order(row.course)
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
	write_chapter_order(row.course, order)
	regroup_chapters(row.course)


def refresh_lesson_pages(row: frappe._dict, outline: dict | None) -> list[dict]:
	"""After a new version: each lesson opening the main PDF at a bookmark gets that
	bookmark's page again. Lessons whose bookmark is gone keep their page and are
	returned for the author to check."""
	if not row.main_file:
		return []
	url = package_url(row.name, row.main_file)
	pages = {
		titles: node["page"]
		for node, titles in walk_outline((outline or {}).get("items") or [])
		if node["unique"] and node["page"]
	}
	lost = []
	for lesson in lessons_using(row.name, row.course):
		content = parse_json(frappe.db.get_value("Course Lesson", lesson, "content"))
		changed = False
		for block in content.get("blocks") or []:
			data = block.get("data") or {}
			bookmark = data.get("start_bookmark")
			if data.get("file_url") != url or not bookmark:
				continue
			page = pages.get(tuple(bookmark))
			if not page:
				lost.append({"lesson": lesson, "bookmark": bookmark})
			elif max(cint(data.get("start_page")), 1) != page:
				data["start_page"] = page
				changed = True
		if changed:
			frappe.db.set_value("Course Lesson", lesson, "content", json.dumps(content))
	return lost
