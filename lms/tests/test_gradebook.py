# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import base64
import json
import os
import tarfile
import tempfile
import tracemalloc
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from lms.lms import batch_archive, gradebook
from lms.lms.submission_archive import ArchiveWriter
from lms.lms.test_helpers import BaseTestUtils

GRADES = [
	{"grade": "A", "grade_point": 10, "is_fail": 0, "min_marks": 80},
	{"grade": "B", "grade_point": 8, "is_fail": 0, "min_marks": 50},
	{"grade": "F", "grade_point": 0, "is_fail": 1, "min_marks": 0},
]


class GradebookTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			"gb.instructor@example.com", "Gina", "Teach", ["Course Creator"]
		).name
		cls.ta = cls._create_user("gb.ta@example.com", "Tara", "Assist", ["Batch Evaluator"]).name
		cls.student = cls._create_user("gb.student@example.com", "Sam", "Learner", ["LMS Student"]).name
		cls.student2 = cls._create_user("gb.student2@example.com", "Sia", "Learner", ["LMS Student"]).name
		cls.outsider = cls._create_user("gb.outsider@example.com", "Otto", "Side", ["LMS Student"]).name
		cls._require_no_moderators(cls.instructor, cls.ta, cls.student, cls.outsider)
		cls._create_evaluator(cls.ta)
		course = cls._create_course("Gradebook Course", instructor=cls.instructor)
		cls.batch = cls._create_batch(
			course.name, instructor=cls.instructor, title="Gradebook Batch", evaluator=cls.ta
		).name
		cls.assignment = cls._create_assignment("Gradebook Assignment")
		frappe.db.set_value("LMS Assignment", cls.assignment.name, "max_marks", 10)
		cls.questions = cls._create_quiz_questions()
		cls.quiz = cls._create_quiz(cls.questions, "Gradebook Quiz")
		cls.exercise = cls.programming_exercise = cls._create_programming_exercise("Gradebook Exercise")
		batch = frappe.get_doc("LMS Batch", cls.batch)
		if not batch.assessment:
			for doctype, name in (
				("LMS Assignment", cls.assignment.name),
				("LMS Quiz", cls.quiz.name),
				("LMS Programming Exercise", cls.exercise.name),
			):
				batch.append("assessment", {"assessment_type": doctype, "assessment_name": name})
			batch.save()
		cls.rows = {row.assessment_type: row.name for row in batch.assessment}
		for member in (cls.student, cls.student2):
			cls._create_batch_enrollment(member, cls.batch)
		frappe.db.commit()

	def call(self, user, method, **kwargs):
		frappe.set_user(user)
		try:
			return getattr(gradebook, method)(batch=self.batch, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def submit_assignment(self, member, status="Not Graded", marks=0):
		doc = frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": self.assignment.name,
				"member": member,
				"answer": "My answer",
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(doc.doctype, doc.name, {"status": status, "obtained_marks": marks})
		return doc

	def submit_quiz(self, member, marks=(5, 5, 0)):
		return frappe.get_doc(
			{
				"doctype": "LMS Quiz Submission",
				"quiz": self.quiz.name,
				"member": member,
				"passing_percentage": 70,
				"result": [
					{
						"question_name": row.question,
						"question": "<p>What is 1 + 1?</p>",
						"answer": "2 ```` # not a heading",
						"marks": mark,
						"marks_out_of": 5,
						"is_correct": int(mark > 0),
					}
					for row, mark in zip(self.quiz.questions, marks, strict=True)
				],
			}
		).insert(ignore_permissions=True)

	def marks(self, doctype):
		rows = self.call(self.instructor, "get_assessment_marks", row=self.rows[doctype])
		return {row["student"]: row for row in rows}

	def enrollment(self, member):
		return frappe.db.get_value("LMS Batch Enrollment", {"batch": self.batch, "member": member})


class TestRawMarks(GradebookTestCase):
	def test_assignment_states_and_a_real_zero(self):
		self.submit_assignment(self.student, "Not Graded")
		self.submit_assignment(self.student2, "Fail", 0)
		marks = self.marks("LMS Assignment")
		self.assertEqual(marks[self.enrollment(self.student)]["state"], "not_graded")
		self.assertIsNone(marks[self.enrollment(self.student)]["obtained"])
		self.assertEqual(marks[self.enrollment(self.student2)]["state"], "graded")
		self.assertEqual(marks[self.enrollment(self.student2)]["obtained"], 0)
		self.assertEqual(marks[self.enrollment(self.student2)]["maximum"], 10)
		self.assertEqual(
			set(marks[self.enrollment(self.student)]), {"student", "state", "obtained", "maximum", "passed"}
		)

	def test_marks_are_live(self):
		sub = self.submit_assignment(self.student, "Pass", 6)
		self.assertEqual(self.marks("LMS Assignment")[self.enrollment(self.student)]["obtained"], 6)
		frappe.db.set_value(sub.doctype, sub.name, "obtained_marks", 9)
		self.assertEqual(self.marks("LMS Assignment")[self.enrollment(self.student)]["obtained"], 9)

	def test_programming_blank_status_is_not_graded(self):
		doc = self._create_programming_exercise_submission(self.student)
		frappe.db.set_value(doc.doctype, doc.name, "status", "")
		marks = self.marks("LMS Programming Exercise")
		self.assertEqual(marks[self.enrollment(self.student)]["state"], "not_graded")
		self.assertEqual(marks[self.enrollment(self.student2)]["state"], "none")

	def test_quiz_unmarked_open_ended_is_not_graded(self):
		name = self.submit_quiz(self.student).name
		row = frappe.get_all("LMS Quiz Result", {"parent": name}, pluck="name", limit=1)[0]
		frappe.db.set_value("LMS Quiz Result", row, "question_type", "Open Ended")
		entry = self.marks("LMS Quiz")[self.enrollment(self.student)]
		self.assertEqual(entry["state"], "not_graded")
		self.assertIsNone(entry["obtained"])
		frappe.db.set_value("LMS Quiz Submission", name, "evaluated_on", frappe.utils.now_datetime())
		self.assertEqual(self.marks("LMS Quiz")[self.enrollment(self.student)]["state"], "graded")

	def test_my_marks_are_mine_only(self):
		self.submit_assignment(self.student2, "Pass", 7)
		mine = self.call(self.student, "get_my_marks")
		self.assertEqual(len(mine["marks"]), 3)
		self.assertEqual(mine["marks"][self.rows["LMS Assignment"]]["state"], "none")
		self.assertTrue(next(a for a in mine["assessments"] if a["type"] == "LMS Assignment")["in_play"])
		self.assertNotIn(self.student2, json.dumps(mine))
		self.assertNotIn("grades", mine)
		with self.assertRaises(frappe.PermissionError):
			self.call(self.outsider, "get_my_marks")

	def test_each_screen_opens_with_one_call(self):
		# The gradebook tab: its scale panel's grading comes with the setup.
		setup = self.call(self.instructor, "get_gradebook_setup")
		self.assertEqual(setup["grading"], self.call(self.instructor, "get_grading"))
		# The batch form's Grades section: the external assessments come with the grading.
		grading = self.call(self.instructor, "get_grading", external=1)
		self.assertEqual(grading.pop("external"), self.call(self.instructor, "get_external_assessments"))
		self.assertNotIn("external", self.call(self.instructor, "get_grading"))

	def test_instructors_read_and_everyone_else_is_refused(self):
		setup = self.call(self.instructor, "get_gradebook_setup")
		self.assertTrue(setup["is_instructor"])
		self.assertNotIn("grades", setup)
		self.assertNotIn(self.student, json.dumps(setup))  # keyed by enrollment, no emails
		# No Batch Evaluator sees the gradebook: not the batch's own TA, and not one
		# reaching this published batch by the role alone.
		role_only = self._create_user("gb.role-ta@example.com", "Rho", "Assist", ["Batch Evaluator"]).name
		for user in (self.ta, role_only, self.student, self.outsider):
			with self.assertRaises(frappe.PermissionError):
				self.call(user, "get_gradebook_setup")
			with self.assertRaises(frappe.PermissionError):
				self.call(user, "get_assessment_marks", row=self.rows["LMS Quiz"])
			with self.assertRaises(frappe.PermissionError):
				self.call(user, "get_external_assessments")


class TestGroups(GradebookTestCase):
	def save(self, groups, mapping=None, user=None):
		mapping = mapping or {self.rows["LMS Assignment"]: "Assignments", self.rows["LMS Quiz"]: "Quizzes"}
		return self.call(user or self.instructor, "save_grade_groups", groups=groups, mapping=mapping)

	def test_weights_must_total_100_or_nothing(self):
		with self.assertRaises(frappe.ValidationError):
			self.save([{"name": "Assignments", "weight": 50}, {"name": "Quizzes", "weight": 40}])
		self.save([{"name": "Assignments", "weight": 0}, {"name": "Quizzes", "weight": 0}])
		setup = self.save(
			[{"name": "Assignments", "weight": 60}, {"name": "Quizzes", "weight": 40, "best_of": 3}]
		)
		self.assertEqual(sum(g["weight"] for g in setup["groups"]), 100)
		self.assertEqual(next(a for a in setup["assessments"] if a["type"] == "LMS Quiz")["group"], "Quizzes")

	def test_bad_groups_are_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.save([{"name": "Quizzes", "weight": 50}, {"name": "quizzes", "weight": 50}])
		with self.assertRaises(frappe.ValidationError):
			self.save([{"name": "Quizzes", "weight": 100}], {self.rows["LMS Quiz"]: "Missing"})
		with self.assertRaises(frappe.ValidationError):
			self.save(
				[{"name": "Quizzes", "weight": 60}, {"name": "Empty", "weight": 40}],
				{self.rows["LMS Quiz"]: "Quizzes"},
			)

	def test_ta_cannot_save(self):
		with self.assertRaises(frappe.PermissionError):
			self.save([{"name": "Quizzes", "weight": 100}], {self.rows["LMS Quiz"]: "Quizzes"}, user=self.ta)


class TestGrading(GradebookTestCase):
	def save(self, grades, user=None, **kwargs):
		return self.call(user or self.instructor, "save_grading", grades=grades, **kwargs)

	def test_default_grades_until_saved(self):
		grading = self.call(self.instructor, "get_grading")
		self.assertFalse(grading["saved"])
		self.assertEqual(
			grading["grades"][-1], {"grade": "F", "grade_point": 0, "is_fail": True, "min_marks": 0}
		)

	def test_bad_grade_lists_are_refused(self):
		bad = [
			GRADES + [{"grade": "A", "grade_point": -1, "is_fail": 1}],  # duplicate
			[dict(GRADES[0]), dict(GRADES[0], grade="B"), GRADES[2]],  # points don't decrease
			[dict(g, is_fail=0) for g in GRADES],  # no fail grade
			[GRADES[0], dict(GRADES[1], is_fail=1), dict(GRADES[2], is_fail=0)],  # fail above pass
		]
		for grades in bad:
			with self.subTest(grades=grades), self.assertRaises(frappe.ValidationError):
				self.save(grades)
		for cutoffs in ([80, 90, 0], [80, 50, 10], [120, 50, 0]):
			grades = [dict(g, min_marks=c) for g, c in zip(GRADES, cutoffs, strict=True)]
			with self.subTest(cutoffs=cutoffs), self.assertRaises(frappe.ValidationError):
				self.save(grades, scale_method="Custom")
		with self.assertRaises(frappe.ValidationError):
			self.save(GRADES, finalize=1)  # no scale chosen

	def test_finalize_and_changing_the_list_reopens(self):
		grading = self.save(GRADES, scale_method="Custom", finalize=1)
		self.assertTrue(grading["finalized"])
		self.assertEqual(grading["finalized_by"], self.instructor)
		doc = frappe.get_doc("LMS Batch Grading", self.batch)
		doc.grades[1].grade = "B+"
		doc.save()
		self.assertFalse(doc.finalized)

	def test_only_instructors_see_grades(self):
		self.save(GRADES)
		for user in (self.ta, self.student, self.outsider):
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				self.call(user, "get_grading")
			with self.assertRaises(frappe.PermissionError):
				self.save(GRADES, user=user)
			self.assertFalse(
				frappe.has_permission("LMS Batch Grading", "read", doc=self.batch, user=user),
				f"{user} can read the grading record",
			)


class TestFreeze(GradebookTestCase):
	def ready(self):
		self.call(
			self.instructor,
			"save_grade_groups",
			groups=[{"name": "Work", "weight": 100}],
			mapping={self.rows["LMS Assignment"]: "Work"},
		)
		self.call(self.instructor, "save_grading", grades=GRADES, scale_method="Custom", finalize=1)

	def freeze(self, user=None):
		with patch.object(frappe, "enqueue") as enqueue:
			result = self.call(
				user or self.instructor, "freeze_batch", fmt="zip", ods=base64.b64encode(b"ods").decode()
			)
		return result, enqueue

	def test_needs_a_finalized_scale_and_complete_grading(self):
		with self.assertRaises(frappe.ValidationError):
			self.freeze()
		self.ready()
		self.submit_assignment(self.student, "Not Graded")
		self.submit_assignment(self.student2, "Pass", 8)
		with self.assertRaises(frappe.ValidationError):
			self.freeze()  # student's work is NG
		for user in (self.ta, self.student):
			with self.assertRaises(frappe.PermissionError):
				self.freeze(user)

	def test_freeze_locks_for_good(self):
		self.ready()
		sub = self.submit_assignment(self.student, "Pass", 9)
		self.submit_assignment(self.student2, "Fail", 2)
		result, enqueue = self.freeze()
		self.assertTrue(result["frozen"])
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		doc = frappe.get_doc("LMS Assignment Submission", sub.name)
		doc.answer = "changed"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			self.call(self.instructor, "save_grading", grades=GRADES)
		with self.assertRaises(frappe.ValidationError):
			self.call(self.instructor, "save_grade_groups", groups=[], mapping={})
		with self.assertRaises(frappe.ValidationError):
			self.freeze()  # already frozen, archive queued
		self.assertFalse(hasattr(gradebook, "unfreeze_batch"))
		frappe.db.set_value("LMS Batch Grading", self.batch, "archive_status", "Failed")
		self.assertTrue(self.freeze()[0]["frozen"])  # rebuilds the archive, still frozen

	def test_another_batch_is_unaffected(self):
		self.ready()
		self.submit_assignment(self.student, "Pass", 9)
		self.submit_assignment(self.student2, "Pass", 9)
		self.freeze()
		# The work's own batch decides (submission_batch.py): the frozen batch's work is
		# refused, the same student's work in no batch (or another batch) isn't.
		with self.assertRaises(frappe.ValidationError):
			gradebook.ensure_not_frozen("LMS Assignment", self.assignment.name, self.student, self.batch)
		gradebook.ensure_not_frozen("LMS Assignment", self.assignment.name, self.student, None)
		gradebook.ensure_not_frozen("LMS Assignment", self.assignment.name, self.outsider, None)

	def test_download_is_for_instructors_only(self):
		for user in (self.ta, self.student, self.outsider):
			with self.assertRaises(frappe.PermissionError):
				self.call(user, "download_batch_archive")

	def close(self, days):
		"""Set the assignment's window in this batch to close `days` from now (negative: closed)."""
		from frappe.utils import add_to_date, now_datetime

		from lms.tests.batch_assessment_helpers import set_batch_assessment

		set_batch_assessment(
			self.batch, self.assignment.name, schedule_end=add_to_date(now_datetime(), days=days)
		)

	def test_work_nobody_submitted_is_missed_once_its_window_closes(self):
		self.ready()
		with self.assertRaises(frappe.ValidationError):
			self.freeze()  # nobody graded, no window: the class hasn't reached it
		self.close(1)
		with self.assertRaises(frappe.ValidationError):
			self.freeze()  # still open: work can still come in
		self.close(-1)
		self.assertTrue(self.freeze()[0]["frozen"])

	def test_only_submitted_work_waits_for_grading(self):
		self.ready()
		self.close(-1)
		self.submit_assignment(self.student, "Not Graded")
		with self.assertRaises(frappe.ValidationError):
			self.freeze()  # submitted, not graded
		frappe.db.set_value(
			"LMS Assignment Submission",
			{"member": self.student, "assignment": self.assignment.name},
			"status",
			"Pass",
		)
		self.assertTrue(self.freeze()[0]["frozen"])  # student2 never submitted: missed, not waiting

	def test_the_gradebook_counts_a_closed_window_as_reached(self):
		def assignment(result):
			return next(a for a in result["assessments"] if a["type"] == "LMS Assignment")

		self.assertFalse(assignment(self.call(self.instructor, "get_gradebook_setup"))["window_closed"])
		self.assertFalse(assignment(self.call(self.student, "get_my_marks"))["in_play"])
		self.close(-1)
		self.assertTrue(assignment(self.call(self.instructor, "get_gradebook_setup"))["window_closed"])
		self.assertTrue(assignment(self.call(self.student, "get_my_marks"))["in_play"])


class TestArchive(GradebookTestCase):
	def build(self, fmt):
		gradebook._grading(self.batch, create=True).save()
		with patch.object(batch_archive, "_notify"), patch.object(frappe.db, "commit"):
			batch_archive.build_batch_archive(
				self.batch, fmt, base64.b64encode(b"ODS!").decode(), self.instructor
			)
		grading = frappe.get_doc("LMS Batch Grading", self.batch)
		self.assertEqual(grading.archive_status, "Ready", grading.archive_error)
		path = gradebook.archive_path(grading.archive)
		self.addCleanup(os.remove, path)
		return path

	def entries(self, path):
		if path.endswith(".zip"):
			with zipfile.ZipFile(path) as zf:
				return {
					i.filename.split("/", 1)[1]: (zf.read(i), (i.external_attr >> 16) & 0o777)
					for i in zf.infolist()
				}
		with tarfile.open(path, "r:zst") as tf:
			return {m.name.split("/", 1)[1]: (tf.extractfile(m).read(), m.mode) for m in tf.getmembers()}

	def test_archive_holds_every_attempt_and_code(self):
		self.submit_quiz(self.student, (0, 0, 0))
		self.submit_quiz(self.student, (5, 5, 0))
		sub = self._create_programming_exercise_submission(self.student)
		frappe.db.set_value(sub.doctype, sub.name, "full_code", 0)
		frappe.db.set_value("User", self.student, "roll_number", "21CS042")
		for fmt in ("zip", "zst"):
			with self.subTest(fmt=fmt):
				entries = self.entries(self.build(fmt))
				self.assertEqual(entries["gradebook.ods"][0], b"ODS!")
				quiz = f"quizzes/{self.quiz.name}/21CS042_{self.quiz.name}_attempt-1.md"
				self.assertNotIn("**counted**", entries[quiz][0].decode())
				second = entries[quiz.replace("attempt-1", "attempt-2")][0].decode()
				self.assertIn("Attempt: 2 of 2, **counted** (best attempt)", second)
				self.assertIn("## Question 1 (Question), 5 / 5, Correct", second)
				self.assertIn("`````text\n2 ```` # not a heading\n`````", second)
				code = entries[f"programming/{self.exercise.name}/21CS042_{self.exercise.name}.py"][
					0
				].decode()
				self.assertTrue(code.startswith('with open("stdin"'))
				self.assertTrue(code.endswith("print(inputs[0] + 1)"))
				md = entries[f"programming/{self.exercise.name}/21CS042_{self.exercise.name}.md"][0].decode()
				self.assertIn("Pass/Fail only", md)
				self.assertNotIn("print(inputs", md)
				self.assertFalse(any(mode & 0o111 for _data, mode in entries.values()))
				self.assertFalse(any(name.startswith(self.student2) for name in entries))

	def test_failure_leaves_nothing_behind(self):
		gradebook._grading(self.batch, create=True).save()
		folder = frappe.get_site_path(*gradebook.ARCHIVE_FOLDER)
		before = set(os.listdir(folder)) if os.path.isdir(folder) else set()
		with (
			patch.object(batch_archive, "_notify"),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
			patch.object(batch_archive, "quiz_files", side_effect=RuntimeError("boom")),
		):
			batch_archive.build_batch_archive(
				self.batch, "zip", base64.b64encode(b"x").decode(), self.instructor
			)
		grading = frappe.get_doc("LMS Batch Grading", self.batch)
		self.assertEqual(grading.archive_status, "Failed")
		self.assertIn("boom", grading.archive_error)
		self.assertEqual(set(os.listdir(folder)), before)

	def test_not_enough_disk_space_fails_before_writing(self):
		sub = frappe._dict(assignment_attachment="/private/files/a.pdf")
		with (
			patch.object(batch_archive.shutil, "disk_usage", return_value=SimpleNamespace(free=10)),
			patch.object(batch_archive, "_stored_source", return_value=b"x" * 100),
			self.assertRaises(frappe.ValidationError) as caught,
		):
			batch_archive._check_disk_space("/tmp/archive.zip", [(None, [sub])])
		self.assertIn("Not enough disk space", str(caught.exception))


class TestArchiveWriter(BaseTestUtils):
	def test_streams_and_strips_execute_bits(self):
		with tempfile.TemporaryDirectory() as tmp:
			source = os.path.join(tmp, "run.sh")
			with open(source, "wb") as f:
				f.write(b"#!/bin/sh\n" + os.urandom(32 << 20))
			os.chmod(source, 0o755)
			for fmt in ("zip", "zst"):
				path = os.path.join(tmp, f"out.{fmt}")
				tracemalloc.start()
				with ArchiveWriter(path, fmt) as archive:
					archive.add_file("run.sh", source)
					archive.add_bytes("note.md", b"# hi")
				peak = tracemalloc.get_traced_memory()[1]
				tracemalloc.stop()
				self.assertLess(peak, 8 << 20, f"{fmt} held the file in memory")
				if fmt == "zip":
					with zipfile.ZipFile(path) as zf:
						modes = [(i.external_attr >> 16) & 0o777 for i in zf.infolist()]
				else:
					with tarfile.open(path, "r:zst") as tf:
						modes = [m.mode for m in tf.getmembers()]
				self.assertEqual(modes, [0o644, 0o644])

	def test_zip64_beyond_65535_entries(self):
		with tempfile.NamedTemporaryFile(suffix=".zip") as tmp:
			with ArchiveWriter(tmp.name, "zip") as archive:
				for i in range(65540):
					archive.add_bytes(f"f{i}", b"")
			with zipfile.ZipFile(tmp.name) as zf:
				self.assertEqual(len(zf.infolist()), 65540)


class TestMarkdown(BaseTestUtils):
	def test_fence_outgrows_backticks_inside(self):
		block = batch_archive.fence("a ```` b")
		self.assertTrue(block.startswith("`````text\n"))
		self.assertTrue(block.endswith("\n`````"))


class TestExternalAssessments(GradebookTestCase):
	def declare(self, user=None, components=None):
		components = (
			components if components is not None else [{"title": "Mid-Semester Examination", "max_marks": 50}]
		)
		return self.call(user or self.instructor, "save_external_assessments", components=components)

	def upload(self, component, marks, user=None):
		return self.call(user or self.instructor, "upload_external_marks", component=component, marks=marks)

	def test_only_instructors_declare_and_upload(self):
		mid = self.declare()[0]["name"]
		for user in (self.ta, self.student, self.outsider):
			with self.assertRaises(frappe.PermissionError):
				self.declare(user)
			with self.assertRaises(frappe.PermissionError):
				self.upload(mid, {self.enrollment(self.student): 40}, user)
		self.assertEqual(len(self.call(self.instructor, "get_external_assessments")), 1)

	def test_a_bad_row_refuses_the_whole_upload(self):
		mid = self.declare()[0]["name"]
		for bad in (
			{self.enrollment(self.student): 40, self.enrollment(self.student2): 51},
			{self.enrollment(self.student): 40, self.enrollment(self.student2): "abc"},
			{self.enrollment(self.student): 40, "not-a-learner": 10},
		):
			with self.subTest(bad=bad), self.assertRaises(frappe.ValidationError):
				self.upload(mid, bad)
			self.assertFalse(frappe.get_doc("LMS External Assessment", mid).marks)
		with self.assertRaises(frappe.ValidationError):
			self.declare(components=[{"title": "Lab", "max_marks": 0}])

	def test_marks_states_groups_and_frozen(self):
		mid = self.declare()[0]["name"]
		setup = self.call(self.instructor, "get_gradebook_setup")
		row = next(a for a in setup["assessments"] if a["type"] == "LMS External Assessment")
		self.assertEqual(
			(row["row"], row["title"], row["pass_fail"]), (mid, "Mid-Semester Examination", False)
		)

		marks = lambda: {m["student"]: m for m in self.call(self.instructor, "get_assessment_marks", row=mid)}  # noqa: E731
		self.assertEqual({m["state"] for m in marks().values()}, {"none"})  # not reached yet
		self.upload(mid, {self.enrollment(self.student): "37.5"})
		now = marks()
		self.assertEqual(now[self.enrollment(self.student)]["state"], "graded")
		self.assertEqual(now[self.enrollment(self.student)]["obtained"], 37.5)
		self.assertEqual(now[self.enrollment(self.student)]["maximum"], 50)
		self.assertEqual(now[self.enrollment(self.student2)]["state"], "none")  # absent: counts 0
		self.upload(mid, {self.enrollment(self.student): ""})  # a blank clears it
		self.assertEqual({m["state"] for m in marks().values()}, {"none"})

		setup = self.call(
			self.instructor,
			"save_grade_groups",
			groups=[{"name": "Exams", "weight": 100}],
			mapping={mid: "Exams"},
		)
		self.assertEqual(next(a for a in setup["assessments"] if a["row"] == mid)["group"], "Exams")
		# A learner left blank was absent: counted 0, nothing to wait for before freezing.
		self.upload(mid, {self.enrollment(self.student): "30"})
		self.assertEqual(gradebook.incomplete_students(self.batch), 0)

		frappe.db.set_value("LMS Batch Grading", self.batch, "frozen", 1)
		with self.assertRaises(frappe.ValidationError):
			self.upload(mid, {self.enrollment(self.student): 10})
		with self.assertRaises(frappe.ValidationError):
			self.declare()

	def test_removing_a_component_removes_its_marks(self):
		mid = self.declare()[0]["name"]
		self.upload(mid, {self.enrollment(self.student): 20})
		self.declare(components=[])
		self.assertFalse(frappe.db.exists("LMS External Assessment", mid))
		self.assertFalse(frappe.db.exists("LMS External Mark", {"parent": mid}))
