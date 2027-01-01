import ast
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from lms.lms import kit_fingerprint as kf

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
T = 'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'


def notebook(cells, **extra) -> bytes:
	return json.dumps({"cells": cells, "metadata": extra, "nbformat": 4, "nbformat_minor": 5}).encode()


def code(source, outputs=(), count=None):
	return {
		"cell_type": "code",
		"source": source,
		"outputs": list(outputs),
		"execution_count": count,
		"metadata": {},
	}


def docx(body: str, saved="2026-01-01T00:00:00Z") -> bytes:
	return _zip(
		{
			"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>",
			"docProps/core.xml": f"<cp>{saved}</cp>",
		}
	)


def odt(body: str) -> bytes:
	return _zip({"content.xml": f"<office {T}><text:body>{body}</text:body></office>"})


def _zip(members: dict) -> bytes:
	out = io.BytesIO()
	with zipfile.ZipFile(out, "w") as zf:
		for name, text in members.items():
			zf.writestr(name, text)
	return out.getvalue()


class TestKitFingerprint(unittest.TestCase):
	"""Notebooks and documents are fingerprinted by content; a kit carries this very
	file as .assets/fingerprint.py, for submit.py."""

	def setUp(self):
		self.folder = tempfile.mkdtemp()

	def tearDown(self):
		shutil.rmtree(self.folder)

	def _file(self, name, data: bytes) -> str:
		path = os.path.join(self.folder, name)
		with open(path, "wb") as f:
			f.write(data)
		return path

	def fp(self, name, data, using=kf.fingerprint):
		return using(self._file(name, data))

	def test_a_notebook_ignores_outputs_counts_and_metadata(self):
		blank = self.fp("a.ipynb", notebook([code("x = 1\n")]))
		run = self.fp("b.ipynb", notebook([code(["x = 1", "\n"], [{"text": "1"}], 3)], kernel="py3"))
		edited = self.fp("c.ipynb", notebook([code("x = 2\n")]))
		self.assertEqual(blank, run)
		self.assertNotEqual(blank, edited)
		self.assertTrue(blank.startswith("ipynb1:"))

	def test_a_document_ignores_formatting_and_save_times(self):
		plain = self.fp("a.docx", docx("<w:p><w:r><w:t>Answer: 42</w:t></w:r></w:p>"))
		resaved = self.fp(
			"b.docx",
			docx(
				'<w:p w:rsidR="00AB"><w:r><w:rPr><w:b/></w:rPr><w:t>Answer:</w:t></w:r>'
				'<w:r><w:t xml:space="preserve">  42 </w:t></w:r></w:p><w:p/>',
				saved="2026-06-01T12:00:00Z",
			),
		)
		edited = self.fp("c.docx", docx("<w:p><w:r><w:t>Answer: 43</w:t></w:r></w:p>"))
		self.assertEqual(plain, resaved)
		self.assertNotEqual(plain, edited)
		self.assertTrue(plain.startswith("docx1:"))

	def test_an_odt_reads_paragraphs_and_headings(self):
		a = self.fp("a.odt", odt("<text:h>Q1</text:h><text:p>Answer <text:span>42</text:span></text:p>"))
		b = self.fp("b.odt", odt("<text:h>Q1</text:h><text:p>Answer 42</text:p>"))
		c = self.fp("c.odt", odt("<text:h>Q1</text:h><text:p>Answer 41</text:p>"))
		self.assertEqual(a, b)
		self.assertNotEqual(a, c)
		self.assertTrue(a.startswith("odt1:"))

	def test_anything_else_or_unreadable_is_its_bytes(self):
		for name, data in {
			"out.csv": b"a,b\n1,2\n",
			"broken.docx": b"not a zip",
			"broken.ipynb": b"{not json",
			"empty.odt": _zip({"other.xml": "<x/>"}),
		}.items():
			with self.subTest(name=name):
				self.assertEqual(self.fp(name, data), "sha256:" + hashlib.sha256(data).hexdigest())

	def test_an_oversized_document_part_falls_back_to_bytes(self):
		data = docx("<w:p><w:r><w:t>" + "x" * 2000 + "</w:t></w:r></w:p>")
		with patch.object(kf, "FINGERPRINT_MAX_XML", 1000):
			self.assertTrue(self.fp("big.docx", data).startswith("sha256:"))

	def test_a_copy_in_a_kit_works_on_its_own(self):
		"""As submit.py loads .assets/fingerprint.py: by path, outside the app."""
		copy = self._file("fingerprint.py", open(kf.__file__, "rb").read())
		spec = importlib.util.spec_from_file_location("kit_copy", copy)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		samples = {
			"n.ipynb": notebook([code("y = 2\n", [{"text": "2"}], 1)]),
			"d.docx": docx("<w:p><w:r><w:t>Hello</w:t></w:r></w:p>"),
			"o.odt": odt("<text:p>Hello</text:p>"),
			"f.bin": b"\x00\x01",
		}
		for name, data in samples.items():
			with self.subTest(name=name):
				self.assertEqual(self.fp(name, data, module.fingerprint), self.fp(name, data))

	def test_it_imports_only_the_standard_library(self):
		with open(kf.__file__) as f:
			tree = ast.parse(f.read())
		imported = {
			alias.name.split(".")[0]
			for node in ast.walk(tree)
			if isinstance(node, ast.Import)
			for alias in node.names
		} | {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
		self.assertTrue(imported)
		self.assertLessEqual(imported, set(sys.stdlib_module_names))
