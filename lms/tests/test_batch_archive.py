import base64
import os
import tarfile
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms import batch_archive
from lms.lms.archive_pages import fence, table
from lms.lms.batch_archive import (
	archive_path,
	batch_files,
	build_archive,
	delete_expired_archives,
	download_archive,
	get_archive,
	write_batch_archive,
)
from lms.lms.batch_record import get_record_sheets
from lms.lms.group_work.roster import save_groups
from lms.lms.submission_archive import LINK_FROM, uncompress, write_archive
from lms.tests.test_batch_assessment import ASSIGNMENT
from lms.tests.test_frozen_batch import SUBMISSION, FrozenBatchCase
from lms.tests.test_kit_mixed_grading import rubric

GRADING = "LMS Batch Grading"
WORKBOOK = base64.b64encode(b"PK workbook").decode()


class TestBatchArchive(FrozenBatchCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("User", self.student, "roll_number", "21/CS/42")
		self.freeze()

	def build(self, fmt="zip"):
		frappe.set_user(self.instructor)
		write_batch_archive(self.batch, fmt, WORKBOOK)
		name = frappe.db.get_value(GRADING, self.batch, "archive")
		if name:
			self.addCleanup(lambda: os.path.exists(archive_path(name)) and os.remove(archive_path(name)))
		return name and archive_path(name)

	def test_only_a_frozen_batchs_editors_build_and_download_it(self):
		self.build()
		for user in (self.student, self.ta):
			frappe.set_user(user)
			for fn, *args in (
				(build_archive, "zip", WORKBOOK),
				(download_archive,),
				(get_archive,),
				(get_record_sheets,),
			):
				with self.subTest(fn.__name__, user=user), self.assertRaises(frappe.PermissionError):
					fn(self.batch, *args)
		frappe.set_user("Administrator")
		with patch.object(frappe, "enqueue") as enqueue:
			build_archive(self.batch, "zst", WORKBOOK)
			self.assertEqual(enqueue.call_args.kwargs["fmt"], "zst")
			with patch.object(batch_archive, "is_job_enqueued", return_value=True):
				self.assertRaisesRegex(
					frappe.ValidationError, "being built", build_archive, self.batch, "zip", WORKBOOK
				)
			running = self.batch_of(self.student)
			self.assertRaisesRegex(
				frappe.ValidationError, "Freeze the batch", build_archive, running, "zip", WORKBOOK
			)

	def test_whoever_built_it_is_emailed_the_link(self):
		with patch.object(frappe, "sendmail") as sendmail:
			self.build()
		mail = sendmail.call_args.kwargs
		self.assertEqual(mail["recipients"], frappe.db.get_value("User", self.instructor, "email"))
		self.assertIn("24 hours", mail["subject"])
		body = frappe.render_template("lms/templates/emails/batch_archive_ready.html", mail["args"])
		self.assertIn("batch_archive.download_archive?batch=", body)
		self.assertTrue(
			frappe.db.exists("Notification Log", {"for_user": self.instructor, "document_name": self.batch})
		)

	def test_it_is_kept_24_hours_and_a_new_one_replaces_it(self):
		old, path = self.build(), self.build("zst")
		self.assertFalse(os.path.exists(old))
		self.assertTrue(get_archive(self.batch)["ready"])
		frappe.local.request = SimpleNamespace(headers={"X-Use-X-Accel-Redirect": "1"})
		self.addCleanup(delattr, frappe.local, "request")
		sent = download_archive(self.batch).headers
		self.assertIn(f"batch_archives/{os.path.basename(path)}", sent["X-Accel-Redirect"])
		self.assertIn("_frozen.tar.zst", sent["Content-Disposition"])
		delete_expired_archives()
		self.assertTrue(os.path.exists(path))
		frappe.db.set_value(
			GRADING, self.batch, "archive_expires_on", add_to_date(now_datetime(), minutes=-1)
		)
		self.assertFalse(get_archive(self.batch)["ready"])
		self.assertRaises(frappe.DoesNotExistError, download_archive, self.batch)
		old_time = time.time() - 25 * 3600
		os.utime(path, (old_time, old_time))
		delete_expired_archives()
		self.assertFalse(os.path.exists(path))

	def test_a_failed_build_says_why_and_leaves_no_file(self):
		folder = os.path.dirname(archive_path("x"))
		before = set(os.listdir(folder)) if os.path.isdir(folder) else set()
		with (
			patch.object(frappe.db, "rollback"),
			patch.object(batch_archive, "assessments_of", side_effect=RuntimeError("boom")),
		):
			self.build()
		answer = get_archive(self.batch)
		self.assertEqual((answer["ready"], answer["error"]), (False, "boom"))
		self.assertEqual(set(os.listdir(folder)), before)

	def test_deleting_the_batch_deletes_it(self):
		path = self.build()
		frappe.delete_doc("LMS Batch", self.batch)
		self.assertFalse(os.path.exists(path))


class TestArchiveContents(FrozenBatchCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("User", self.student, "roll_number", "21/CS/42")
		frappe.db.set_value("User", self.other_student, "roll_number", "21/CS/43")

	def files(self):
		"""Without the archive's top folder."""
		files = {name.split("/", 1)[1]: content for name, content in batch_files(self.batch, b"PK workbook")}
		self.assertEqual(files.pop(f"{batch_archive.file_part(self.batch)}.xlsx"), b"PK workbook")
		return files

	def add_to_batch(self, doctype, name):
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.append("assessment", {"assessment_type": doctype, "assessment_name": name})
		batch.save()

	def stored(self, name, content):
		file = frappe.get_doc(
			{"doctype": "File", "file_name": name, "content": content, "is_private": 1}
		).insert()
		self.addCleanup(file.delete_file_from_filesystem)
		return file.file_url

	def test_an_assignments_folder(self):
		scores = [
			{"criterion_question": "Depth", "level_label": "deep", "marks": 8, "comment": "Good | sharp"}
		]
		frappe.db.set_value(
			ASSIGNMENT,
			self.assignment,
			{
				"question": "<p>Write about rivers.</p>",
				"use_rubric": 1,
				"rubric": frappe.as_json(rubric(("depth", [("thin", 0), ("deep", 10)]))),
				"reference_files": frappe.as_json(
					[
						{"file_url": self.stored("data.csv", b"x,y\n"), "file_name": "data.csv"},
						{"file_url": "/private/files/gone.csv", "file_name": "gone.csv"},
					]
				),
			},
		)
		self.grade()
		frappe.db.set_value(
			SUBMISSION,
			self.submission,
			{
				"answer": "<p>My answer</p>",
				"comments": "<p>Well done</p>",
				"rubric_scores": frappe.as_json(scores),
				"max_marks": 10,
			},
		)
		files = self.files()
		title = frappe.db.get_value(ASSIGNMENT, self.assignment, "title")
		folder = {name.removeprefix(f"{title}/"): text for name, text in files.items() if title in name}
		base = f"21-CS-42_{self.assignment}"
		self.assertTrue(folder[f"{base}.pdf"].startswith(b"%PDF"))
		self.assertIn(b"My answer", folder[f"{base}.md"])
		self.assertIn(b"Write about rivers.", folder["instruction/instruction.md"])
		self.assertIn(b"| deep | 10 | deep |", folder["instruction/rubric.md"])
		self.assertEqual(folder["instruction/reference/data.csv"], b"x,y\n")
		self.assertIn(b"gone.csv", files["_errors.txt"])
		evaluation = folder[f"evaluation/21-CS-42_{self.submission}.md"].decode()
		for text in ("- Status: Pass", "- Marks: 8", "| Depth | deep | 8 | Good \\| sharp |", "Well done"):
			self.assertIn(text, evaluation)
		self.assertNotIn(self.student, str(files))

	def test_an_assignment_kits_folder_has_both_kits(self):
		kits = {"kit_source": self.stored("b.tar.gz", b"base"), "test_kit": self.stored("t.zip", b"tests")}
		doc = frappe.get_doc(ASSIGNMENT, self.assignment).update({"type": "Assignment Kit", **kits})
		files = dict(batch_archive.assignment_given(doc, self.batch, []))
		self.assertEqual((files["base_kit.tar.gz"], files["test_kit.zip"]), (b"base", b"tests"))

	def test_group_work_has_its_groups_and_each_members_marks(self):
		self._create_batch_enrollment(self.other_student, self.batch)
		frappe.db.set_value(
			ASSIGNMENT, self.assignment, {"group_work": 1, "max_group_marks": 6, "max_individual_marks": 4}
		)
		rows = [
			["roll_number", "name", "group", "captain"],
			["21/CS/42", "", "A", "yes"],
			["21/CS/43", "", "A", ""],
		]
		save_groups(self.batch, self.assignment, rows)
		group = frappe.get_doc("LMS Assignment Group", {"batch": self.batch})
		frappe.db.set_value(group.doctype, group.name, {"group_marks": 5, "group_comments": "<p>Neat</p>"})
		own = next(row for row in group.members if row.member == self.student)
		frappe.db.set_value(own.doctype, own.name, {"individual_marks": 3, "contribution": "The maps"})
		frappe.db.set_value(SUBMISSION, self.submission, "assignment_group", group.name)
		files = {name.split("/", 1)[1]: text.decode(errors="ignore") for name, text in self.files().items()}
		self.assertIn("21/CS/42", files["instruction/groups.csv"])
		evaluation = files[f"evaluation/21-CS-42_{self.submission}.md"]
		for text in ("- Group: A", "- Group marks: 5", "- Individual marks: 3", "The maps", "Neat"):
			self.assertIn(text, evaluation)

	def test_a_quizs_folder_has_every_attempt(self):
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {self.batch}")
		self.add_to_batch("LMS Quiz", quiz.name)
		for score in (0, 5):
			attempt = {"quiz": quiz.name, "member": self.student, "batch": self.batch}
			result = {
				"question": "Utility <b>Question</b>?",
				"question_type": "Choices",
				"answer": "2 ```` # not a heading",
				"is_correct": score > 0,
				"marks": score,
				"marks_out_of": 5,
			}
			doc = frappe.get_doc(
				{
					"doctype": "LMS Quiz Submission",
					**attempt,
					"score": score,
					"score_out_of": 5,
					"percentage": score * 20,
					"passing_percentage": 50,
				}
			)
			doc.append("result", result)
			doc.flags.ignore_validate = True
			doc.insert()
		files = {name: text.decode() for name, text in self.files().items() if quiz.title in name}
		base = f"21-CS-42_{quiz.name}_attempt"
		answers, marked = files[f"{quiz.title}/{base}-2.md"], files[f"{quiz.title}/evaluation/{base}-2.md"]
		self.assertIn("`````text\n2 ```` # not a heading\n`````", answers)
		self.assertNotIn("Correct", answers)
		self.assertIn("5 / 5, Correct", marked)
		self.assertIn("0 / 5, Incorrect", files[f"{quiz.title}/evaluation/{base}-1.md"])
		self.assertIn("- [x] Option 1", files[f"{quiz.title}/instruction/instruction.md"])

	def test_an_exercises_folder_has_the_code_as_it_ran(self):
		exercise = self._create_programming_exercise(f"Exercise {self.batch}")
		self.add_to_batch("LMS Programming Exercise", exercise.name)
		doc = frappe.get_doc(
			{
				"doctype": "LMS Programming Exercise Submission",
				"exercise": exercise.name,
				"member": self.student,
				"batch": self.batch,
				"code": "print(3)",
				"status": "Passed",
			}
		)
		doc.append("test_cases", {"input": "2", "expected_output": "3", "output": "3", "status": "Passed"})
		doc.name = frappe.generate_hash(length=10)
		doc.db_insert()
		for row in doc.test_cases:
			row.parent, row.name = doc.name, frappe.generate_hash(length=10)
			row.db_insert()
		files = {name.split("/", 1)[-1]: text.decode(errors="ignore") for name, text in self.files().items()}
		code = files[f"21-CS-42_{doc.name}.py"]
		self.assertTrue(code.endswith("print(3)") and code != "print(3)")
		self.assertIn("Test case 1, Passed", files[f"evaluation/21-CS-42_{doc.name}.md"])

	def test_assessments_of_one_title_get_folders_of_their_own(self):
		title = "Week 1-2"
		frappe.db.set_value(ASSIGNMENT, self.assignment, "title", title)
		quiz = self._create_quiz(self._create_quiz_questions(), "Week 1/2")
		self.add_to_batch("LMS Quiz", quiz.name)
		self.assertEqual({name.split("/")[0] for name in self.files()}, {title, f"{title}_{quiz.name}"})

	def test_the_record_sheets(self):
		frappe.set_user(self.instructor)
		sheets = {sheet["name"]: sheet["rows"] for sheet in get_record_sheets(self.batch)}
		self.assertEqual([row[0] for row in sheets["People"]], ["Role", "Learner", "TA"])
		self.assertEqual(sheets["Enrollment"][1][1], "21/CS/42")
		self.assertEqual(sheets["Classes"][1][0], "Class 1")
		self.assertEqual(sheets["Attendance"][1][-3:], ["A", 0, 1])
		self.assertIn("Analytics Summary", sheets)


class TestWriteArchive(FrozenBatchCase):
	def test_a_large_repeated_file_is_kept_once(self):
		data = os.urandom(LINK_FROM)
		files = [("r/a.bin", data), ("r/b.bin", data), ("r/1", b"x"), ("r/2", b"x")]
		with tempfile.TemporaryDirectory() as folder:
			for fmt, name in (("zip", "a.zip"), ("zst", "a.tar.zst")):
				path = os.path.join(folder, name)
				write_archive(path, iter(files), fmt)
				self.assertLess(os.path.getsize(path), 1.5 * LINK_FROM)
				if fmt == "zip":
					with open(path, "rb") as f:
						found = dict(uncompress(f.read(), name))
					self.assertEqual(found.pop("_duplicates.txt"), b"r/b.bin = r/a.bin")
					self.assertEqual(found, dict(files[:1] + files[2:]))
				else:
					with tarfile.open(path, "r:zst") as archive:
						archive.extractall(folder, filter="data")
					with open(os.path.join(folder, "r/b.bin"), "rb") as f:
						self.assertEqual(f.read(), data)

	def test_text_cannot_break_a_page(self):
		self.assertTrue(fence("a ```` b").startswith("`````text\n"))
		self.assertEqual(table(["A"], [["x|y\nz"]]), "| A |\n|---|\n| x\\|y z |")
