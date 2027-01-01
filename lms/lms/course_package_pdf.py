"""What a course package's PDFs hold: their bookmarks, and their links to the package's files."""

import os
import posixpath
import re
from collections import Counter
from collections.abc import Iterator
from typing import IO, Any
from urllib.parse import unquote


def folders_of(files: list[str]) -> set[str]:
	folders = set()
	for path in files:
		parts = path.split("/")[:-1]
		for i in range(1, len(parts) + 1):
			folders.add("/".join(parts[:i]))
	return folders


def _reader(path: str | IO) -> Any:
	from pypdf import PdfReader

	return PdfReader(path, strict=False)


def read_outline(path: str | IO) -> dict | None:
	"""The PDF's bookmarks as {pages, items: [{title, page, unique, children}]}; `unique`
	is whether no other bookmark has the same path of titles."""
	try:
		reader = _reader(path)
		pages = len(reader.pages)
	except Exception:
		return None
	try:
		items = _read_items(reader, reader.outline)
	except Exception:
		items = []
	seen = Counter(titles for _node, titles in walk_outline(items))
	for node, titles in walk_outline(items):
		node["unique"] = seen[titles] == 1
	return {"pages": pages, "items": items}


def _read_items(reader: Any, items: list) -> list[dict]:
	"""pypdf lists a bookmark's children right after it, as a list."""
	nodes = []
	for item in items:
		if isinstance(item, list):
			(nodes[-1]["children"] if nodes else nodes).extend(_read_items(reader, item))
			continue
		try:
			page = reader.get_destination_page_number(item) + 1
		except Exception:
			page = None
		nodes.append({"title": str(item.title or "").strip(), "page": page or None, "children": []})
	return nodes


def walk_outline(nodes: list[dict], above: tuple = ()) -> Iterator[tuple[dict, tuple]]:
	"""Every bookmark with its path of titles."""
	for node in nodes:
		titles = (*above, node["title"])
		yield node, titles
		yield from walk_outline(node["children"], titles)


def resolve_link(
	from_pdf: str, target: str, files: list[str], folders: set[str] | None = None
) -> tuple[str | None, str | None]:
	"""A link's target as a package path: relative to the folder of the PDF holding it,
	never outside the package. Exact match first, then a unique match ignoring case.
	Returns (path, kind) with kind "file" or "folder", or (None, None)."""
	folders = folders if folders is not None else folders_of(files)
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


def _filespec(spec: Any) -> str | None:
	if spec is None:
		return None
	spec = spec.get_object() if hasattr(spec, "get_object") else spec
	if hasattr(spec, "get"):
		spec = spec.get("/UF") or spec.get("/F")
	return str(spec) if spec is not None else None


def index_links(root: str, pdfs: list[str], files: list[str]) -> dict:
	"""Each PDF's links to package files, and its Movie annotations (pdf.js shows
	neither a Movie nor its file): {pdf: [{page, rect, kind, target, raw, dest, exists}]}.
	`rect` is in PDF user space, as the annotation stores it."""
	folders = folders_of(files)
	index = {}
	for pdf in pdfs:
		found = []
		for number, annotation in _annotations(os.path.join(root, pdf)):
			try:
				entry = _link_entry(annotation)
				rect = entry_rect(annotation)
			except Exception:
				continue
			if not entry:
				continue
			kind, target, dest = entry
			path, _sep, fragment = target.partition("#")
			resolved, _kind = resolve_link(pdf, path, files, folders)
			found.append(
				{
					"page": number,
					"rect": rect,
					"kind": kind,
					"target": resolved or path,
					"raw": target,
					"dest": dest or fragment or None,
					"exists": bool(resolved),
				}
			)
		if found:
			index[pdf] = found
	return index


def _annotations(path: str) -> Iterator[tuple[int, Any]]:
	"""(page, annotation) of each annotation that can be read."""
	try:
		pages = list(_reader(path).pages)
	except Exception:
		return
	for number, page in enumerate(pages, start=1):
		try:
			refs = page.get("/Annots") or []
			annotations = [ref.get_object() for ref in refs.get_object()] if refs else []
		except Exception:
			continue
		for annotation in annotations:
			yield number, annotation


def entry_rect(annotation: Any) -> list[float]:
	return [round(float(value), 2) for value in annotation.get("/Rect", [])][:4]


def _link_entry(annotation: Any) -> tuple[str, str, str | None] | None:
	"""(kind, target, dest) of a link to a file or a Movie annotation, else None."""
	subtype = annotation.get("/Subtype")
	if subtype == "/Movie" and "/Movie" in annotation:
		target = _filespec(annotation["/Movie"].get_object().get("/F"))
		return ("movie", target, None) if target else None
	if subtype != "/Link" or "/A" not in annotation:
		return None
	action = annotation["/A"].get_object()
	kind = action.get("/S")
	if kind in ("/Launch", "/GoToR"):
		target = _filespec(action.get("/F"))
		return ("link", target, _goto_dest(action) if kind == "/GoToR" else None) if target else None
	uri = str(action.get("/URI") or "") if kind == "/URI" else ""
	if not uri or uri.startswith("#") or re.match(r"^[a-z][a-z0-9+.-]*:", uri, re.I):
		return None
	return ("link", uri, None)


def _goto_dest(action: Any) -> str | None:
	"""A named destination, or `page=N` for an explicit one: [page index, view …]."""
	dest = action.get("/D")
	if isinstance(dest, str):
		return str(dest)
	try:
		return f"page={int(dest[0]) + 1}"
	except Exception:
		return None
