"""Course components and their packages (lms.lms.course_packages)."""

import glob
import io
import json
import os
import shutil
import zipfile
from unittest.mock import patch

import frappe
from frappe.utils import set_request

from lms.lms import course_bookmarks, course_package_pdf, course_package_upload
from lms.lms import course_packages as cp
from lms.lms.doctype.course_chapter.course_chapter import get_course_outline
from lms.lms.scorm import storage
from lms.tests.test_helpers import BaseTestUtils


def make_pdf(pages=6, outline=(), annotations=()):
	"""A PDF with blank pages, bookmarks (title, page, parent title) and annotations
	((page, dict) built from plain values)."""
	from pypdf import PdfWriter
	from pypdf.generic import (
		ArrayObject,
		DictionaryObject,
		FloatObject,
		NameObject,
		NumberObject,
		TextStringObject,
	)

	def pdf(value):
		if isinstance(value, dict):
			return DictionaryObject({NameObject(k): pdf(v) for k, v in value.items()})
		if isinstance(value, list):
			return ArrayObject([pdf(v) for v in value])
		if isinstance(value, str) and value.startswith("/"):
			return NameObject(value)
		if isinstance(value, str):
			return TextStringObject(value)
		if isinstance(value, int):
			return NumberObject(value)
		return FloatObject(value)

	writer = PdfWriter()
	for _ in range(pages):
		writer.add_blank_page(612, 792)
	items = {}
	for title, page, parent in outline:
		items[title] = writer.add_outline_item(title, page - 1, parent=items.get(parent))
	for page, annotation in annotations:
		writer.add_annotation(page - 1, pdf({"/Type": "/Annot", "/Rect": [10, 10, 110, 60], **annotation}))
	out = io.BytesIO()
	writer.write(out)
	return out.getvalue()


def launch(path):
	return {"/Subtype": "/Link", "/A": {"/S": "/Launch", "/F": path}}


SLIDES_OUTLINE = [
	("Surveying", 1, None),
	("Fundamentals", 1, "Surveying"),
	("Geodesy", 2, "Surveying"),
	("Remote Sensing", 3, None),
	("Introduction", 3, "Remote Sensing"),
	("GIS", 4, None),
	("Concepts", 4, "GIS"),
	("Raster", 5, "GIS"),
	("References", 6, None),
]


def make_zip(entries, root="slides/"):
	out = io.BytesIO()
	with zipfile.ZipFile(out, "w") as zf:
		for name, data in entries.items():
			zf.writestr(f"{root}{name}" if not name.startswith("!") else name[1:], data)
	return out.getvalue()


def sample_package(extra=None, outline=SLIDES_OUTLINE):
	main = make_pdf(
		outline=outline,
		annotations=[
			(1, launch("code/slant range.py")),
			(
				2,
				{
					"/Subtype": "/Link",
					"/A": {"/S": "/GoToR", "/F": "practice/practice.pdf", "/D": "topic-1.1"},
				},
			),
			(3, {"/Subtype": "/Link", "/A": {"/S": "/URI", "/URI": "data/lab1/"}}),
			(4, {"/Subtype": "/Movie", "/Movie": {"/F": "video/scan.mp4"}}),
			(5, launch("code/missing.py")),
			(5, {"/Subtype": "/Link", "/A": {"/S": "/URI", "/URI": "https://example.com"}}),
		],
	)
	entries = {
		"main.pdf": main,
		"code/slant range.py": b"print('hi')",
		"practice/practice.pdf": make_pdf(pages=2),
		"data/lab1/roads.gpkg": b"gpkg",
		"data/lab1/ReadMe": b"read me",
		"video/scan.mp4": b"mp4",
		"code/plot.html": b"<script>alert(1)</script>",
		"Indian Cities Database.csv": b"a,b",
		"!__MACOSX/slides/._main.pdf": b"junk",
		".DS_Store": b"junk",
	}
	entries.update(extra or {})
	return make_zip(entries)


