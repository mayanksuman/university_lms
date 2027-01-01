"""Every cell of PERMISSIONS.md, on every path its table lists."""

import os
import re
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.utils import add_days, add_to_date, now_datetime, nowdate

from lms.lms import batch_archive, gradebook
from lms.lms.batch_assessment import get_batch_assessment_settings, save_batch_assessment_setting
from lms.lms.batch_record import get_record_sheets
from lms.lms.batches.details import get_batch_details
from lms.lms.discussions.threads import get_replies, get_topics, post_reply
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import get_submission
from lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission import (
	get_exercise,
)
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions
from lms.lms.group_work.marks import grade_group
from lms.lms.learner_access import can_read, get_readable_list
from lms.lms.offline_class import (
	create_offline_class,
	get_my_attendance,
	get_offline_attendance,
	save_offline_attendance,
)
from lms.lms.result_release import HELD_STATUS, MARK_FIELDS
from lms.lms.roles import Role
from lms.tests.test_assignment_attachment import make_pdf
from lms.tests.test_group_work import ASSIGNMENT, SUBMISSION, GroupWorkCase

BATCH, QUIZ, EXERCISE = "LMS Batch", "LMS Quiz", "LMS Programming Exercise"
PAGE = os.path.join(os.path.dirname(__file__), "..", "..", "PERMISSIONS.md")
REFUSED = (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError)


def read_tables() -> dict[str, dict[str, dict[str, str]]]:
	"""{table: {row: {person: cell}}} for each "## ... `table`" of the page."""
	tables = {}
	with open(PAGE, encoding="utf-8") as page:
		for section in re.split(r"^## ", page.read(), flags=re.M):
			if key := re.match(r".*`(\w+)`\n", section):
				lines = [
					[cell.strip() for cell in line.strip("|").split("|")]
					for line in section.splitlines()
					if line.startswith("|")
				]
				people = lines[0][1:]
				tables[key[1]] = {row: dict(zip(people, cells, strict=True)) for row, *cells in lines[2:]}
	return tables


