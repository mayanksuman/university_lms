import hashlib
import io
import json
import os
import re
import zipfile
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from frappe.utils import add_days, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms.archive_review import unpack
from lms.lms.assignment_kit import grading, kit, review
from lms.lms.roles import Role
from lms.lms.submission_archive import compress
from lms.tests.batch_assessment_helpers import batch_with, set_batch_assessment
from lms.tests.test_helpers import BaseTestUtils
from lms.tests.test_kit_fingerprint import docx


def notebook(*sources, outputs=None) -> bytes:
	cells = [
		{"cell_type": "code", "source": s, "outputs": outputs or [], "execution_count": None, "metadata": {}}
		for s in sources
	]
	return json.dumps({"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": cells}).encode()


def zipped(files: dict) -> bytes:
	out = io.BytesIO()
	with zipfile.ZipFile(out, "w") as zf:
		for path, data in files.items():
			zf.writestr(path, data)
	return out.getvalue()


BASE = {
	"task/instructions.ipynb": notebook("# write your answer\n"),
	"task/data/x.csv": b"a,b\n1,2\n",
	"task/environment.yml": b"name: course\nprefix: /elsewhere\nchannels: [conda-forge]\ndependencies:\n  - python=3.12\n  - pandas\n  - pip: [tqdm]\n",
	"task/notes.txt": b"",
}
TESTS = {"tests/test_task.py": b"def test_x(nb):\n    assert nb.x == 1\n", "tests/data/h.csv": b"x\n"}


def unwrapped(files: dict) -> list:
	"""An archive's files as read_archive gives them, its top folder dropped."""
	return [(path.split("/", 1)[1], data) for path, data in files.items()]


def stored(name: str, content: bytes, owner: str = "Administrator") -> str:
	# nosemgrep: lms-unjustified-ignore-permissions - a test fixture standing in for an upload
	file = frappe.get_doc({"doctype": "File", "file_name": name, "is_private": 1, "content": content}).insert(
		ignore_permissions=True
	)
	if owner != "Administrator":
		frappe.db.set_value("File", file.name, "owner", owner)
	return file.file_url


def kit_zip(assignment: str) -> dict:
	return kit._zip_files(frappe.get_doc("File", {"file_url": assignment.kit}).get_content())


class KitCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("kit.student@example.com", "Kit", "Student", [])
		cls.other = cls._create_user("kit.other@example.com", "Kit", "Other", [])
		cls.evaluator = cls._create_user("kit.ta@example.com", "Kit", "Ta", [Role.EVALUATOR])
		cls.instructor = cls._create_user(
			"kit.instructor@example.com", "Kit", "Teacher", [Role.INSTRUCTOR, Role.EVALUATOR]
		)
		cls.outsider = cls._create_user("kit.out@example.com", "Kit", "Out", [])
		cls.course = cls._create_course(title="Assignment Kit Course", instructor=cls.instructor.name)
		for user in (cls.student, cls.other):
			cls._create_enrollment(user.name, cls.course.name)

	def new_kit(self, base=None, extra=None, **values):
		doc = frappe.get_doc(
			{
				"doctype": "LMS Assignment",
				"title": f"Kit {frappe.generate_hash(length=6)}",
				"question": "Do the task.",
				"type": "Assignment Kit",
				"grade_assignment": 1,
				"max_marks": 10,
				"enable_scheduling": 1,
				"schedule_start": add_days(now_datetime(), -2),
				"schedule_end": add_days(now_datetime(), 1),
				"authors": [{"author": self.instructor.name}],
				"kit_source": stored("base.zip", zipped(BASE if base is None else base)),
				"additional_submission_files": json.dumps(
					extra
					if extra is not None
					else [
						{"path": "output/results.csv", "expected_to_match": False},
						{"path": "output/plots/", "expected_to_match": True},
					]
				),
				**values,
			}
		).insert()
		self._place_in_lesson(self.course.name, "LMS Assignment", doc.name)
		return doc

	def submit(self, assignment, member, files: dict):
		"""A submission as submit.py would pack it, attached as staff."""
		url = stored("work.tar.zst", compress(sorted(files.items()), "zst"))
		doc = frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": assignment.name,
				"member": member,
				"assignment_attachment": url,
			}
		)
		doc.flags.attached_by_submit_py = True
		doc.insert(ignore_permissions=True)
		frappe.db.set_value("LMS Assignment Submission", doc.name, "owner", member)  # as submit.py's would be
		return doc

	def with_manifest(self, files: dict) -> dict:
		with patch("lms.lms.kit_fingerprint.open", create=True):
			pass
		prints = kit.fingerprints(list(files.items()))
		return {**files, ".assets/manifest.json": json.dumps({"version": 2, "files": prints}).encode()}


