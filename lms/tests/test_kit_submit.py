import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from lms.lms import kit_fingerprint
from lms.lms.assignment_kit.kit import FINGERPRINT_PY, SUBMIT_PY, sha256_file


def load_submit():
	spec = importlib.util.spec_from_file_location("kit_submit", SUBMIT_PY)
	module = importlib.util.module_from_spec(spec)
	# Loading it installs what it lacks; the notebook tools aren't in the test env.
	with patch("subprocess.check_call"), contextlib.redirect_stdout(io.StringIO()):
		spec.loader.exec_module(module)
	return module


submit = load_submit()

NOTEBOOK = json.dumps(
	{
		"nbformat": 4,
		"nbformat_minor": 5,
		"metadata": {},
		"cells": [{"cell_type": "code", "source": "# answer"}],
	}
)


class TestSubmitPy(unittest.TestCase):
	"""The kit's submit.py, as a student runs it (ASSIGNMENT_KIT_SPEC.md §5)."""

	def setUp(self):
		self.folder = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.folder)
		previous = os.getcwd()
		os.chdir(self.folder)
		self.addCleanup(os.chdir, previous)
		os.makedirs(".assets")
		shutil.copy(FINGERPRINT_PY, ".assets/fingerprint.py")
		self.instruction = "instructions.ipynb"

	def write(self, path, data):
		os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
		with open(path, "wb" if isinstance(data, bytes) else "w") as f:
			f.write(data)

	def kit(self, instruction="instructions.ipynb", content=NOTEBOOK, **config):
		self.instruction = instruction
		self.write(instruction, content)
		base = {instruction: kit_fingerprint.fingerprint(instruction)}
		config = {
			"version": 2,
			"lms_base_url": "https://lms.example.org",
			"lms_assignment": "a-1",
			"assignment_id": "a-1",
			"instruction_file": instruction,
			"submission_files": [
				instruction,
				os.path.splitext(instruction)[0] + ".pdf",
				"output/r.csv",
				"output/plots/",
			],
			"base_files": base,
			"submit_py": sha256_file(SUBMIT_PY),
			"fingerprint_py": sha256_file(FINGERPRINT_PY),
			**config,
		}
		self.write(".assets/config.json", json.dumps(config))
		return submit.load_config()

	def report(self, config) -> str:
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			submit.report_problems(config, submit.load_fingerprint(config))
		return out.getvalue()

	def test_an_old_or_damaged_kit_stops(self):
		self.write(".assets/config.json", json.dumps({"notebook_name": "x.ipynb"}))
		with self.assertRaisesRegex(submit.FrappeError, "download it again"):
			submit.load_config()
		self.kit()
		os.remove(".assets/fingerprint.py")
		with self.assertRaisesRegex(submit.FrappeError, "download it again"):
			submit.load_config()

	def test_a_changed_config_only_warns(self):
		self.kit()
		quiet = io.StringIO()
		with contextlib.redirect_stdout(quiet):
			submit.load_config()  # no config.sum: a kit from before it
		self.write(".assets/config.sum", submit.get_file_hash(".assets/config.json") + "\n")
		with contextlib.redirect_stdout(quiet):
			submit.load_config()
		self.assertNotIn("modified", quiet.getvalue())
		self.write(".assets/config.json", open(".assets/config.json").read() + " ")
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			submit.load_config()
		self.assertIn(".assets/config.json was modified", out.getvalue())

	def test_unsafe_paths_stop(self):
		with self.assertRaises(submit.FrappeError):
			self.kit(submission_files=["instructions.ipynb", "../x"])

	def test_the_unedited_check_ignores_a_run(self):
		config = self.kit()
		self.assertIn("looks unchanged", self.report(config))
		ran = json.loads(NOTEBOOK)
		ran["cells"][0].update(outputs=[{"text": "1"}], execution_count=4)
		self.write(self.instruction, json.dumps(ran))
		self.assertIn("looks unchanged", self.report(config))
		ran["cells"][0]["source"] = "x = 42"
		self.write(self.instruction, json.dumps(ran))
		self.assertNotIn("looks unchanged", self.report(config))

	def test_missing_files_are_reported_after_the_run(self):
		config = self.kit()

		def run_notebook(path):  # the notebook writes one of its outputs
			self.write("output/r.csv", "a\n")

		def make_pdf(nb, pdf):
			self.write(str(pdf), b"%PDF-1.4")

		with (
			patch.object(submit, "execute_notebook", run_notebook),
			patch.object(submit, "make_notebook_pdf", make_pdf),
		):
			submit.prepare_instruction_file(config)
		message = self.report(config)
		self.assertNotIn("output/r.csv", message)
		self.assertIn("output/plots/ is empty", message)
		archive = submit.pack_submission_archive(config, "s@example.com", submit.load_fingerprint(config))
		with tarfile.open(archive, "r:zst") as tar:
			names = set(tar.getnames())
			manifest = json.load(tar.extractfile(".assets/manifest.json"))
		self.assertEqual(
			names,
			{
				"instructions.ipynb",
				"instructions.pdf",
				"output/r.csv",
				".assets/config.json",
				".assets/manifest.json",
			},
		)
		self.assertEqual(
			manifest["files"]["instructions.ipynb"], kit_fingerprint.fingerprint("instructions.ipynb")
		)

	def test_only_listed_files_are_packed(self):
		config = self.kit()
		self.write("data/x.csv", "1")
		self.write("output/other.csv", "1")
		self.write("output/plots/a.png", b"p")
		self.write("output/plots/.ipynb_checkpoints/a.png", b"p")
		self.assertEqual(
			set(submit.packed_files(config)),
			{"instructions.ipynb", "output/plots/a.png", ".assets/config.json"},
		)

	def test_a_documents_pdf(self):
		config = self.kit("instructions.docx", b"PK not checked here")
		with self.assertRaisesRegex(submit.FrappeError, "Make a PDF of instructions.docx"):
			submit.prepare_instruction_file(config)
		self.write("instructions.pdf", b"not a pdf")
		with self.assertRaisesRegex(submit.FrappeError, "isn't a PDF"):
			submit.prepare_instruction_file(config)
		self.write("instructions.pdf", b"%PDF-1.7")
		os.utime("instructions.pdf", (time.time() - 100, time.time() - 100))
		with self.assertRaisesRegex(submit.FrappeError, "after making instructions.pdf"):
			submit.prepare_instruction_file(config)
		os.utime("instructions.pdf")
		submit.prepare_instruction_file(config)

	def test_a_notebooks_pdf_falls_back_to_latex_or_stops(self):
		self.kit()
		tried = []

		def nbconvert(cmd, **kwargs):
			tried.append(cmd[cmd.index("--to") + 1])
			if cmd[cmd.index("--to") + 1] == "pdf" and latex_works:
				self.write("instructions.pdf", b"%PDF-1.4")
				return subprocess.CompletedProcess(cmd, 0)
			return subprocess.CompletedProcess(cmd, 1)

		with (
			patch.object(submit.subprocess, "run", nbconvert),
			patch.object(submit, "ensure_chromium", return_value=True),
		):
			latex_works = True
			submit.make_notebook_pdf("instructions.ipynb", submit.pathlib.Path("instructions.pdf"))
			self.assertEqual(tried, ["webpdf", "pdf"])
			tried.clear()
			with patch.object(submit, "ensure_chromium", return_value=False):
				submit.make_notebook_pdf("instructions.ipynb", submit.pathlib.Path("instructions.pdf"))
			self.assertEqual(tried, ["pdf"])  # no Chromium: straight to LaTeX
			latex_works = False
			with self.assertRaisesRegex(submit.FrappeError, 'pip install "nbconvert\\[webpdf\\]"'):
				submit.make_notebook_pdf("instructions.ipynb", submit.pathlib.Path("instructions.pdf"))

	def test_missing_packages_install_in_one_pip_call(self):
		@contextlib.contextmanager
		def installed(present):
			with (
				patch.object(submit, "has_module", return_value=present),
				patch.object(submit, "has_playwright_min", return_value=present),
				patch.object(submit.importlib.util, "find_spec", return_value=present or None),
			):
				yield

		with (
			installed(False),
			patch.object(submit.subprocess, "check_call") as pip,
			contextlib.redirect_stdout(io.StringIO()),
		):
			submit.install_missing()
		pip.assert_called_once_with(
			[
				sys.executable,
				"-m",
				"pip",
				"install",
				"backports.zstd",
				"requests",
				"nbconvert[webpdf]",
				"playwright>=1.49,<2.0",
				"ipykernel",
			]
		)
		with installed(True), patch.object(submit.subprocess, "check_call") as pip:
			submit.install_missing()
		pip.assert_not_called()

	def test_no_playwright_falls_back_to_latex(self):
		with patch.dict(sys.modules, {"playwright.sync_api": None}):
			self.assertFalse(submit.ensure_chromium())

	def test_a_file_is_hashed_once_until_it_changes(self):
		self.write("data.bin", b"a" * 10)
		reads = []
		real_open = open

		def counting_open(path, mode="r", *args, **kwargs):
			if mode == "rb":
				reads.append(os.fspath(path))
			return real_open(path, mode, *args, **kwargs)

		with patch("builtins.open", counting_open):
			first = submit.get_file_hash("data.bin")
			self.assertEqual(submit.get_file_hash("data.bin"), first)
			self.assertEqual(reads.count("data.bin"), 1)
			self.write("data.bin", b"b" * 11)
			self.assertNotEqual(submit.get_file_hash("data.bin"), first)
		self.assertEqual(reads.count("data.bin"), 2)

	def test_the_saved_snapshot_matches_the_packed_files(self):
		config = self.kit()
		self.write("output/r.csv", "a\n")
		self.write("output/plots/a.png", b"p")
		with contextlib.redirect_stdout(io.StringIO()):
			submit.pack_submission_archive(config, "s@example.com", submit.load_fingerprint(config))
		with open(submit.STATE_FILE) as f:
			snapshot = json.load(f)["snapshot"]
		submit._hashes.clear()
		self.assertEqual(snapshot, submit.work_snapshot(config))

	def test_chromium_is_installed_only_when_it_wont_start(self):
		launched = []

		def playwright(starts):
			def launch():
				launched.append(starts)
				if not starts:
					raise RuntimeError("Executable doesn't exist")
				return unittest.mock.MagicMock()

			api = unittest.mock.MagicMock()
			api.sync_playwright.return_value.__enter__.return_value.chromium.launch = launch
			return patch.dict(sys.modules, {"playwright.sync_api": api})

		for starts in (True, False):
			with (
				playwright(starts),
				patch.object(submit.subprocess, "run") as install,
				contextlib.redirect_stdout(io.StringIO()),
			):
				self.assertTrue(submit.ensure_chromium())
			self.assertEqual(install.called, not starts)
		self.assertIn("--only-shell", install.call_args.args[0])
		self.assertEqual(launched, [True, False])

	def test_the_notebook_runs_with_this_python_and_missing_imports_are_named(self):
		self.assertEqual(submit.nbconvert(), [sys.executable, "-m", "nbconvert"])
		ran = json.loads(NOTEBOOK)
		error = {"output_type": "error", "ename": "ModuleNotFoundError", "evalue": "No module named 'pandas'"}
		ran["cells"] = [{"cell_type": "code", "source": "import pandas", "outputs": [error]}] * 2
		self.write("ran.ipynb", json.dumps(ran))
		self.assertEqual(submit.missing_imports("ran.ipynb"), ["pandas"])
		self.assertEqual(submit.missing_imports("absent.ipynb"), [])


