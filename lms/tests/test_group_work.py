import hashlib
import io
import json
import zipfile
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime, nowdate

from lms.lms import deadline_exemption as de
from lms.lms import group_work as gw
from lms.tests.batch_assessment_helpers import batch_with, set_batch_assessment
from lms.tests.test_gradebook import GradebookTestCase

ASSIGNMENT, SUBMISSION = "LMS Assignment", "LMS Assignment Submission"


class TestGroupWork(GradebookTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# By email: on a site with random user IDs, _create_user can't find an earlier run's user.
		cls.student3 = (
			frappe.db.get_value("User", {"email": "gb.student3@example.com"})
			or cls._create_user("gb.student3@example.com", "Sol", "Learner", ["LMS Student"]).name
		)
		for member, roll in ((cls.student, "101"), (cls.student2, "102"), (cls.student3, "103")):
			frappe.db.set_value("User", member, "roll_number", roll)
		doc = cls._create_assignment("Group Assignment")
		doc.update({"group_work": 1, "max_group_marks": 8, "max_individual_marks": 2, "type": "Text"})
		doc.save()
		cls.group_assignment = doc.name
		# Its own batch, so the gradebook tests' batch keeps its three assessments.
		cls.batch = batch_with(
			doc.name, [cls.student, cls.student2, cls.student3], "Group Work Batch", cls.instructor
		)
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		frappe.db.set_value("LMS Batch", self.batch, "end_date", add_days(nowdate(), 10))  # files open

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def as_user(self, user, fn, *args, **kwargs):
		frappe.set_user(user)
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def upload(self, rows, user=None):
		csv = "roll_number,name,group,captain\n" + "\n".join(",".join(r) for r in rows)
		return self.as_user(
			user or self.instructor, gw.upload_groups_csv, self.batch, self.group_assignment, csv
		)

	def form_groups(self):
		# Team A: student (captain) and student2; Team B: student3 alone, its captain.
		self.upload(
			[("101", "Sam", "Team A", "yes"), ("102", "Sia", "Team A", ""), ("103", "Sol", "Team B", "yes")]
		)

	def submit(self, user, contributions=None, answer="Our answer"):
		contributions = contributions or {self.student: "Wrote it", self.student2: "Checked it"}
		return self.as_user(
			user, gw.submit_group_work, self.group_assignment, json.dumps(contributions), answer=answer
		)

	def test_max_marks_is_group_plus_individual_and_group_marks_are_needed(self):
		self.assertEqual(frappe.db.get_value(ASSIGNMENT, self.group_assignment, "max_marks"), 10)
		doc = self._create_assignment("Group Zero")
		doc.update({"group_work": 1, "max_group_marks": 0, "max_individual_marks": 2})
		with self.assertRaisesRegex(frappe.ValidationError, "Max Group Marks above 0"):
			doc.save()
		doc = frappe.get_doc(ASSIGNMENT, doc.name)
		doc.update({"group_work": 1})
		doc.update({"max_group_marks": 5, "max_individual_marks": 0})
		doc.save()
		self.assertEqual(doc.max_marks, 5)

	def test_the_groups_csv_is_checked_whole(self):
		with self.assertRaises(frappe.ValidationError) as caught:
			self.upload(
				[("101", "Sam", "Team A", "yes"), ("102", "Sia", "team a", "yes"), ("999", "X", "B", "")]
			)
		message = str(caught.exception)
		self.assertIn("differ only in letter case", message)
		self.assertIn("999", message)
		self.assertIn("103", message)  # missing from the CSV
		with self.assertRaisesRegex(frappe.ValidationError, "exactly one captain"):
			self.upload([("101", "Sam", "A", "yes"), ("102", "Sia", "A", "yes"), ("103", "Sol", "B", "yes")])
		with self.assertRaises(frappe.PermissionError):
			self.upload([("101", "Sam", "A", "yes")], user=self.ta)
		self.assertFalse(frappe.get_all(gw.GROUP, {"assignment": self.group_assignment}))

	def test_the_download_comes_back_filled_and_saving_waits_for_everyone(self):
		with self.assertRaisesRegex(frappe.ValidationError, "3 learners have no group"):
			gw.check_everyone_grouped(self.batch, ASSIGNMENT, self.group_assignment)
		self.form_groups()
		gw.check_everyone_grouped(self.batch, ASSIGNMENT, self.group_assignment)
		text = self.as_user(self.instructor, gw.download_groups_csv, self.batch, self.group_assignment)[
			"content"
		]
		self.assertIn("101,Sam Learner,Team A,yes", text)
		self.assertIn("102,Sia Learner,Team A,", text)

	def test_only_the_captain_submits_and_every_member_gets_a_submission(self):
		self.form_groups()
		with self.assertRaisesRegex(frappe.PermissionError, "captain, Sam Learner"):
			self.submit(self.student2)
		with self.assertRaisesRegex(frappe.ValidationError, "Sia Learner"):
			self.submit(self.student, {self.student: "Wrote it", self.student2: " "})
		self.submit(self.student)
		rows = frappe.get_all(
			SUBMISSION,
			{"assignment": self.group_assignment},
			["member", "owner", "answer", "assignment_group"],
		)
		self.assertEqual({r.member for r in rows}, {self.student, self.student2})
		self.assertTrue(all(r.owner == r.member and r.assignment_group for r in rows))
		# The group-mate reads the work and the contributions, not edits them.
		seen = self.as_user(self.student2, gw.get_group_work, self.group_assignment)
		self.assertEqual(seen["answer"], "Our answer")
		self.assertFalse(seen["is_captain"])
		self.assertEqual([m["contribution"] for m in seen["members"]], ["Wrote it", "Checked it"])
		# A new captain changes the same work.
		self.upload(
			[("101", "Sam", "Team A", ""), ("102", "Sia", "Team A", "yes"), ("103", "Sol", "Team B", "yes")]
		)
		self.submit(self.student2, answer="Better answer")
		self.assertEqual(
			self.as_user(self.student, gw.get_group_work, self.group_assignment)["answer"], "Better answer"
		)
		self.assertEqual(frappe.db.count(SUBMISSION, {"assignment": self.group_assignment}), 2)

	def test_group_plus_individual_marks_make_each_total(self):
		self.form_groups()
		self.submit(self.student)
		lead = frappe.db.get_value(SUBMISSION, {"assignment": self.group_assignment, "member": self.student})
		self.as_user(
			self.instructor,
			gw.grade_group,
			lead,
			group_marks=6,
			group_comments="Good work",
			members=[
				{"member": self.student, "individual_marks": 2, "comments": "Led well"},
				{"member": self.student2, "individual_marks": None},
			],
		)
		result = {
			r.member: r
			for r in frappe.get_all(
				SUBMISSION, {"assignment": self.group_assignment}, ["member", "status", "obtained_marks"]
			)
		}
		self.assertEqual((result[self.student].status, result[self.student].obtained_marks), ("Pass", 8))
		# No individual marks yet: not graded, and the batch's marks stay held.
		self.assertEqual(result[self.student2].status, "Not Graded")
		self.assertIsNone(self.as_user(self.student, gw.get_group_work, self.group_assignment)["result"])
		self.as_user(
			self.instructor,
			gw.grade_group,
			lead,
			members=[{"member": self.student2, "individual_marks": 1}],
		)
		self.assertEqual(
			frappe.db.get_value(
				SUBMISSION, {"member": self.student2, "assignment": self.group_assignment}, "obtained_marks"
			),
			7,
		)
		with self.assertRaisesRegex(frappe.ValidationError, "between 0 and 2"):
			self.as_user(
				self.instructor,
				gw.grade_group,
				lead,
				members=[{"member": self.student, "individual_marks": 3}],
			)

	def test_a_deadline_exemption_given_to_the_captain_reopens_the_group_work(self):
		self.form_groups()
		ended = now_datetime() - timedelta(hours=1)
		set_batch_assessment(
			self.batch, self.group_assignment, schedule_start=add_days(ended, -7), schedule_end=ended
		)
		self.addCleanup(
			set_batch_assessment, self.batch, self.group_assignment, schedule_start=None, schedule_end=None
		)
		with self.assertRaisesRegex(frappe.ValidationError, "has ended"):
			self.submit(self.student)
		self.as_user(
			self.instructor, de.grant_deadline_exemption, self.batch, self.student, ASSIGNMENT, self.group_assignment
		)
		# Judged by the captain's window: the group-mate's submission, made with it, isn't refused.
		self.submit(self.student)
		self.assertEqual(
			{r.member for r in frappe.get_all(SUBMISSION, {"assignment": self.group_assignment}, ["member"])},
			{self.student, self.student2},
		)

	def test_a_group_mate_reads_the_groups_files(self):
		self.form_groups()
		self.submit(self.student)
		lead = frappe.db.get_value(SUBMISSION, {"assignment": self.group_assignment, "member": self.student})
		file = frappe._dict(attached_to_doctype=SUBMISSION, attached_to_name=lead)
		self.assertTrue(gw.can_read_group_file(file, self.student2))
		self.assertFalse(gw.can_read_group_file(file, self.student3))

	def test_a_group_kit_carries_the_groups_contribution_csv_for_its_captain_only(self):
		self.form_groups()
		frappe.db.set_value(ASSIGNMENT, self.group_assignment, "type", "Assignment Kit")
		buffer = io.BytesIO()
		with zipfile.ZipFile(buffer, "w") as zf:
			zf.writestr(
				f"{self.group_assignment}/.assets/config.json", json.dumps({"submission_files": ["a.ipynb"]})
			)
		kit = buffer.getvalue()
		with self.assertRaisesRegex(frappe.PermissionError, "captain, Sam Learner, can download"):
			self.as_user(self.student2, gw.with_contribution, kit, self.group_assignment)
		out = zipfile.ZipFile(
			io.BytesIO(self.as_user(self.student, gw.with_contribution, kit, self.group_assignment))
		)
		config = json.loads(out.read(f"{self.group_assignment}/.assets/config.json"))
		self.assertEqual(config["group_members"], ["101", "102"])
		self.assertEqual(config["group_member_names"], {"101": "Sam Learner", "102": "Sia Learner"})
		self.assertIn("contribution.csv", config["submission_files"])
		self.assertEqual(
			out.read(f"{self.group_assignment}/.assets/config.sum").decode().strip(),
			hashlib.sha256(out.read(f"{self.group_assignment}/.assets/config.json")).hexdigest(),
		)
		self.assertEqual(
			out.read(f"{self.group_assignment}/contribution.csv").decode(),
			"roll_number,name,contribution\n101,Sam Learner,\n102,Sia Learner,\n",
		)

	def test_a_kit_archive_must_carry_the_groups_contributions(self):
		self.form_groups()
		group = gw.group_of(self.group_assignment, self.student)

		def archive(text):
			return patch(
				"lms.lms.assignment_kit.kit.read_archive", return_value=[("contribution.csv", text.encode())]
			)

		with archive("roll_number,name,contribution\n101,Sam,Code\n"):
			with self.assertRaisesRegex(
				frappe.ValidationError, r"contribution.csv has no line for: .* \(102\)"
			):
				gw.read_contributions(group, "/private/files/x.zip")
		with archive("roll_number,name,contribution\n101,Sam,Code\n102,Sia,\n"):
			with self.assertRaisesRegex(frappe.ValidationError, r"Fill in contribution.csv: .* \(102\)"):
				gw.read_contributions(group, "/private/files/x.zip")
		with archive("roll_number,name,contribution\n101,Sam,Code\n999,Raj,Docs\n"):
			with self.assertRaisesRegex(frappe.ValidationError, "members have changed"):
				gw.read_contributions(group, "/private/files/x.zip")
		with archive("roll_number,name,contribution\n101,Sam,Code\n102,Sia,Tests\n"):
			self.assertEqual(
				gw.read_contributions(group, "/private/files/x.zip"),
				{self.student: "Code", self.student2: "Tests"},
			)

	def test_a_group_kit_hand_in_gives_every_member_a_submission(self):
		# submit.py's upload, as attach_group_archive makes it: the group-mates' own
		# submissions hold no file, so the kit's submit.py-only rule must let them be.
		frappe.db.set_value(ASSIGNMENT, self.group_assignment, "type", "Assignment Kit")
		self.form_groups()
		group = gw.group_of(self.group_assignment, self.student)
		self.as_user(
			self.student,
			gw._hand_in,
			group,
			{self.student: "Code", self.student2: "Tests"},
			{},
			{"attached_by_submit_py": True},
		)
		self.assertEqual(
			set(frappe.get_all(SUBMISSION, {"assignment": self.group_assignment}, pluck="member")),
			{self.student, self.student2},
		)

	def test_group_mates_review_the_groups_kit_archive_as_learners(self):
		from lms.lms.archive_review import _readable_archive
		from lms.lms.submission_access import is_learner_view

		frappe.db.set_value(ASSIGNMENT, self.group_assignment, "type", "Assignment Kit")
		self.form_groups()
		group = gw.group_of(self.group_assignment, self.student)
		work = self.as_user(
			self.student,
			gw._hand_in,
			group,
			{self.student: "Code", self.student2: "Tests"},
			{},
			{"attached_by_submit_py": True},
		)
		frappe.db.set_value(SUBMISSION, work, "assignment_attachment", "/private/files/work.tar.zst")
		doc = self.as_user(self.student2, _readable_archive, work)  # the captain's, read by a group-mate
		self.assertTrue(is_learner_view(doc, self.student2))  # a learner's view: no downloads
		self.assertFalse(is_learner_view(doc, self.instructor))
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.student3, _readable_archive, work)  # another group
		self.assertEqual(
			self.as_user(self.student2, gw.get_group_work, self.group_assignment)["work_submission"], work
		)