class TestKitBuild(KitCase):
	def test_paths_sharing_a_folder_add_it_once(self):
		doc = self.new_kit(extra=[{"path": "output/a.csv"}, {"path": "output/b.txt"}])
		with zipfile.ZipFile(io.BytesIO(frappe.get_doc("File", {"file_url": doc.kit}).get_content())) as zf:
			self.assertEqual(zf.namelist().count(f"{doc.name}/output/"), 1)

	def test_the_kit_holds_the_base_kit_and_what_the_server_adds(self):
		doc = self.new_kit()
		files = kit_zip(doc)
		with zipfile.ZipFile(io.BytesIO(frappe.get_doc("File", {"file_url": doc.kit}).get_content())) as zf:
			names = zf.namelist()
		self.assertIn(f"{doc.name}/output/plots/", names)
		self.assertIn(f"{doc.name}/output/", names)
		self.assertEqual(files["data/x.csv"], BASE["task/data/x.csv"])
		with open(kit.FINGERPRINT_PY, "rb") as f:
			self.assertEqual(files[".assets/fingerprint.py"], f.read())
		with open(kit.SUBMIT_PY, "rb") as f:
			self.assertEqual(files["submit.py"], f.read())
		config = json.loads(files[kit.CONFIG])
		self.assertEqual(config["version"], 2)
		self.assertEqual(
			files[kit.CONFIG_SUM].decode().strip(), hashlib.sha256(files[kit.CONFIG]).hexdigest()
		)
		self.assertEqual(config["lms_assignment"], doc.name)
		self.assertEqual(doc.kit_instruction_file, "instructions.ipynb")  # the only choice: preselected
		self.assertEqual(
			config["submission_files"],
			["instructions.ipynb", "instructions.pdf", "output/results.csv", "output/plots/"],
		)
		self.assertTrue(config["base_files"]["instructions.ipynb"].startswith("ipynb1:"))
		self.assertTrue(config["base_files"]["data/x.csv"].startswith("sha256:"))
		self.assertEqual(config["submit_py"], kit.sha256_file(kit.SUBMIT_PY))
		self.assertEqual(config["fingerprint_py"], kit.sha256_file(kit.FINGERPRINT_PY))
		self.assertEqual(kit.server_config(doc.name), config)

	def test_base_kit_refusals(self):
		cases = {
			"submit.py": {**BASE, "task/submit.py": b""},
			".assets": {**BASE, "task/.assets/config.json": b"{}"},
			"tests": {**BASE, "task/tests/test_x.py": b""},
			"student's PDF name": {**BASE, "task/instructions.pdf": b"%PDF-"},
			"no instruction file": {"task/data/x.csv": b"1"},
		}
		for case, base in cases.items():
			with self.subTest(case=case), self.assertRaises(frappe.ValidationError):
				self.new_kit(base=base)

	def test_instruction_files_are_checked_by_content(self):
		files = [
			("a.ipynb", notebook("x")),
			("renamed.ipynb", b"%PDF-1"),
			("nocells.ipynb", b'{"nbformat": 4}'),
			("deep/b.ipynb", notebook("x")),
			("old.doc", b"\xd0\xcf\x11\xe0"),
		]
		self.assertEqual(kit.instruction_choices(files), ["a.ipynb"])
		self.assertEqual(
			kit.answer_like([("solution.ipynb", b""), ("data/answer_key.csv", b""), ("x", b"")]),
			["solution.ipynb", "data/answer_key.csv"],
		)

	def test_submission_paths(self):
		for path in (
			"../x",
			".hidden",
			"out/.x",
			"tests/a.py",
			"submit.py",
			"instructions.pdf",
			"instructions.ipynb",
			"a//b",
			"x.",
		):
			with self.subTest(path=path), self.assertRaises(frappe.ValidationError):
				kit.check_paths([path], "instructions.ipynb")
		for paths in (["out/", "out/a.csv"], ["out/", "out/"], ["a.csv", "a.csv"]):
			with self.subTest(paths=paths), self.assertRaises(frappe.ValidationError):
				kit.check_paths(paths, "instructions.ipynb")
		kit.check_paths(["output/results.csv", "output/plots/", "report.pdf"], "instructions.ipynb")

	def test_changing_the_instruction_file_leaves_no_stale_entry(self):
		base = {**BASE, "task/other.ipynb": notebook("y")}
		doc = self.new_kit(base=base, extra=[], kit_instruction_file="instructions.ipynb")
		doc.kit_instruction_file = "other.ipynb"
		doc.save()
		self.assertEqual(kit.server_config(doc.name)["submission_files"], ["other.ipynb", "other.pdf"])
		doc.additional_submission_files = json.dumps([{"path": "other.pdf"}])
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_the_bare_name_rule_agrees_with_submit_py(self):
		with open(kit.SUBMIT_PY) as f:
			pattern = re.search(r'BARE_NAME = re\.compile\(r"(.+)"\)', f.read()).group(1)
		self.assertEqual(pattern, kit.BARE_NAME.pattern)

	def test_a_deadline_is_required(self):
		with self.assertRaisesRegex(frappe.ValidationError, "deadline"):
			self.new_kit(schedule_end=None)

	def test_a_batch_window_for_a_kit_needs_a_close(self):
		doc = self.new_kit()
		batch = batch_with(doc.name, [], "Kit Window Batch", self.instructor.name)
		row = frappe.get_doc("LMS Batch Assessment Setting", set_batch_assessment(batch, doc.name))
		row.schedule_start, row.schedule_end = now_datetime(), None
		with self.assertRaisesRegex(frappe.ValidationError, "close"):
			row.save()

	def test_a_plain_http_site_url_is_refused(self):
		with patch("lms.lms.assignment_kit.kit.get_url", return_value="http://lms.example.org"):
			with self.assertRaisesRegex(frappe.ValidationError, "https"):
				self.new_kit()

	def test_the_kit_locks_once_anyone_submits(self):
		doc = self.new_kit()
		self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x = 1")})
		doc.reload()
		doc.additional_submission_files = "[]"
		frappe.set_user(self.instructor.name)
		with self.assertRaisesRegex(frappe.ValidationError, "submitted already"):
			doc.save()

	def test_automatic_needs_marks_a_test_kit_and_limits_within_caps(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Max Marks"):
			self.new_kit(grading_method="Automatic", max_marks=0, test_kit=stored("t.zip", zipped(TESTS)))
		with self.assertRaisesRegex(frappe.ValidationError, "test kit"):
			self.new_kit(grading_method="Automatic")
		frappe.db.set_single_value("LMS Settings", "max_test_cpus", 2)
		with self.assertRaisesRegex(frappe.ValidationError, "cap"):
			self.new_kit(grading_method="Automatic", test_cpus=4, test_kit=stored("t.zip", zipped(TESTS)))

	def test_test_kit_refusals(self):
		kit.check_test_kit(list(TESTS.items()))
		for files in ({**TESTS, "data/x.csv": b""}, {"tests/data/h.csv": b""}, {"tests/sub/test_x.py": b""}):
			with self.subTest(files=list(files)), self.assertRaises(frappe.ValidationError):
				kit.check_test_kit(list(files.items()))

	def test_a_student_can_never_download_a_test_kit(self):
		url = stored("tests.zip", zipped(TESTS))
		self.new_kit(grading_method="Automatic", test_kit=url)
		file = frappe.get_doc("File", {"file_url": url})
		frappe.set_user(self.student.name)
		self.assertFalse(file.is_downloadable())
		frappe.set_user(self.instructor.name)
		self.assertTrue(file.is_downloadable())

	def test_the_kit_downloads_for_learners_with_access(self):
		doc = self.new_kit()
		frappe.set_user(self.student.name)
		kit.download_kit(doc.name)
		self.assertEqual(frappe.local.response.filename, f"{doc.name}.zip")
		# Neither a learner outside its course nor a TA of none of its batches.
		for user in (self.outsider.name, self.evaluator.name):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				kit.download_kit(doc.name)

	def test_the_kit_still_downloads_after_the_deadline(self):
		# Part of the brief, like an assignment's reference files.
		doc = self.new_kit()
		frappe.db.set_value("LMS Assignment", doc.name, "schedule_end", add_days(now_datetime(), -1))
		frappe.set_user(self.student.name)
		kit.download_kit(doc.name)
		self.assertEqual(frappe.local.response.filename, f"{doc.name}.zip")
		file = frappe.get_doc("File", {"file_url": doc.kit})
		self.assertFalse(file.is_downloadable())  # not by its URL: that copy names no batch

	def test_a_stale_kit_is_rebuilt_on_download(self):
		doc = self.new_kit()
		with (
			patch.object(kit, "is_stale", return_value=True),
			patch("frappe.enqueue") as enqueue,
			patch.object(kit, "get_url", return_value="http://site.localhost:8000"),
		):
			kit.download_kit(doc.name)
		enqueue.assert_called_once()
		self.assertEqual(
			kit._zip_files(frappe.local.response.filecontent)["submit.py"], open(kit.SUBMIT_PY, "rb").read()
		)
		job = enqueue.call_args
		with patch.object(kit, "get_url", return_value="http://site.localhost"):  # a job: no request, no port
			job.args[0](**{k: v for k, v in job.kwargs.items() if k not in ("deduplicate", "job_id")})
		stored = kit.stored_content(frappe.db.get_value("LMS Assignment", doc.name, "kit").split("?", 1)[0])
		config = json.loads(kit._zip_files(stored)[kit.CONFIG])
		self.assertEqual(config["lms_base_url"], "http://site.localhost:8000")  # the download's address

	def test_the_downloaded_kit_names_the_batch_it_is_for(self):
		doc = self.new_kit()
		batch = batch_with(doc.name, [self.student.name], "Kit Batch", self.instructor.name)
		named = {}
		for user in (self.student, self.other):  # the other one takes it through the course
			frappe.set_user(user.name)
			kit.download_kit(doc.name)
			content = frappe.local.response.filecontent
			files = kit._zip_files(content)
			self.assertEqual(
				files[kit.CONFIG_SUM].decode().strip(), hashlib.sha256(files[kit.CONFIG]).hexdigest()
			)
			with zipfile.ZipFile(io.BytesIO(content)) as zf:
				self.assertIn(f"{doc.name}/output/plots/", zf.namelist())
			named[user.name] = json.loads(files[kit.CONFIG]).get("batch")
		self.assertEqual(named, {self.student.name: batch, self.other.name: None})

	def test_a_learner_cant_set_the_file_outside_submit_py(self):
		doc = self.new_kit()
		frappe.set_user(self.student.name)
		submission = frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": doc.name,
				"member": self.student.name,
				"assignment_attachment": stored("x.zip", zipped({"a": b"1"}), owner=self.student.name),
			}
		)
		with self.assertRaisesRegex(frappe.ValidationError, "submit.py"):
			submission.insert(ignore_permissions=True)