class TestPermissionsPage(GroupWorkCase):
	def setUp(self):
		super().setUp()
		other_instructor = self._user("Other Instructor", Role.INSTRUCTOR)
		outsider = self._user("Outsider")
		self.people = {
			"L": self.sam,
			"G": self.sia,
			"C": self.sol,
			"T": self.ta,
			"T'": self.other_ta,
			"I": self.instructor,
			"I'": other_instructor,
			"M": self._user("Moderator", Role.MODERATOR),
			"O": outsider,
			"Guest": "Guest",
		}
		other = self._create_batch(self.course, other_instructor, f"Other {self.batch}", self.other_ta)
		self._create_batch_enrollment(outsider, other.name)
		self.set_up_batch()
		self.set_up_work()

	def set_up_batch(self):
		tag = frappe.generate_hash(length=6)
		self.quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {tag}").name
		exercise = self._create_programming_exercise(f"Exercise {tag}")
		exercise.test_cases[1].hidden = 1
		exercise.save()
		self.exercise = exercise.name
		batch = frappe.get_doc(BATCH, self.batch)
		batch.published = 0
		for doctype, name in ((QUIZ, self.quiz), (EXERCISE, self.exercise)):
			batch.append("assessment", {"assessment_type": doctype, "assessment_name": name})
		batch.save()
		yesterday = add_days(nowdate(), -1)
		self.live_class = self.as_user(
			self.instructor, create_offline_class, self.batch, "C", yesterday, "10:00", 60, "Asia/Kolkata"
		)["name"]
		topic = {"reference_doctype": BATCH, "reference_docname": self.batch, "title": "Hello"}
		self.topic = frappe.get_doc({"doctype": "Discussion Topic", **topic}).insert().name

	def set_up_work(self):
		frappe.db.set_value(ASSIGNMENT, self.assignment, "type", "PDF")
		self.save_groups()
		file = self.as_user(
			self.sam,
			# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
			lambda: frappe.get_doc(
				{"doctype": "File", "file_name": "w.pdf", "is_private": 1, "content": make_pdf()}
			).insert(ignore_permissions=True),
		)
		self.addCleanup(file.delete_file_from_filesystem)
		self.file_url = file.file_url
		self.submission = self.submit(answer=None, assignment_attachment=file.file_url)
		fields = ["status", "obtained_marks", "comments"]
		self.ungraded = frappe.db.get_value(SUBMISSION, self.submission, fields, as_dict=True)
		waiting = frappe.get_doc(
			doctype=SUBMISSION, assignment=self.assignment, member=self.sol, status="Not Graded"
		)
		waiting.name = self.waiting = frappe.generate_hash(length=10)
		waiting.db_insert()
		self.marks = [{"key": row.name, "individual_marks": 1} for row in self.group().members]
		self.own_work = {}
		for kind, field, name in (("Quiz", "quiz", self.quiz), ("Exercise", "exercise", self.exercise)):
			doctype = f"LMS {'Programming ' * (kind == 'Exercise')}{kind} Submission"
			doc = frappe.get_doc({"doctype": doctype, field: name, "member": self.sam, "batch": self.batch})
			doc.name, doc.owner = frappe.generate_hash(length=10), self.sam
			doc.db_insert()
			self.own_work[kind] = (doctype, doc.name)

	def set_state(self, state):
		end = add_days(nowdate(), -1 if state == "End" else 30)
		start = add_days(nowdate(), -60)
		frappe.db.set_value(
			BATCH, self.batch, {"frozen": state == "Frz", "start_date": start, "end_date": end}
		)
		held = state == "Held"
		grade = {"status": "Pass", "obtained_marks": 5, "comments": "Good"} if held else self.ungraded
		frappe.db.set_value(SUBMISSION, self.submission, grade)
		frappe.db.set_value(SUBMISSION, self.waiting, "batch", self.batch if held else None)

	# --- per table: {path: read}, and the change or None ------------------------------

	def probe_batch(self, _row):
		def save():
			batch = frappe.get_doc(BATCH, self.batch)
			batch.description = "Changed"
			batch.save()

		return {"get_batch_details": lambda: get_batch_details(self.batch)}, save

	def probe_delete(self, _row):
		return {}, lambda: frappe.client.delete(BATCH, self.batch)

	def probe_archive(self, _row):
		def download():
			with (
				patch.object(batch_archive, "_is_ready", return_value=True),
				patch.object(batch_archive, "send_private_file"),
			):
				return batch_archive.download_archive(self.batch)

		grading = gradebook.grading_of(self.batch).update({"archive": "a.zip"})
		grading.db_update() if grading.name else grading.db_insert()
		return {
			"download_archive": download,
			"get_record_sheets": lambda: get_record_sheets(self.batch),
		}, None

	def reads_of(self, doctype, name):
		return {
			"can_read": lambda: can_read(doctype, name),
			"get_readable_list": lambda: get_readable_list(doctype, filters={"name": name}, pluck="name"),
		}

	def probe_submission(self, _row):
		return {
			"get_submission": lambda: get_submission(self.submission),
			**self.reads_of(SUBMISSION, self.submission),
		}, lambda: grade_group(self.submission, 5, members=self.marks)

	def probe_self_graded(self, kind):
		return self.reads_of(*self.own_work[kind]), None

	def probe_file(self, _row):
		return {"/private/files": lambda: find_file_by_url(self.file_url)}, None

	def probe_marks(self, what):
		if what == "My marks":
			return {"get_my_marks": lambda: gradebook.get_my_marks(self.batch)}, None
		return {
			"get_gradebook": lambda: gradebook.get_gradebook(self.batch),
			"get_grading": lambda: gradebook.get_grading(self.batch),
		}, None

	def probe_content(self, what):
		if what == "Quiz":
			return {"get_quiz_with_questions": lambda: get_quiz_with_questions(self.quiz)}, None
		if what == "Exercise":
			return {"get_exercise": lambda: get_exercise(self.exercise)}, None
		return {"get_exercise": lambda: get_exercise(self.exercise)["test_cases"][1]["expected_output"]}, None

	def probe_settings(self, _row):
		close = add_to_date(now_datetime(), days=3)
		return {
			"get_batch_assessment_settings": lambda: get_batch_assessment_settings(self.batch)
		}, lambda: save_batch_assessment_setting(self.batch, QUIZ, self.quiz, schedule_end=close)

	def probe_discussion(self, _row):
		def topics():
			return [topic["name"] for topic in get_topics(BATCH, self.batch)]

		return {
			"get_topics": topics,
			"get_replies": lambda: get_replies(self.topic) is not None,
		}, lambda: post_reply(self.topic, "<p>Hi</p>")

	def probe_attendance(self, what):
		if what == "Mine":
			return {"get_my_attendance": lambda: get_my_attendance(self.batch)}, None
		mate = frappe.db.get_value("LMS Batch Enrollment", {"batch": self.batch, "member": self.sia})
		return {
			"get_offline_attendance": lambda: get_offline_attendance(self.live_class)
		}, lambda: save_offline_attendance(self.live_class, [mate], True)

	def is_right(self, cell, answer) -> bool:
		if cell == "H" and isinstance(answer, dict):
			if "marks" in answer:
				(row,) = [row["row"] for row in answer["assessments"] if row["name"] == self.assignment]
				return not answer["marks"][row]
			return answer["status"] == HELD_STATUS and not any(answer[field] for field in MARK_FIELDS)
		return bool(answer) == (cell in "RWH")

	# --- the test ----------------------------------------------------------------------

	def attempt(self, user, fn):
		"""What `fn` gives the user, or False when refused. Whatever it did is undone."""
		frappe.db.savepoint("cell")
		frappe.set_user(user)
		try:
			return fn()
		except REFUSED:
			return False
		finally:
			frappe.set_user("Administrator")
			frappe.db.rollback(save_point="cell")
			frappe.flags.deleting_batch = None
			frappe.clear_document_cache(BATCH, self.batch)
			frappe.clear_messages()

	def test_every_cell(self):
		checked, wrong = 0, []
		for table, rows in read_tables().items():
			for row, cells in rows.items():
				what, _comma, state = row.rpartition(", ")
				self.set_state(state)
				reads, change = getattr(self, f"probe_{table}")(what)
				for person, cell in cells.items():
					if cell == "-":
						continue
					user = self.people[person]
					got = {path: self.is_right(cell, self.attempt(user, fn)) for path, fn in reads.items()}
					if change:
						got["change"] = (self.attempt(user, change) is not False) == (cell == "W")
					checked += len(got)
					wrong += [f"{table} / {row} / {person} / {path}" for path, ok in got.items() if not ok]
		self.assertGreater(checked, 300)
		self.assertEqual(wrong, [], f"{len(wrong)} of {checked} differ from PERMISSIONS.md")
