import io
import json
import zipfile
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import unquote

import frappe
from frappe.utils import add_days, now_datetime, nowdate
from pypdf import PdfWriter

from lms.lms import archive_review
from lms.lms.assignment_kit import grading, kit
from lms.lms.batch_assessment import get_batch_assessment_settings, save_batch_assessment_setting
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_own_submission,
	get_submission,
	grade_submission,
	save_own_submission,
)
from lms.lms.evaluator_annotations import save_annotations
from lms.lms.grading_lock import next_ungraded_submission
from lms.lms.group_work import GROUP, group_of, marks, roster, work
from lms.lms.group_work.contributions import for_kit, get_contribution_state, read_contributions
from lms.lms.submission_archive import compress
from lms.lms.submission_grace import attach_archive
from lms.tests.batch_assessment_helpers import set_batch_assessment
from lms.tests.test_batch_assessment import BatchAssessmentCase

ASSIGNMENT, SUBMISSION = "LMS Assignment", "LMS Assignment Submission"
HEADER = ["roll_number", "name", "group", "captain"]


class GroupWorkCase(BatchAssessmentCase):
	"""Team A: Sam (captain) and Sia. Team B: Sol alone. 8 group marks and 2 individual ones."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.sam, cls.sia, cls.sol = cls.student, cls.other_student, cls._user("Third Student")
		tag = frappe.generate_hash(length=5)
		cls.rolls = {user: f"{tag}-{n}" for n, user in enumerate((cls.sam, cls.sia, cls.sol), 1)}
		for user, roll in cls.rolls.items():
			frappe.db.set_value("User", user, "roll_number", roll)

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.set_up_group_work()

	def set_up_group_work(self, **values):
		doc = frappe.get_doc(ASSIGNMENT, self.assignment)
		doc.update({"group_work": 1, "max_group_marks": 8, "max_individual_marks": 2, **values})
		doc.save()
		for user in (self.sia, self.sol):
			self._create_batch_enrollment(user, self.batch)

	def as_user(self, user, fn, *args, **kwargs):
		frappe.set_user(user)
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def rows(self, **groups):
		"""sam=("Team A", "yes"), ..."""
		return [HEADER] + [
			[self.rolls[getattr(self, name)], name, group, captain]
			for name, (group, captain) in groups.items()
		]

	def save_groups(self, user=None, **groups):
		groups = groups or {"sam": ("Team A", "yes"), "sia": ("Team A", ""), "sol": ("Team B", "yes")}
		return self.as_user(
			user or self.instructor, roster.save_groups, self.batch, self.assignment, self.rows(**groups)
		)

	def group(self, user=None):
		return group_of(self.assignment, user or self.sam)

	def contributions(self, **texts):
		return {row.name: texts.get(row.member_name, "Helped") for row in self.group().members}

	def submit(self, user=None, answer="Our answer", **values):
		return self.as_user(
			user or self.sam,
			work.submit_group_work,
			self.assignment,
			**{"contributions": self.contributions(), "answer": answer, **values},
		)

	def own(self, user):
		return frappe.get_doc(SUBMISSION, {"assignment": self.assignment, "member": user})

	def grade(self, user=None, individual=(None, None), **values):
		members = [
			{"key": row.name, "individual_marks": mark, "comments": f"To {n}"}
			for n, (row, mark) in enumerate(zip(self.group().members, individual, strict=True))
		]
		return self.as_user(
			user or self.ta, marks.grade_group, self.own(self.sam).name, members=members, **values
		)

	def grades(self):
		return [(doc.status, doc.obtained_marks) for doc in (self.own(self.sam), self.own(self.sia))]


class TestGroups(GroupWorkCase):
	def test_max_marks_is_group_plus_individual_and_fixed_once_submitted(self):
		doc = frappe.get_doc(ASSIGNMENT, self.assignment)
		self.assertEqual(doc.max_marks, 10)
		doc.max_group_marks = 0
		with self.assertRaisesRegex(frappe.ValidationError, "Max Group Marks above 0"):
			doc.save()
		doc.reload().update({"max_individual_marks": 0})
		doc.save()
		self.assertEqual(doc.max_marks, 8)
		self.save_groups()
		self.submit()
		doc.max_group_marks = 9
		with self.assertRaisesRegex(frappe.ValidationError, "once someone has submitted"):
			doc.save()

	def test_the_csv_is_checked_whole_and_changes_nothing_on_a_refusal(self):
		rows = self.rows(sam=("Team A", "yes"), sia=("team a", "yes")) + [["999", "X", "B", ""]]
		with self.assertRaises(frappe.ValidationError) as refused:
			self.as_user(self.instructor, roster.save_groups, self.batch, self.assignment, rows)
		for problem in (
			"differ only in letter case",
			"999 is not",
			f"missing from the CSV: {self.rolls[self.sol]}",
		):
			self.assertIn(problem, str(refused.exception))
		with self.assertRaisesRegex(frappe.ValidationError, "exactly one captain; it has 2"):
			self.save_groups(sam=("A", "yes"), sia=("A", "yes"), sol=("B", "yes"))
		with self.assertRaisesRegex(frappe.ValidationError, "more than once"):
			self.as_user(
				self.instructor,
				roster.save_groups,
				self.batch,
				self.assignment,
				[
					*self.rows(sam=("A", "yes"), sia=("A", ""), sol=("B", "yes")),
					[self.rolls[self.sam], "", "B", ""],
				],
			)
		with self.assertRaisesRegex(frappe.ValidationError, "needs the columns"):
			self.as_user(self.instructor, roster.save_groups, self.batch, self.assignment, [["a", "b"]])
		self.assertFalse(frappe.db.exists(GROUP, {"assignment": self.assignment}))

	def test_only_the_batchs_editors_make_groups(self):
		for user in (self.ta, self.sam):
			with self.assertRaises(frappe.PermissionError):
				self.save_groups(user)
			with self.assertRaises(frappe.PermissionError):
				self.as_user(user, roster.get_groups, self.batch, self.assignment)

	def test_the_csv_comes_back_filled_and_the_settings_wait_for_everyone(self):
		def setting():
			settings = self.as_user(self.instructor, get_batch_assessment_settings, self.batch)
			return settings["assessments"][0]

		self.assertEqual(len(setting()["ungrouped"]), 3)
		save = (save_batch_assessment_setting, self.batch, ASSIGNMENT, self.assignment)
		with self.assertRaisesRegex(frappe.ValidationError, "3 learners have no group"):
			self.as_user(self.instructor, *save)
		self.save_groups()
		self.as_user(self.instructor, *save)
		self.assertEqual(setting()["ungrouped"], [])
		header, sam, sia, _sol = self.as_user(self.instructor, roster.get_groups, self.batch, self.assignment)
		self.assertEqual(header, HEADER)
		self.assertEqual((sam[0], sam[2:]), (self.rolls[self.sam], ["Team A", "yes"]))
		self.assertEqual(sia[2:], ["Team A", ""])

	def test_a_moved_member_leaves_the_work_and_its_holder_stays(self):
		self.save_groups()
		self.submit()
		with self.assertRaisesRegex(frappe.ValidationError, "must stay in it"):
			self.save_groups(sam=("Team B", ""), sia=("Team A", "yes"), sol=("Team B", "yes"))
		self.save_groups(sam=("Team A", "yes"), sia=("Team B", ""), sol=("Team B", "yes"))
		name = self.own(self.sia).name
		self.assertFalse(self.as_user(self.sia, get_submission, name)["answer"])
		# Their new group hands in: the submission they have moves to it.
		self.as_user(
			self.sol,
			work.submit_group_work,
			self.assignment,
			{row.name: "Did it" for row in self.group(self.sol).members},
			answer="Team B's",
		)
		self.assertEqual(self.as_user(self.sia, get_submission, name)["answer"], "Team B's")

	def test_deleting_the_batch_or_assignment_takes_its_groups(self):
		self.save_groups()
		frappe.delete_doc("LMS Batch", self.batch, force=True)
		self.assertFalse(frappe.db.exists(GROUP, {"batch": self.batch}))


class TestHandingIn(GroupWorkCase):
	def setUp(self):
		super().setUp()
		self.save_groups()

	def test_only_the_captain_hands_in_and_says_what_everyone_did(self):
		with self.assertRaisesRegex(frappe.PermissionError, "Only your group's captain"):
			self.submit(self.sia)
		with self.assertRaisesRegex(frappe.ValidationError, "No contribution yet for"):
			self.submit(contributions={self.group().members[0].name: "All of it"})
		with self.assertRaisesRegex(frappe.ValidationError, "captain hands in group work"):
			self.as_user(self.sam, save_own_submission, self.assignment, "On my own")
		with self.assertRaisesRegex(frappe.ValidationError, "Add an answer"):
			self.submit(answer="")
		self.assertFalse(frappe.db.exists(SUBMISSION, {"assignment": self.assignment}))

	def test_every_member_gets_a_submission_that_shows_the_groups_work(self):
		name = self.submit()
		self.assertEqual(name, self.own(self.sam).name)
		sia = self.own(self.sia)
		self.assertEqual((sia.owner, sia.batch, sia.answer), (self.sia, self.batch, None))
		self.assertEqual(self.as_user(self.sia, get_own_submission, self.assignment), sia.name)
		self.assertEqual(self.as_user(self.sia, get_submission, sia.name)["answer"], "Our answer")
		mine = self.as_user(self.sia, work.get_my_group, self.assignment)
		self.assertFalse(mine["is_captain"])
		self.assertEqual([row["contribution"] for row in mine["members"]], ["Helped", "Helped"])
		self.assertNotIn(self.sam, json.dumps(mine, default=str))  # no user IDs
		self.assertFalse(frappe.db.exists(SUBMISSION, {"assignment": self.assignment, "member": self.sol}))

	def test_a_new_captain_changes_the_same_work(self):
		self.submit()
		self.save_groups(sam=("Team A", ""), sia=("Team A", "yes"), sol=("Team B", "yes"))
		self.assertEqual(self.submit(self.sia, "Better"), self.own(self.sia).name)
		self.assertEqual(self.own(self.sam).answer, "Better")
		self.assertEqual(frappe.db.count(SUBMISSION, {"assignment": self.assignment}), 2)
		with self.assertRaises(frappe.PermissionError):
			self.submit(self.sam)

	def test_the_captains_window_counts_for_the_group(self):
		ended = now_datetime() - timedelta(hours=1)
		set_batch_assessment(
			self.batch, self.assignment, schedule_start=add_days(ended, -7), schedule_end=ended
		)
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			self.submit()

	def test_nothing_to_hand_in_without_a_group(self):
		frappe.db.delete(GROUP, {"assignment": self.assignment})
		self.assertIsNone(self.as_user(self.sam, work.get_my_group, self.assignment))
		with self.assertRaisesRegex(frappe.PermissionError, "haven't been put in a group"):
			self.as_user(self.sam, work.submit_group_work, self.assignment, {}, answer="x")

	def upload_pdf(self, user):
		page = PdfWriter()
		page.add_blank_page(width=72, height=72)
		page.write(content := io.BytesIO())
		file = frappe.get_doc(
			doctype="File",
			file_name=f"{frappe.generate_hash(length=6)}.pdf",
			is_private=1,
			content=content.getvalue(),
		).insert(ignore_permissions=True)
		frappe.db.set_value("File", file.name, "owner", user)
		return file.file_url

	def test_members_open_the_groups_files_and_nobody_else(self):
		frappe.db.set_value(ASSIGNMENT, self.assignment, "type", "PDF")
		url = self.upload_pdf(self.sam)
		self.submit(answer=None, assignment_attachment=url)
		shown = self.as_user(self.sia, get_submission, self.own(self.sia).name)["assignment_attachment"]
		self.assertIn("serve_work_file?file=", shown)
		file = unquote(shown.split("file=")[1])

		def served(user, file=file):
			with patch("lms.lms.group_work.work.serve_attached") as serve:
				self.as_user(user, work.serve_work_file, file)
			return serve.call_args.args[:3]

		self.assertEqual(served(self.sia), (url, SUBMISSION, self.own(self.sam).name))
		with self.assertRaises(frappe.PermissionError):
			served(self.sol)
		# Saved again from the page, which has the file under that address.
		self.save_groups(sam=("Team A", ""), sia=("Team A", "yes"), sol=("Team B", "yes"))
		self.submit(self.sia, answer=None, assignment_attachment=shown)
		self.assertEqual(self.own(self.sam).assignment_attachment, url)
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(nowdate(), -1))
		with self.assertRaises(frappe.PermissionError):
			served(self.sia)
		frappe.db.set_value("LMS Batch", self.batch, {"end_date": add_days(nowdate(), 1), "frozen": 1})
		with self.assertRaises(frappe.PermissionError):
			served(self.sia)


class TestGroupMarks(GroupWorkCase):
	def setUp(self):
		super().setUp()
		self.save_groups()
		self.submit()

	def test_group_plus_individual_marks_make_each_total(self):
		self.grade(group_marks=6, individual=(2, None), group_comments="Good work")
		self.assertEqual(self.grades(), [("Pass", 8), ("Not Graded", 0)])
		self.assertEqual(self.own(self.sia).comments, "To 1")
		# Sam's result waits for Sia's, as any does for the batch's other learners.
		self.assertIsNone(self.as_user(self.sam, work.get_my_group, self.assignment)["result"])
		self.grade(group_marks=6, individual=(2, 0), group_comments="Good work")
		self.assertEqual(self.grades(), [("Pass", 8), ("Pass", 6)])
		result = self.as_user(self.sia, work.get_my_group, self.assignment)["result"]
		self.assertEqual((result["group_marks"], result["individual_marks"]), (6, 0))
		self.assertEqual(result["group_comments"], "Good work")
		self.assertEqual(self.own(self.sia).evaluator, self.ta)
		with self.assertRaisesRegex(frappe.ValidationError, "graded, so its answer cannot change"):
			self.submit(answer="Too late")
		with self.assertRaisesRegex(frappe.ValidationError, "individual marks from 0 to 2"):
			self.grade(group_marks=6, individual=(3, 0))
		with self.assertRaisesRegex(frappe.ValidationError, "group marks from 0 to 8"):
			self.grade(group_marks=9, individual=(1, 0))

	def test_empty_marks_withdraw_the_grade(self):
		self.grade(group_marks=6, individual=(2, 1))
		self.grade()
		self.assertEqual(self.grades(), [("Not Graded", 0), ("Not Graded", 0)])

	def test_only_a_grader_grades_and_only_the_group_as_a_whole(self):
		for user in (self.sam, self.instructor):  # a teacher without the Evaluator role
			with self.assertRaises(frappe.PermissionError):
				self.grade(user, group_marks=6, individual=(1, 1))
		with self.assertRaisesRegex(frappe.ValidationError, "for the whole group"):
			self.as_user(self.ta, grade_submission, self.own(self.sia).name, "Pass", None, 9)

	def test_no_marks_while_the_work_can_change(self):
		set_batch_assessment(self.batch, self.assignment, schedule_end=add_days(now_datetime(), 1))
		with self.assertRaisesRegex(frappe.ValidationError, "Grading opens when submissions close"):
			self.grade(group_marks=6)
		self.grade(group_comments="So far so good")  # feedback is fine

	def test_a_graded_group_belongs_to_its_grader(self):
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.append("people", {"member": self.other_ta, "role": "Grader"})
		batch.save()
		self.grade(group_marks=6)
		self.grade(self.other_ta, group_marks=7, individual=(1, 1))  # unfinished: anyone completes it
		self.assertEqual(self.grades(), [("Pass", 8), ("Pass", 8)])
		with self.assertRaisesRegex(frappe.PermissionError, "was graded by"):
			self.grade(group_marks=1, individual=(1, 1))

	def test_a_rubric_grades_the_group_marks(self):
		levels = [
			{"key": "lo", "label": "Low", "description": "Low", "marks": 0},
			{"key": "hi", "label": "High", "description": "High", "marks": 8},
		]
		rubric = json.dumps({"criteria": [{"key": "c", "question": "Good?", "levels": levels}]})
		frappe.db.set_value(ASSIGNMENT, self.assignment, {"use_rubric": 1, "rubric": rubric})
		frappe.get_doc(ASSIGNMENT, self.assignment).save()  # adds up to the group marks: fine
		self.grade(rubric_scores=json.dumps([{"criterion": "c", "level": "hi"}]), individual=(1, 2))
		self.assertEqual(self.grades(), [("Pass", 9), ("Pass", 10)])
		self.assertEqual(json.loads(self.own(self.sia).rubric_scores)[0]["marks"], 8)

	def test_next_ungraded_goes_to_another_group(self):
		lead = self.own(self.sam).name
		self.assertIsNone(self.as_user(self.ta, next_ungraded_submission, lead))
		self.as_user(
			self.sol,
			work.submit_group_work,
			self.assignment,
			{row.name: "All" for row in self.group(self.sol).members},
			answer="B",
		)
		self.assertEqual(self.as_user(self.ta, next_ungraded_submission, lead), self.own(self.sol).name)

	def test_annotations_show_to_members_once_their_result_is_out(self):
		self.as_user(self.ta, save_annotations, self.own(self.sam).name, '{"a": 1}')
		shown = lambda: self.as_user(self.sia, get_submission, self.own(self.sia).name)  # noqa: E731
		self.assertIsNone(shown()["evaluator_annotations"])
		self.grade(group_marks=6, individual=(2, 1))
		self.assertEqual(shown()["evaluator_annotations"], '{"a": 1}')


class TestGroupKit(GroupWorkCase):
	"""An Assignment Kit as group work."""

	def setUp(self):
		super().setUp()
		frappe.db.set_value(ASSIGNMENT, self.assignment, "type", "Assignment Kit")
		self.save_groups()

	def csv(self, *rows):
		return "\n".join(["roll_number,name,contribution", *(",".join(row) for row in rows)]).encode()

	def both(self, sia="Tests"):
		return self.csv((self.rolls[self.sam], "Sam", "Code"), (self.rolls[self.sia], "Sia", sia))

	def archive(self, contribution):
		content = compress([("a.py", b"print(1)"), ("contribution.csv", contribution)], "zst")
		file = frappe.get_doc(
			{"doctype": "File", "file_name": "w.tar.zst", "is_private": 1, "content": content}
		).insert(ignore_permissions=True)
		frappe.db.set_value("File", file.name, "owner", self.sam)
		return file.file_url

	def test_the_kit_is_the_captains_and_carries_the_members(self):
		out = io.BytesIO()
		with zipfile.ZipFile(out, "w") as zf:
			zf.writestr(f"{self.assignment}/{kit.CONFIG}", json.dumps({"submission_files": ["a.py"]}))
			zf.writestr(f"{self.assignment}/{kit.CONFIG_SUM}", "old")
		with self.assertRaisesRegex(frappe.PermissionError, "Only your group's captain"):
			self.as_user(self.sia, kit.for_learner, out.getvalue(), self.assignment)
		# Staff get one without members.
		self.assertEqual(self.as_user(self.ta, for_kit, self.assignment)[0]["group_members"], [])
		built = zipfile.ZipFile(
			io.BytesIO(self.as_user(self.sam, kit.for_learner, out.getvalue(), self.assignment))
		)
		config = json.loads(built.read(f"{self.assignment}/{kit.CONFIG}"))
		self.assertEqual(config["batch"], self.batch)
		self.assertEqual(config["submission_files"], ["a.py", "contribution.csv"])
		self.assertEqual(config["group_members"], [self.rolls[self.sam], self.rolls[self.sia]])
		text = built.read(f"{self.assignment}/contribution.csv").decode()
		self.assertTrue(text.startswith("roll_number,name,contribution\n" + self.rolls[self.sam]))

	def test_the_archive_must_say_what_exactly_the_members_did(self):
		group = self.group()
		for content, refusal in (
			(self.csv((self.rolls[self.sam], "Sam", "Code")), "doesn't name your group's members"),
			(b"a,b\n", "is damaged"),
		):
			with self.assertRaisesRegex(frappe.ValidationError, refusal):
				read_contributions(group, self.archive(content))
		with self.assertRaisesRegex(frappe.ValidationError, "No contribution yet for"):
			self.as_user(
				self.sam, attach_archive, self.assignment, self.archive(self.both("")), None, self.batch
			)

	def hand_in(self):
		return self.as_user(
			self.sam, attach_archive, self.assignment, self.archive(self.both()), None, self.batch
		)

	def test_submit_py_hands_in_for_the_group_and_members_read_the_archive(self):
		state = lambda user=self.sam: self.as_user(  # noqa: E731
			user, get_contribution_state, self.assignment, self.batch
		)
		self.assertIsNone(state()["rows"])
		with self.assertRaises(frappe.PermissionError):
			state(self.sia)
		name = self.hand_in()
		self.assertEqual(name, self.own(self.sam).name)
		self.assertEqual([row[2] for row in state()["rows"]], ["Code", "Tests"])
		sia = self.own(self.sia).name
		read = self.as_user(self.sia, archive_review.get_archive_files, sia)
		self.assertEqual({file["path"] for file in read["files"]}, {"a.py", "contribution.csv"})
		self.assertFalse(read["can_download"])
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.sol, archive_review.get_archive_files, sia)
		shown = self.as_user(self.sia, get_submission, sia)["assignment_attachment"]
		with self.assertRaises(frappe.PermissionError):  # viewed, never downloaded
			self.as_user(self.sia, work.serve_work_file, unquote(shown.split("file=")[1]))

	def finish_tests(self, *outcomes):
		tests = [{"name": str(n), "outcome": outcome, "weight": 1} for n, outcome in enumerate(outcomes)]
		grading.apply_result(self.own(self.sam).name, {"status": "done", "result": {"tests": tests}})

	def test_the_tests_give_the_group_marks_of_an_automatic_kit(self):
		frappe.db.set_value(ASSIGNMENT, self.assignment, "grading_method", "Automatic")
		self.hand_in()
		self.finish_tests("passed", "failed")
		self.assertEqual(self.own(self.sam).auto_score, 4)  # half of the 8 group marks
		self.assertEqual(self.grades(), [("Not Graded", 0), ("Not Graded", 0)])
		self.grade(individual=(2, 1))
		self.assertEqual(self.grades(), [("Pass", 6), ("Pass", 5)])
		results = self.as_user(self.sia, grading.get_test_results, self.own(self.sia).name)
		self.assertEqual((results["score"], results["max_marks"]), (4, 8))

	def test_tests_alone_grade_every_member_when_there_are_no_individual_marks(self):
		frappe.db.set_value(
			ASSIGNMENT,
			self.assignment,
			{"grading_method": "Automatic", "max_individual_marks": 0, "max_marks": 8},
		)
		self.hand_in()
		self.finish_tests("passed")
		self.assertEqual(self.grades(), [("Pass", 8), ("Pass", 8)])
		self.assertEqual({self.own(user).graded_by for user in (self.sam, self.sia)}, {"Automatic"})

	def test_manual_plus_automatic_needs_the_graders_part_and_the_tests(self):
		frappe.db.set_value(
			ASSIGNMENT, self.assignment, {"grading_method": "Manual + Automatic", "test_marks": 3}
		)
		self.hand_in()
		with self.assertRaisesRegex(frappe.ValidationError, "group marks from 0 to 5"):
			self.grade(group_marks=6)
		self.grade(group_marks=5, individual=(1, 2))
		self.assertEqual(self.grades(), [("Not Graded", 0), ("Not Graded", 0)])
		self.finish_tests("failed")
		self.assertEqual(self.grades(), [("Pass", 6), ("Pass", 7)])
		self.assertEqual(self.own(self.sia).evaluator, self.ta)  # the grader stays