class TestKitReview(KitCase):
	def test_incomplete_and_manifest_are_worked_out_on_unpack(self):
		doc = self.new_kit()
		work = {
			"instructions.ipynb": notebook("x = 1"),
			"instructions.pdf": b"%PDF-1.4",
			".assets/config.json": b"{}",
		}
		submission = self.submit(doc, self.student.name, self.with_manifest(work))
		unpack(submission)
		submission.reload()
		self.assertEqual(
			submission.submitted_incomplete, "output/results.csv was missing; output/plots/ was empty"
		)
		self.assertEqual(submission.manifest_issues, "")
		self.assertEqual(set(json.loads(submission.file_hashes)), set(work))

		tampered = self.with_manifest(work)
		tampered["instructions.pdf"] = b"%PDF-changed"
		tampered["extra.txt"] = b"x"
		del tampered[".assets/config.json"]
		other = self.submit(doc, self.other.name, tampered)
		unpack(other)
		issues = frappe.db.get_value("LMS Assignment Submission", other.name, "manifest_issues")
		self.assertIn("instructions.pdf differs from the manifest", issues)
		self.assertIn("extra.txt is in the archive but not in the manifest", issues)
		self.assertIn(".assets/config.json is in the manifest but not in the archive", issues)

	def test_a_missing_manifest_is_recorded(self):
		doc = self.new_kit()
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		unpack(submission)
		self.assertIn(
			"no readable manifest",
			frappe.db.get_value("LMS Assignment Submission", submission.name, "manifest_issues"),
		)

	def test_same_files(self):
		doc = self.new_kit()
		answer = notebook("x = 42")
		self.submit(
			doc,
			self.student.name,
			{
				"instructions.ipynb": answer,
				"output/plots/a.png": b"png",
				"output/results.csv": b"same",
				"moved.csv": BASE["task/data/x.csv"],
				"empty.txt": b"",
			},
		)
		self.submit(
			doc,
			self.other.name,
			{
				"instructions.ipynb": notebook("x = 42", outputs=[{"text": "ran later"}]),
				"output/plots/a.png": b"png",
				"output/results.csv": b"same",
				"moved.csv": BASE["task/data/x.csv"],
				"empty.txt": b"",
			},
		)
		frappe.set_user(self.instructor.name)
		report = review.get_same_files(doc.name)
		paths = {f["path"] for m in report["matches"] for f in m["files"]}
		self.assertEqual(paths, {"instructions.ipynb", "output/results.csv"})
		self.assertEqual({f["path"] for m in report["expected"] for f in m["files"]}, {"output/plots/a.png"})
		frappe.set_user(self.student.name)
		with self.assertRaises(frappe.PermissionError):
			review.get_same_files(doc.name)

	def test_same_files_are_the_readers_batches_only(self):
		from lms.lms.people import GRADER

		self._create_evaluator(self.instructor.name)
		doc = self.new_kit()
		for user in (self.student, self.other):
			batch = self._create_batch(
				self.course.name,
				instructor=self.instructor.name,
				title=f"Kit batch {user.last_name} {doc.name}",
				evaluator=self.instructor.name,
			)
			batch.reload()
			batch.append("assessment", {"assessment_type": "LMS Assignment", "assessment_name": doc.name})
			if user is self.student:  # the TA grades the student's batch only
				batch.append("people", {"member": self.evaluator.name, "role": GRADER})
			batch.flags.ignore_validate = True
			batch.save()
			self._create_batch_enrollment(user.name, batch.name)
		for user in (self.student, self.other):
			self.submit(
				doc, user.name, {"instructions.ipynb": notebook("x = 42"), "output/results.csv": b"same"}
			)
		frappe.set_user(self.instructor.name)
		self.assertTrue(review.get_same_files(doc.name)["matches"])  # both batches are theirs
		frappe.set_user(self.evaluator.name)
		self.assertEqual(review.get_same_files(doc.name)["matches"], [])  # the other batch's file isn't

	def test_an_unedited_instruction_file_is_no_copy(self):
		doc = self.new_kit()
		for user in (self.student, self.other):
			self.submit(
				doc, user.name, {"instructions.ipynb": notebook("# write your answer\n", outputs=[{"t": 1}])}
			)
		self.assertEqual(review.get_same_files(doc.name)["matches"], [])

	def test_a_student_reads_no_level_1_field(self):
		doc = self.new_kit()
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		frappe.db.set_value(
			"LMS Assignment Submission", submission.name, {"auto_score": 3, "file_hashes": "{}"}
		)
		frappe.set_user(self.student.name)
		seen = frappe.get_doc("LMS Assignment Submission", submission.name)
		seen.apply_fieldlevel_read_permissions()
		for field in ("auto_score", "auto_report", "auto_tests_hash", "file_hashes", "manifest_issues"):
			self.assertFalse(seen.get(field), field)


