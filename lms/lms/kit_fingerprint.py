# ruff: noqa: ANN001, ANN002, ANN003, ANN201, ANN202, ANN204, ANN206
"""Content fingerprints of an Assignment Kit's notebooks and documents.

The one reference copy. The kit build copies this file, unchanged, into every
kit as .assets/fingerprint.py, with its SHA-256 in .assets/config.json
(`fingerprint_py`), and submit.py imports it from there to write an archive's
manifest. So the fingerprints in a manifest and the ones the server checks them
against come from the same code. It must stay standard library only, with no
side effects on import: it runs on a student's machine.

A fingerprint ignores what changes without any real edit: a notebook's outputs,
execution counts and metadata; a document's formatting, revision ids and
timestamps. It is "<kind>:<sha256 of the canonical bytes>":
- ipynb1: type and source of each non-empty cell;
- docx1: the text of word/document.xml, paragraph by paragraph;
- odt1: the same from content.xml;
- sha256: any other file, or one that can't be read as its type: its bytes.
A change to how a kind is computed needs a new kind (ipynb2), so manifests
already sent still check against the old one.
"""

import hashlib
import json
import xml.etree.ElementTree as ElementTree
import zipfile

FINGERPRINT_MAX_XML = 25 * 1024 * 1024  # a document's text part, unpacked; past it, bytes only
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ODF_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def _notebook_canonical(data):
	"""Type and source of each non-empty cell, or None if `data` isn't a notebook."""
	try:
		cells = json.loads(data)["cells"]
	except (ValueError, KeyError, TypeError):
		return None
	if not isinstance(cells, list):
		return None
	canonical = b""
	for cell in cells:
		source = cell.get("source", "") if isinstance(cell, dict) else ""
		source = "".join(str(x) for x in source) if isinstance(source, list) else str(source)
		source = source.replace("\r\n", "\n").rstrip(" \t\n\r\0\x0b").encode("utf-8")
		if source:
			cell_type = str(cell.get("cell_type", "")).encode("utf-8")
			canonical += cell_type + b"\n" + str(len(source)).encode() + b"\n" + source + b"\n"
	return canonical


def _document_canonical(path, member, paragraph_tags):
	"""The text of `member` in the zip at `path`, one line per non-empty paragraph,
	whitespace collapsed; None if it can't be read."""
	try:
		with zipfile.ZipFile(path) as zf, zf.open(member) as part:
			xml = part.read(FINGERPRINT_MAX_XML + 1)
		if len(xml) > FINGERPRINT_MAX_XML:
			return None
		# expat resolves no external entities and caps entity expansion
		root = ElementTree.fromstring(xml)
	except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError, RuntimeError, ValueError):
		return None
	lines = []
	for element in root.iter():
		if element.tag in paragraph_tags:
			text = " ".join("".join(element.itertext()).split())
			if text:
				lines.append(text)
	return "\n".join(lines).encode("utf-8")


def fingerprint(path):
	"""The content fingerprint of the file at `path` (see the module's docstring)."""
	name = str(path).lower()
	canonical, kind = None, "sha256"
	if name.endswith(".ipynb"):
		with open(path, "rb") as f:
			canonical, kind = _notebook_canonical(f.read()), "ipynb1"
	elif name.endswith(".docx"):
		canonical, kind = _document_canonical(path, "word/document.xml", {WORD + "p"}), "docx1"
	elif name.endswith(".odt"):
		canonical, kind = _document_canonical(path, "content.xml", {ODF_TEXT + "p", ODF_TEXT + "h"}), "odt1"
	if canonical is not None:
		return f"{kind}:{hashlib.sha256(canonical).hexdigest()}"
	digest = hashlib.sha256()
	with open(path, "rb") as f:
		while chunk := f.read(1024 * 1024):
			digest.update(chunk)
	return f"sha256:{digest.hexdigest()}"