class TestCoursePackages(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		key = frappe.generate_hash(length=6)
		cls.author = cls._create_user(
			f"pkg-author-{key}@example.com", "Ann", "Author", ["LMS Instructor"]
		).name
		cls.student = cls._create_user(f"pkg-student-{key}@example.com", "Stu", "Dent", ["LMS Student"]).name
		cls.outsider = cls._create_user(f"pkg-out-{key}@example.com", "Out", "Sider", ["LMS Student"]).name
		cls._require_no_moderators(cls.author, cls.student, cls.outsider)
		cls.course = cls._create_course(f"Packages {key}", instructor=cls.author).name
		cls._create_enrollment(cls.student, cls.course)
		cls.title = f"pkgtest {key}"

	@classmethod
	def tearDownClass(cls):
		shutil.rmtree(frappe.get_site_path("private", cp.ROOT, cls.course), ignore_errors=True)
		for path in glob.glob(frappe.get_site_path("private", "files", f"{frappe.scrub(cls.title)}*.zip")):
			os.remove(path)
		super().tearDownClass()

	def setUp(self):
		super().setUp()
		frappe.cache.delete_keys("lms:course-package-access:")
		frappe.set_user(self.author)
		self.component = cp.save_component(self.course, self.title, "Slides and code")

	def tearDown(self):
		frappe.set_user("Administrator")
		shutil.rmtree(frappe.get_site_path("private", cp.ROOT, self.course), ignore_errors=True)
		super().tearDown()

	def _upload(self, data, piece=4096):
		upload_id = frappe.generate_hash(length=32)
		enqueue = frappe.enqueue

		def run_now(method, **kwargs):
			# The unpacking job runs at once; anything else is queued as usual.
			if method != "lms.lms.course_package_upload.process_package":
				return enqueue(method, **kwargs)
			course_package_upload.process_package(kwargs["component"], kwargs["file"], kwargs["user"])

		with patch.object(frappe, "enqueue", side_effect=run_now):
			for offset in range(0, len(data), piece):
				result = course_package_upload.receive_piece(
					self.component, upload_id, offset, len(data), io.BytesIO(data[offset : offset + piece])
				)
		return result

	def _row(self):
		return frappe.get_doc(cp.DOCTYPE, self.component)

	def _render(self, path, user=None, headers=None):
		frappe.set_user(user or self.author)
		set_request(method="GET", path=f"/{path}", headers=headers or {})
		return cp.CoursePackageRenderer(path=path).render()

	# --- unpacking ---------------------------------------------------------------

	def test_upload_unpacks_with_folders_kept(self):
		self._upload(sample_package())
		row = self._row()
		self.assertEqual((row.status, row.version, row.main_file), ("Ready", 1, "main.pdf"))
		files = cp.list_files(cp.version_dir(row, 1))
		# The single top folder is the root; OS clutter is left out; names keep their spaces.
		self.assertIn("code/slant range.py", files)
		self.assertIn("Indian Cities Database.csv", files)
		self.assertFalse([f for f in files if "MACOSX" in f or "DS_Store" in f])
		self.assertEqual(row.file_count, len(files))
		self.assertTrue(row.package)

	def test_upload_pieces_must_arrive_in_order(self):
		data = sample_package()
		upload_id = frappe.generate_hash(length=32)
		course_package_upload.receive_piece(self.component, upload_id, 0, len(data), io.BytesIO(data[:100]))
		with self.assertRaises(frappe.ValidationError):
			course_package_upload.receive_piece(
				self.component, upload_id, 500, len(data), io.BytesIO(data[500:600])
			)

	def test_upload_over_the_cap_is_refused(self):
		with patch.object(course_package_upload, "_max_bytes", return_value=1000):
			with self.assertRaises(frappe.ValidationError):
				course_package_upload.receive_piece(
					self.component, frappe.generate_hash(length=32), 0, 5000, io.BytesIO(b"x")
				)

	def test_upload_by_a_non_author_is_refused(self):
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			course_package_upload.receive_piece(
				self.component, frappe.generate_hash(length=32), 0, 10, io.BytesIO(b"x")
			)

	def test_upload_while_processing_is_refused(self):
		frappe.db.set_value(cp.DOCTYPE, self.component, "status", "Processing")
		with self.assertRaises(frappe.ValidationError):
			course_package_upload.receive_piece(
				self.component, frappe.generate_hash(length=32), 0, 10, io.BytesIO(b"x")
			)

	def test_hostile_archives_are_refused_and_the_live_version_stays(self):
		self._upload(sample_package())
		for name in ("../escape.txt", "/abs.txt", "C:/win.txt"):
			with self.subTest(name=name):
				self._upload(make_zip({f"!{name}": b"x", "!ok.txt": b"y"}, root=""))
				row = self._row()
				self.assertEqual((row.status, row.version), ("Failed", 1))
				self.assertTrue(os.path.isfile(os.path.join(cp.version_dir(row, 1), "main.pdf")))

	def test_archive_limits_apply_to_packages(self):
		bomb = io.BytesIO()
		with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zf:
			zf.writestr("zeros.bin", b"\0" * 5 * 1024 * 1024)  # about 1000:1
		bomb = bomb.getvalue()
		many = make_zip({f"!f{i}.txt": b"x" for i in range(6)}, root="")
		dest = frappe.get_site_path("private", "pkg-limits-test")
		with patch.object(storage, "MAX_MEMBERS", 5):
			for label, data in (("compression ratio", bomb), ("file count", many)):
				with self.subTest(label), self.assertRaises(frappe.ValidationError):
					course_package_upload.extract_package(io.BytesIO(data), dest)
				self.assertFalse(os.path.exists(dest))

	def test_symlink_entry_is_refused(self):
		out = io.BytesIO()
		with zipfile.ZipFile(out, "w") as zf:
			info = zipfile.ZipInfo("link")
			info.external_attr = 0o120777 << 16
			zf.writestr(info, "/etc/passwd")
		with self.assertRaises(frappe.ValidationError):
			course_package_upload.extract_package(
				io.BytesIO(out.getvalue()), frappe.get_site_path("private", "pkg-x-test")
			)

	def test_new_version_switches_and_removes_the_old(self):
		self._upload(sample_package())
		first_package = self._row().package
		self._upload(sample_package({"extra.txt": b"new"}))
		row = self._row()
		self.assertEqual((row.status, row.version), ("Ready", 2))
		self.assertEqual(os.listdir(cp.component_dir(row)), ["v2"])
		self.assertFalse(frappe.db.exists("File", first_package))

	# --- reading PDFs ------------------------------------------------------------

	def test_outline_and_links_are_read(self):
		self._upload(sample_package())
		row = self._row()
		outline = json.loads(row.outline)
		self.assertEqual(
			[i["title"] for i in outline["items"]], ["Surveying", "Remote Sensing", "GIS", "References"]
		)
		self.assertEqual(
			outline["items"][2]["children"][1], {"title": "Raster", "page": 5, "children": [], "unique": True}
		)

		links = {link["raw"]: link for link in json.loads(row.link_index)["main.pdf"]}
		self.assertEqual(links["code/slant range.py"]["target"], "code/slant range.py")
		self.assertEqual(
			(links["practice/practice.pdf"]["target"], links["practice/practice.pdf"]["dest"]),
			("practice/practice.pdf", "topic-1.1"),
		)
		self.assertTrue(links["data/lab1/"]["exists"])  # a folder
		self.assertEqual(links["video/scan.mp4"]["kind"], "movie")
		self.assertFalse(links["code/missing.py"]["exists"])
		self.assertNotIn("https://example.com", links)
		# The viewer gets them with folders told apart.
		viewer = {link["raw"]: link["folder"] for link in cp.get_link_index(self.component, "main.pdf")}
		self.assertEqual((viewer["data/lab1/"], viewer["code/slant range.py"]), (True, False))
		missing = cp.get_component(self.component)["missing_links"]
		self.assertEqual([m["target"] for m in missing], ["code/missing.py"])

	def test_duplicate_bookmark_paths_are_not_unique(self):
		outline = course_package_pdf.read_outline(
			io.BytesIO(
				make_pdf(outline=[("References", 1, None), ("References", 2, None), ("Intro", 3, None)])
			)
		)
		self.assertEqual([i["unique"] for i in outline["items"]], [False, False, True])

	def test_resolve_link(self):
		files = ["main.pdf", "practice/practice.pdf", "code/A.py", "data/lab1/x.gpkg", "Indian Cities.csv"]
		cases = {
			("main.pdf", "code/A.py"): ("code/A.py", "file"),
			("main.pdf", "./code/a.py"): ("code/A.py", "file"),  # unique match ignoring case
			("main.pdf", "file:data/lab1/"): ("data/lab1", "folder"),
			("practice/practice.pdf", "../main.pdf"): ("main.pdf", "file"),
			("main.pdf", "../outside.pdf"): (None, None),
			("main.pdf", "/etc/passwd"): (None, None),
			("main.pdf", "code/nope.py"): (None, None),
			("main.pdf", "Indian%20Cities.csv"): ("Indian Cities.csv", "file"),  # a URI escapes spaces
		}
		for (pdf, target), expected in cases.items():
			with self.subTest(target=target):
				self.assertEqual(course_package_pdf.resolve_link(pdf, target, files), expected)

	def test_default_levels(self):
		slides = course_package_pdf.read_outline(io.BytesIO(make_pdf(outline=SLIDES_OUTLINE)))["items"]
		self.assertEqual(course_bookmarks.default_levels(slides), (1, 2))
		parts = [
			{
				"title": f"Part {p}",
				"children": [
					{"title": f"Lab {p}.{n}", "children": [{"title": "Section", "children": []}]}
					for n in range(4)
				],
			}
			for p in range(2)
		]
		labs = [{"title": "Title", "children": []}, *parts]
		self.assertEqual(course_bookmarks.default_levels(labs), (2, 3))
		self.assertEqual(course_bookmarks.default_levels([{"title": "Flat", "children": []}]), (1, 2))

	# --- chapters from bookmarks -----------------------------------------------------

	def _import(self):
		preview = course_bookmarks.preview_bookmark_import(self.component)
		self.assertEqual((preview["chapter_level"], preview["lesson_level"]), (1, 2))
		chapters = [
			{
				"title": item["title"],
				"lessons": [
					{
						"title": child["title"],
						"page": child["page"],
						"unique": child["unique"],
						"path": [item["title"], child["title"]],
					}
					for child in item["children"]
				]
				or [
					{
						"title": item["title"],
						"page": item["page"],
						"unique": item["unique"],
						"path": [item["title"]],
					}
				],
			}
			for item in preview["items"]
		]
		return course_bookmarks.import_bookmarks(self.component, chapters)

	def test_import_creates_chapters_and_lessons_once(self):
		self._upload(sample_package())
		self.assertEqual(self._import(), {"chapters": 4, "lessons": 6, "skipped": 0})
		chapters = frappe.get_all("Course Chapter", {"component": self.component}, pluck="name")
		self.assertEqual(len(chapters), 4)
		lesson = frappe.get_doc("Course Lesson", {"course": self.course, "title": "Raster"})
		data = json.loads(lesson.content)["blocks"][0]["data"]
		self.assertEqual(
			data,
			{
				"file_url": f"/course-package/{self.component}/main.pdf",
				"file_type": "PDF",
				"start_page": 5,
				"start_bookmark": ["GIS", "Raster"],
			},
		)
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "lessons"), 6)
		# Again: nothing new, nothing removed.
		self.assertEqual(self._import(), {"chapters": 0, "lessons": 0, "skipped": 6})

	def test_new_version_refreshes_lesson_pages(self):
		self._upload(sample_package())
		self._import()
		# Raster moves to page 6; Introduction is gone.
		moved = [
			(t, 6 if t == "Raster" else p, parent) for t, p, parent in SLIDES_OUTLINE if t != "Introduction"
		]
		self._upload(sample_package(outline=moved))
		raster = frappe.get_doc("Course Lesson", {"course": self.course, "title": "Raster"})
		self.assertEqual(json.loads(raster.content)["blocks"][0]["data"]["start_page"], 6)
		lost = json.loads(self._row().lost_bookmarks)
		self.assertEqual([entry["bookmark"] for entry in lost], [["Remote Sensing", "Introduction"]])

	# --- access and serving ----------------------------------------------------------

	def test_who_may_read(self):
		self._upload(sample_package())
		row = cp.get_row(self.component)
		self.assertTrue(cp.can_read_component(row, user=self.author))
		# No lesson uses the component yet: only its authors.
		self.assertFalse(cp.can_read_component(row, user=self.student))
		self._import()
		self.assertTrue(cp.can_read_component(row, user=self.student))
		self.assertFalse(cp.can_read_component(row, user=self.outsider))
		self.assertFalse(cp.can_read_component(row, user="Guest"))
		lesson = frappe.get_all("Course Lesson", {"course": self.course}, pluck="name", limit=1)[0]
		frappe.db.set_value("Course Lesson", lesson, "include_in_preview", 1)
		# A refusal is not remembered: the new preview lesson lets a guest in at once.
		self.assertTrue(cp.can_read_component(row, user="Guest"))

	def test_one_lesson_decides_who_may_read(self):
		self._upload(sample_package())
		self._import()
		row = cp.get_row(self.component)
		with patch.object(cp, "can_access_lesson", return_value=False) as check:
			self.assertFalse(cp.can_read_component(row, user=self.outsider))
		self.assertEqual(check.call_count, 1)  # not one per lesson

	def test_unversioned_url_redirects_and_old_versions_are_gone(self):
		self._upload(sample_package())
		response = self._render(f"course-package/{self.component}/code/slant range.py")
		self.assertEqual(response.status_code, 302)
		self.assertEqual(
			response.headers["Location"], f"/course-package/{self.component}/v1/code/slant%20range.py"
		)
		self._upload(sample_package())
		with self.assertRaises(frappe.PageDoesNotExistError):
			self._render(f"course-package/{self.component}/v1/main.pdf")

	def test_html_is_sandboxed_and_files_go_through_nginx(self):
		self._upload(sample_package())
		html = self._render(f"course-package/{self.component}/v1/code/plot.html")
		self.assertIn("sandbox", html.headers["Content-Security-Policy"])
		self.assertNotIn("attachment", html.headers.get("Content-Disposition", ""))
		# bench's nginx strips .html from URLs.
		self.assertEqual(self._render(f"course-package/{self.component}/v1/code/plot").status_code, 200)
		pdf = self._render(
			f"course-package/{self.component}/v1/main.pdf", headers={"X-Use-X-Accel-Redirect": "True"}
		)
		self.assertTrue(pdf.headers["X-Accel-Redirect"].startswith("/protected/private/course-packages/"))

	def test_students_open_only_the_types_the_viewer_shows(self):
		self._upload(sample_package())
		self._import()
		self.assertEqual(
			self._render(
				f"course-package/{self.component}/v1/data/lab1/ReadMe", user=self.student
			).status_code,
			200,
		)
		with self.assertRaises(frappe.PermissionError):
			self._render(f"course-package/{self.component}/v1/data/lab1/roads.gpkg", user=self.student)
		self.assertEqual(
			self._render(f"course-package/{self.component}/v1/data/lab1/roads.gpkg").status_code, 200
		)
		with self.assertRaises(frappe.PermissionError):
			self._render(f"course-package/{self.component}/v1/main.pdf", user=self.outsider)
		with self.assertRaises((frappe.PermissionError, frappe.PageDoesNotExistError)):
			self._render(f"course-package/{self.component}/v1/../../../../site_config.json")

	def test_download_package(self):
		self._upload(sample_package())
		self._import()
		frappe.set_user(self.student)
		set_request(method="GET", path="/", headers={"X-Use-X-Accel-Redirect": "True"})
		frappe.local.request_ip = "127.0.0.1"  # for the endpoint's rate limit
		response = cp.download_package(self.component)
		self.assertTrue(response.headers["X-Accel-Redirect"].startswith("/protected/private/files/"))
		frappe.set_user(self.author)
		cp.save_component(self.course, self.title, allow_download=0, component=self.component)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			cp.download_package(self.component)

	# --- outline grouping --------------------------------------------------------------

	def test_chapters_move_between_components_and_stay_grouped(self):
		other = cp.save_component(self.course, f"{self.title} lab")
		names = [self._create_chapter(f"{self.title} ch{i}", self.course).name for i in range(3)]
		frappe.set_user("Administrator")
		for idx, name in enumerate(names, start=1):
			self._create_chapter_reference(self.course, name, idx)
		frappe.set_user(self.author)
		cp.move_chapter(names[0], other, 0)
		cp.move_chapter(names[2], self.component, 2)
		order = cp.chapter_order(self.course)
		self.assertEqual(order, [names[2], names[0], names[1]])
		cp.reorder_components(self.course, [other, self.component])
		self.assertEqual(cp.chapter_order(self.course), [names[0], names[2], names[1]])
		components = cp.get_course_components(self.course)
		self.assertEqual([c["name"] for c in components], [other, self.component])
		outline = {c.name: c.get("component") for c in get_course_outline(self.course)}
		self.assertEqual(outline, {names[0]: other, names[2]: self.component, names[1]: None})

	def test_chapter_component_must_be_of_its_course(self):
		frappe.set_user("Administrator")  # only a Moderator publishes a course
		other_course = self._create_course(f"{self.title} other", instructor=self.author).name
		chapter = self._create_chapter(f"{self.title} x", other_course)
		chapter.component = self.component
		with self.assertRaises(frappe.ValidationError):
			chapter.save()

	def test_component_shown_by_lessons_cannot_be_deleted(self):
		self._upload(sample_package())
		chapter = self._create_chapter(f"{self.title} z", self.course)
		url = f"/course-package/{self.component}/main.pdf"
		content = json.dumps({"blocks": [{"type": "upload", "data": {"file_url": url}}]})
		self._create_lesson(f"{self.title} z1", chapter.name, self.course, content=content)
		with self.assertRaisesRegex(frappe.ValidationError, "Lessons show"):
			cp.delete_component(self.component)
		# Once no lesson shows it, it goes with its package and files.
		package, folder = self._row().package, cp.component_dir(self._row())
		frappe.db.set_value("Course Lesson", {"chapter": chapter.name}, "content", "{}")
		cp.delete_component(self.component)
		self.assertFalse(frappe.db.exists("File", package))
		self.assertFalse(os.path.exists(folder))

	def test_deleting_the_course_deletes_its_components_and_files(self):
		frappe.set_user("Administrator")
		course = self._create_course(f"{self.title} gone", instructor=self.author).name
		component = frappe.get_doc({"doctype": cp.DOCTYPE, "course": course, "title": "Theory"}).insert()
		self.component = component.name
		self._upload(sample_package())
		package, folder = self._row().package, cp.component_dir(component)
		try:
			frappe.delete_doc("LMS Course", course)
			self.assertFalse(frappe.db.exists(cp.DOCTYPE, component.name))
			self.assertFalse(frappe.db.exists("File", package))
			self.assertFalse(os.path.exists(folder))
		finally:
			shutil.rmtree(os.path.dirname(folder), ignore_errors=True)

	def test_an_imported_chapter_leaves_its_component_behind(self):
		from lms.lms.course_transfer.importer import create_chapter_docs

		frappe.set_user("Administrator")
		course = self._create_course(f"{self.title} copy", instructor=self.author).name
		archive = io.BytesIO()
		with zipfile.ZipFile(archive, "w") as zf:
			zf.writestr(
				"chapters/c.json", json.dumps({"name": "c", "title": "Copied", "component": self.component})
			)
		with zipfile.ZipFile(archive) as zf:
			[chapter] = create_chapter_docs(zf, course).values()
		self.assertEqual((chapter.course, chapter.component), (course, None))

	def test_component_with_chapters_cannot_be_deleted(self):
		chapter = self._create_chapter(f"{self.title} y", self.course)
		frappe.db.set_value("Course Chapter", chapter.name, "component", self.component)
		with self.assertRaises(frappe.ValidationError):
			cp.delete_component(self.component)