class TestAutomaticGrading(KitCase):
	def automatic(self, **values):
		doc = self.new_kit(
			grading_method="Automatic",
			test_kit=stored("tests.zip", zipped(TESTS)),
			schedule_end=now_datetime() - timedelta(hours=3),
			**values,
		)
		frappe.db.set_value("LMS Assignment", doc.name, {"test_image": "img", "test_image_status": "Ready"})
		return doc.reload() or doc

	def test_a_time_limit_can_be_part_of_a_minute(self):
		doc = self.automatic(test_timeout=0.5)
		self.assertEqual(doc.test_timeout, 0.5)
		self.assertEqual(grading.limits(doc)["timeout_minutes"], 0.5)
		doc.test_timeout = -0.5
		self.assertRaises(frappe.ValidationError, doc.save)

	def test_the_bundle_takes_listed_files_but_not_the_ones_the_notebook_makes(self):
		doc = self.automatic(
			extra=[
				{"path": "output/results.csv"},
				{"path": "output/plots/", "generated": True},
				{"path": "output/model.pkl", "generated": True},
			]
		)
		submission = self.submit(
			doc,
			self.student.name,
			{
				"instructions.ipynb": notebook("x = 1"),
				"output/results.csv": b"faked",
				"output/plots/a.png": b"p",
				"output/model.pkl": b"faked",
				"data/x.csv": b"changed",
				"notes.txt": b"edited",
				".assets/config.json": b'{"submission_files": ["data/x.csv"]}',
			},
		)
		with io.BytesIO(grading.run_bundle(doc, submission)) as raw:
			import tarfile

			with tarfile.open(fileobj=raw, mode="r:zst") as tar:
				files = {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}
		self.assertNotIn("submit.py", files)
		self.assertEqual(files["instructions.ipynb"], notebook("x = 1"))
		self.assertEqual(files["output/results.csv"], b"faked")  # listed, not made by the notebook
		self.assertNotIn("output/plots/a.png", files)  # the notebook's run makes these
		self.assertNotIn("output/model.pkl", files)
		self.assertEqual(files["notes.txt"], b"")  # not a submission file
		self.assertEqual(files["data/x.csv"], BASE["task/data/x.csv"])
		self.assertEqual(json.loads(files[".assets/config.json"])["lms_assignment"], doc.name)
		self.assertIn("tests/test_task.py", files)

	def test_runs_start_only_2_hours_after_the_deadline_and_once(self):
		doc = self.automatic()
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		frappe.db.set_value("LMS Assignment", doc.name, "schedule_end", now_datetime() - timedelta(hours=1))
		with (
			patch("frappe.enqueue") as enqueue,
			patch.object(grading, "_runner", return_value={"image": "img", "status": "Ready"}),
		):
			grading.start_due_runs()
			enqueue.assert_not_called()
			frappe.db.set_value(
				"LMS Assignment", doc.name, "schedule_end", now_datetime() - timedelta(hours=3)
			)
			grading.start_due_runs()
			grading.start_due_runs()
		self.assertEqual(enqueue.call_count, 1)
		self.assertEqual(
			frappe.db.get_value("LMS Assignment Submission", submission.name, "auto_status"), "Queued"
		)

	def run_result(self, submission, tests, stopped="", result=True):
		run = {"status": "finished", "stopped": stopped, "output": "tail"}
		if result:
			run["result"] = {"error": "", "tests": tests, "cell_errors": [], "skipped_shell": []}
		grading.apply_result(submission.name, run)
		return submission.reload() or submission

	def test_a_result_is_final_as_it_arrives(self):
		doc = self.automatic()
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		tests = [
			{"name": "a", "outcome": "passed", "weight": 3, "message": ""},
			{"name": "b", "outcome": "failed", "weight": 1, "message": "hidden 42"},
		]
		submission = self.run_result(submission, tests)
		self.assertEqual(submission.auto_score, 7.5)
		self.assertEqual(submission.obtained_marks, 7.5)
		self.assertEqual(submission.status, "Pass")
		self.assertEqual(submission.graded_by, "Automatic")
		self.assertFalse(submission.evaluator)
		frappe.set_user(self.student.name)
		shown = grading.get_test_results(submission.name)
		self.assertEqual(
			shown["tests"], [{"name": "a", "outcome": "passed"}, {"name": "b", "outcome": "failed"}]
		)
		self.assertNotIn("hidden 42", json.dumps(shown))
		with patch("lms.lms.assignment_kit.grading.is_held", return_value=True):
			self.assertIsNone(grading.get_test_results(submission.name))

	def test_a_person_can_override_and_keeps_marks_on_a_rerun(self):
		doc = self.automatic()
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		submission = self.run_result(submission, [{"name": "a", "outcome": "failed", "weight": 1}])
		frappe.set_user(self.instructor.name)
		from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import grade_submission

		with patch("lms.lms.grading_lock.grading_opens_on", return_value=None):
			grade_submission(submission.name, "Pass", obtained_marks=8)
		frappe.set_user("Administrator")
		submission.reload()
		self.assertEqual((submission.graded_by, submission.evaluator), ("Person", self.instructor.name))
		submission = self.run_result(submission, [{"name": "a", "outcome": "passed", "weight": 1}])
		self.assertEqual((submission.obtained_marks, submission.auto_score), (8, 10))

	def test_limits_count_as_failures_and_no_result_is_an_error(self):
		doc = self.automatic()
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		submission = self.run_result(submission, [], stopped="timeout", result=False)
		self.assertEqual((submission.auto_status, submission.auto_score), ("Done", 0))
		self.assertEqual(json.loads(submission.auto_report)["stopped"], "Timed out")
		other = self.submit(doc, self.other.name, {"instructions.ipynb": notebook("x")})
		other = self.run_result(other, [], result=False)
		self.assertEqual((other.auto_status, other.status), ("Error", "Not Graded"))
		self.assertTrue(frappe.db.exists("Notification Log", {"document_name": other.name}))

	def test_runner_failures_retry_then_error(self):
		doc = self.automatic()
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		with (
			patch.object(grading, "_runner", side_effect=grading.RunnerError("down")) as call,
			patch.object(grading.time, "sleep"),
		):
			grading.start_run(submission.name)
		self.assertEqual(call.call_count, grading.ATTEMPTS)
		self.assertEqual(
			frappe.db.get_value("LMS Assignment Submission", submission.name, "auto_status"), "Error"
		)

	def test_a_started_run_records_its_tests_hash_and_a_change_makes_it_stale(self):
		doc = self.automatic()
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		with patch.object(grading, "_runner", return_value={"run": "r1"}):
			grading.start_run(submission.name)
		submission.reload()
		self.assertEqual((submission.auto_run, submission.auto_status), ("r1", "Queued"))
		self.assertFalse(review.get_kit_review(submission.name)["stale"])
		frappe.db.set_value("LMS Assignment", doc.name, "test_timeout", 7)
		self.assertTrue(review.get_kit_review(submission.name)["stale"])
		with patch("frappe.enqueue"):
			self.assertEqual(grading.rerun_tests(assignment=doc.name), 1)

	def test_the_environment_is_checked_and_cut_to_channels_and_dependencies(self):
		self.assertEqual(
			kit.environment_yml(unwrapped(BASE)),
			"channels:\n- conda-forge\ndependencies:\n- python=3.12\n- pandas\n- pip:\n  - tqdm\n",
		)
		self.assertEqual(kit.environment_yml([("notes.txt", b"")]), "")
		for bad in (b"dependencies: [", b"channels: [x]\n", b"dependencies:\n  - {conda: x}\n"):
			with self.subTest(bad=bad), self.assertRaises(frappe.ValidationError):
				kit.check_base_kit([("instructions.ipynb", notebook("")), ("environment.yml", bad)])

	def test_the_image_is_built_when_tests_are_first_due(self):
		doc = self.automatic()
		frappe.db.set_value("LMS Assignment", doc.name, {"test_image": None, "test_image_status": ""})
		self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		with (
			patch("frappe.enqueue") as enqueue,
			patch.object(
				grading, "_runner", return_value={"image": "lms-grader-1", "status": "Building"}
			) as runner,
		):
			grading.start_due_runs()
			enqueue.assert_not_called()  # not before the image is ready
			self.assertEqual(
				runner.call_args.kwargs["json"]["environment"], kit.environment_yml(unwrapped(BASE))
			)
			runner.return_value = {"image": "lms-grader-1", "status": "Ready", "log": ""}
			grading.poll_runner()
			grading.start_due_runs()
		self.assertEqual(frappe.db.get_value("LMS Assignment", doc.name, "test_image_status"), "Ready")
		self.assertEqual(enqueue.call_count, 1)

	def test_a_failed_image_fails_the_runs_and_a_rerun_builds_it_again(self):
		doc = self.automatic()
		frappe.db.set_value(
			"LMS Assignment", doc.name, {"test_image_status": "Failed", "test_image_log": "no such package"}
		)
		submission = self.submit(doc, self.student.name, {"instructions.ipynb": notebook("x")})
		grading.start_run(submission.name)
		submission.reload()
		self.assertEqual(submission.auto_status, "Error")
		self.assertIn("no such package", submission.auto_report)
		with (
			patch("frappe.enqueue"),
			patch.object(grading, "_runner", side_effect=grading.RunnerError("down")),
		):
			self.assertEqual(grading.rerun_tests(assignment=doc.name), 1)
		self.assertEqual(frappe.db.get_value("LMS Assignment", doc.name, "test_image_status"), "")

	def test_images_no_assignment_needs_are_removed(self):
		done, pending = self.automatic(), self.automatic()
		frappe.db.set_value("LMS Assignment", done.name, "test_image", "img-done")
		frappe.db.set_value("LMS Assignment", pending.name, "test_image", "img-pending")
		finished = self.submit(done, self.student.name, {"instructions.ipynb": notebook("x")})
		frappe.db.set_value("LMS Assignment Submission", finished.name, "auto_status", "Done")
		self.submit(pending, self.student.name, {"instructions.ipynb": notebook("x")})
		calls = []

		def runner(method, path, **kwargs):
			calls.append((method, path))
			return (
				{"images": ["img-done", "img-pending", "img-orphan"]}
				if method == "GET"
				else {"removed": True}
			)

		with patch.object(grading, "_runner", runner):
			grading.remove_unused_images()
		self.assertEqual(
			calls, [("GET", "/images"), ("DELETE", "/images/img-done"), ("DELETE", "/images/img-orphan")]
		)
		self.assertEqual(frappe.db.get_value("LMS Assignment", done.name, "test_image_status"), "")
		self.assertEqual(frappe.db.get_value("LMS Assignment", pending.name, "test_image"), "img-pending")

	def test_automatic_grading_needs_a_notebook(self):
		with self.assertRaisesRegex(frappe.ValidationError, "must be a .ipynb"):
			self.new_kit(
				base={"task/report.docx": docx("<w:p/>"), "task/data/x.csv": b"1"},
				grading_method="Automatic",
				test_kit=stored("tests.zip", zipped(TESTS)),
			)