class TestUpload(unittest.TestCase):
	def test_every_step_reports_the_batch_the_kit_was_downloaded_for(self):
		with tempfile.NamedTemporaryFile() as archive:
			archive.write(b"work")
			archive.flush()
			digest = submit.get_file_hash(archive.name)
			for config, batch in (({"batch": "b-1"}, "b-1"), ({}, "")):
				site = Mock()
				site.call.side_effect = lambda method, **_kwargs: (
					{"ticket": "t", "unchanged": False, "sha256": digest, "file_url": "/private/files/w"}
				)
				with self.subTest(batch=batch), contextlib.redirect_stdout(io.StringIO()):
					with patch.object(submit, "TICKET_FILE", os.devnull):
						submit.upload_submission(site, {"lms_assignment": "a-1", **config}, archive.name)
				sent = {
					call.args[0].rsplit(".", 1)[1]: call.kwargs.get("batch")
					for call in site.call.call_args_list[:3]
				}
				self.assertEqual(
					sent, dict.fromkeys(("commit_archive", "upload_compressed_file", "attach_archive"), batch)
				)


class TestContributionCsv(unittest.TestCase):
	"""Group work: submit.py checks contribution.csv before anything is packed."""

	def setUp(self):
		self.folder = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.folder)
		previous = os.getcwd()
		os.chdir(self.folder)
		self.addCleanup(os.chdir, previous)
		self.write("roll_number,name,contribution\n101,Sam,\n102,Sia,\n")
		self.config = {
			"lms_assignment": "group-kit",
			"contribution_file": "contribution.csv",
			"contribution_digest": submit.get_file_hash("contribution.csv"),
			"group_members": ["101", "102"],
			"group_member_names": {"101": "Sam", "102": "Sia"},
		}

	def write(self, text):
		with open("contribution.csv", "w") as f:
			f.write(text)

	def check(self, rows=None):
		site = Mock()
		site.call.return_value = {"rows": rows, "submitted_by": "Sia", "submitted_on": "3 Dec"}
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			submit.check_contributions(site, self.config)
		return out.getvalue()

	def test_an_unfilled_file_stops_the_first_submission(self):
		with self.assertRaisesRegex(submit.FrappeError, "Fill in contribution.csv"):
			self.check()
		self.write("roll_number,name,contribution\n101,Sam,Code\n102,Sia,\n")
		with self.assertRaisesRegex(
			submit.FrappeError, r"No contribution yet in contribution.csv for: Sia \(102\)"
		):
			self.check()

	def test_a_missing_member_or_changed_members_stop(self):
		self.write("roll_number,name,contribution\n101,Sam,Code\n")
		with self.assertRaisesRegex(submit.FrappeError, r"contribution.csv has no line for: Sia \(102\)"):
			self.check()
		self.write("roll_number,name,contribution\n101,Sam,Code\n102,Sia,Tests\n103,Raj,Docs\n")
		with self.assertRaisesRegex(submit.FrappeError, "Don't add, remove or change members"):
			self.check()

	def test_a_filled_file_goes_and_an_unchanged_one_is_said_so(self):
		self.write("roll_number,name,contribution\r\n101,Sam,Code\r\n102,Sia,Tests\r\n")
		self.assertIn("contributions for 2 members", self.check())
		same = [["101", "Sam", "Code"], ["102", "Sia", "Tests"]]
		self.assertIn("hasn't changed", self.check(same))
		self.assertIn(
			"replaces the one Sia submitted", self.check([["101", "Sam", "x"], ["102", "Sia", "y"]])
		)