class TestKitUploads(KitCase):
	"""upload_base_kit and upload_test_kit, through a request as the form sends it."""

	def setUp(self):
		super().setUp()
		previous = getattr(frappe.local, "request", None)
		self.addCleanup(lambda: setattr(frappe.local, "request", previous))
		self.doc = self.new_kit()

	def post(self, content: bytes, name: str = "kit.zip"):
		data = {"file": (io.BytesIO(content), name)}
		frappe.local.request = Request(EnvironBuilder(method="POST", data=data).get_environ())

	def forget(self, file_url: str) -> None:
		path = frappe.get_doc("File", {"file_url": file_url}).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))

	def test_the_base_kit_and_test_kit_are_read_back_for_the_form(self):
		self.post(zipped(BASE))
		base = kit.upload_base_kit(self.doc.name)
		self.forget(base["file_url"])
		self.assertEqual(base["choices"], ["instructions.ipynb"])
		self.assertIn({"path": "data/x.csv", "size": len(BASE["task/data/x.csv"])}, base["files"])
		self.post(zipped(TESTS), "tests.zip")
		tests = kit.upload_test_kit(self.doc.name)
		self.forget(tests["file_url"])
		self.assertIn("tests/test_task.py", [f["path"] for f in tests["files"]])

	def test_uploads_over_the_size_limit_stop_and_leave_no_file(self):
		before = frappe.db.count("File")
		for upload in (kit.upload_base_kit, kit.upload_test_kit):
			with self.subTest(upload=upload.__name__):
				self.post(zipped(BASE) + b"x" * 5000)
				with (
					patch("lms.lms.assignment_kit.upload.get_max_file_size", return_value=2048),
					self.assertRaises(MaxFileSizeReachedError),
				):
					upload(self.doc.name)
		self.assertEqual(frappe.db.count("File"), before)

	def test_a_kit_over_the_extraction_limits_is_refused_naming_the_limit(self):
		self.post(zipped(BASE))
		with (
			patch("lms.lms.submission_archive.get_max_extract_members", return_value=2),
			self.assertRaisesRegex(frappe.ValidationError, "more than 2 files"),
		):
			kit.upload_base_kit(self.doc.name)

	def test_only_staff_upload_a_kit(self):
		self.post(zipped(BASE))
		frappe.set_user(self.student.name)
		with self.assertRaises(frappe.PermissionError):
			kit.upload_base_kit(self.doc.name)
