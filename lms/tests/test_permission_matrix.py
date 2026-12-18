"""Every cell of PERMISSIONS.md, on every path its table lists.

The tables are read from the document itself, so the document and this test can't
drift. Each table has a probe: for one row and one role it says, per path, whether
the path served the read, and whether the change went through (rolled back at once).
A cell is checked as:

- W: every read path serves it and the change goes through;
- R: every read path serves it and the change, where the row has one, is refused;
- ·: no read path serves it and the change is refused;
- H: a read of the work serves it without its marks, a list, count or lookup leaves it
  out, and the change is refused;
- -: skipped.

The test collects every cell that doesn't match and fails with all of them, one line
each: "file / Frz / G / find_file_by_url: expected ·, got R".
"""

import json
import os
import re
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.utils import add_days, now_datetime, nowdate
from frappe.utils.response import download_private_file
from werkzeug.exceptions import Forbidden

from lms.lms.submission_batch import SUBMISSIONS
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.batch_assessment_helpers import batch_with, set_batch_assessment
from lms.tests.test_assignment_attachment import pdf_bytes

ASSIGNMENT, SUBMISSION, QUIZ = "LMS Assignment", "LMS Assignment Submission", "LMS Quiz"
EXERCISE, GRADING, BATCH = "LMS Programming Exercise", "LMS Batch Grading", "LMS Batch"
LISTS = ("frappe.client.get_list", "frappe.client.get_count", "frappe.client.get_value")
DOC = os.path.join(os.path.dirname(__file__), "..", "..", "PERMISSIONS.md")
EXPLANATION = "Four: two and two make four."
REFUSED = (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError, Forbidden)


def read_tables(path: str = DOC) -> dict:
	"""{key: {row: {role: cell}}} for every "## ... `key`" table of the document."""
	tables, key, header = {}, None, None
	with open(path, encoding="utf-8") as doc:
		for line in doc:
			heading = re.match(r"^## .*`(\w+)`", line)
			if heading:
				key, header = heading.group(1), None
				tables[key] = {}
				continue
			if line.startswith("## "):
				key = None
			if not key or not line.startswith("|"):
				continue
			cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
			if header is None:
				header = cells[1:]
			elif not set(cells[0]) <= {"-"}:
				tables[key][cells[0]] = dict(zip(header, cells[1:], strict=True))
	return tables


class TestPermissionMatrix(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		h = frappe.generate_hash(length=6)
		user = cls._create_user
		learner = ["LMS Student"]
		cls.users = {
			"L": user(f"pm-l-{h}@example.com", "Lia", "Learner", learner).name,
			"G": user(f"pm-g-{h}@example.com", "Gus", "Mate", learner).name,
			"C": user(f"pm-c-{h}@example.com", "Cam", "Class", learner).name,
			"T": user(f"pm-t-{h}@example.com", "Tia", "Grader", ["Batch Evaluator"]).name,
			"T'": user(f"pm-t2-{h}@example.com", "Ted", "Grader", ["Batch Evaluator"]).name,
			"I": user(f"pm-i-{h}@example.com", "Ivy", "Teach", ["Course Creator"]).name,
			"I'": user(f"pm-i2-{h}@example.com", "Ian", "Teach", ["Course Creator"]).name,
			"M": user(f"pm-m-{h}@example.com", "Mo", "Derator", ["Moderator"]).name,
			"O": user(f"pm-o-{h}@example.com", "Oli", "Other", learner).name,
			"Guest": "Guest",
		}
		u = cls.users
		for key, roll in (("L", "PM1"), ("G", "PM2"), ("C", "PM3")):
			frappe.db.set_value("User", u[key], "roll_number", f"{roll}-{h}")

		# B: a group assignment, a quiz and an exercise; B': another course's batch.
		assignment = cls._create_assignment(f"PM Group Work {h}")
		assignment.update({"group_work": 1, "max_group_marks": 8, "max_individual_marks": 2, "type": "PDF"})
		assignment.save()
		cls.assignment = assignment.name
		cls.batch = batch_with(
			cls.assignment, [u["L"], u["G"], u["C"]], f"PM Batch {h}", u["I"], graders=[u["T"]]
		)
		other = cls._create_assignment(f"PM Other Work {h}").name
		cls.other_batch = batch_with(other, [u["O"]], f"PM Other Batch {h}", u["I'"], graders=[u["T'"]])
		for batch in (cls.batch, cls.other_batch):
			frappe.db.set_value(
				BATCH,
				batch,
				{"published": 0, "start_date": add_days(nowdate(), -60), "end_date": add_days(nowdate(), 30)},
			)
		cls.quiz = cls._quiz(h)
		cls.exercise = cls._exercise(h)
		ungraded = cls._create_assignment(f"PM Practice {h}")
		ungraded.grade_assignment = 0
		ungraded.save()
		cls.ungraded = ungraded.name
		doc = frappe.get_doc(BATCH, cls.batch)
		doc.append("assessment", {"assessment_type": QUIZ, "assessment_name": cls.quiz})
		doc.append("assessment", {"assessment_type": EXERCISE, "assessment_name": cls.exercise})
		doc.append("assessment", {"assessment_type": ASSIGNMENT, "assessment_name": cls.ungraded})
		doc.save()
		cls.self_graded = cls._self_graded_work()

		cls._form_groups(h)
		cls.submission, cls.file_url = cls._hand_in("L", {u["L"]: "Wrote it", u["G"]: "Checked it"})
		cls._hand_in("C", {u["C"]: "All of it"})
		cls.live_class = cls._offline_class()
		cls.topic = (
			frappe.get_doc(
				{
					"doctype": "Discussion Topic",
					"title": "PM",
					"reference_doctype": BATCH,
					"reference_docname": cls.batch,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		frappe.get_doc({"doctype": GRADING, "batch": cls.batch}).insert(ignore_permissions=True)
		frappe.db.commit()

	@classmethod
	def _quiz(cls, h):
		question = frappe.get_doc(
			{
				"doctype": "LMS Question",
				"question": f"What is 2+2? {h}",
				"type": "Choices",
				"option_1": "Three",
				"option_2": "Four",
				"is_correct_2": 1,
				"explanation_2": EXPLANATION,
			}
		).insert()
		cls.question = question.name
		quiz = frappe.get_doc({"doctype": QUIZ, "title": f"PM Quiz {h}", "passing_percentage": 50})
		quiz.append("questions", {"question": question.name, "marks": 5})
		return quiz.insert().name

	@classmethod
	def _exercise(cls, h):
		return (
			frappe.get_doc(
				{
					"doctype": EXERCISE,
					"title": f"PM Exercise {h}",
					"language": "Python",
					"problem_statement": "<p>Add two integers.</p>",
					"test_cases": [
						{"input": "2 3", "expected_output": "5", "hidden": 0},
						{"input": "0 0", "expected_output": "0", "hidden": 1},
					],
				}
			)
			.insert()
			.name
		)

	@classmethod
	def _self_graded_work(cls):
		"""L's work in B that no person grades: a choice quiz (scored at submit), a
		programming exercise (graded on the server) and an ungraded assignment."""
		rows = {
			"Choice quiz": {
				"doctype": "LMS Quiz Submission",
				"quiz": cls.quiz,
				"score": 5,
				"percentage": 100,
			},
			"Exercise": {
				"doctype": "LMS Programming Exercise Submission",
				"exercise": cls.exercise,
				"status": "Passed",
				"code": "print(5)",
			},
			"Ungraded assignment": {
				"doctype": SUBMISSION,
				"assignment": cls.ungraded,
				"status": "Not Applicable",
				"answer": "<p>Done.</p>",
			},
		}
		out = {}
		for row, fields in rows.items():
			learner = cls.users["L"]
			doc = frappe.get_doc({**fields, "member": learner, "batch": cls.batch})
			doc.db_insert()  # as it stands once handed in; how it got there is other tests' business
			frappe.db.set_value(doc.doctype, doc.name, "owner", learner, update_modified=False)
			out[row] = (doc.doctype, doc.name)
		return out

	@classmethod
	def _form_groups(cls, h):
		from lms.lms.group_work import upload_groups_csv

		csv = "roll_number,name,group,captain\n" + "\n".join(
			(f"PM1-{h},Lia,Team A,yes", f"PM2-{h},Gus,Team A,", f"PM3-{h},Cam,Team B,yes")
		)
		frappe.set_user(cls.users["I"])
		try:
			upload_groups_csv(cls.batch, cls.assignment, csv)
		finally:
			frappe.set_user("Administrator")

	@classmethod
	def _hand_in(cls, key, contributions):
		from lms.lms.group_work import submit_group_work

		frappe.set_user(cls.users[key])
		try:
			# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
			file = frappe.get_doc(
				{"doctype": "File", "file_name": f"work-{key}.pdf", "is_private": 1, "content": pdf_bytes()}
			).insert(ignore_permissions=True)
			name = submit_group_work(cls.assignment, json.dumps(contributions), attachment=file.file_url)
		finally:
			frappe.set_user("Administrator")
		return name, file.file_url

	@classmethod
	def _offline_class(cls):
		from lms.lms.offline_class import create_offline_class

		frappe.set_user(cls.users["I"])
		try:
			with patch("lms.lms.doctype.lms_live_class.lms_live_class.LMSLiveClass.create_calendar_event"):
				return create_offline_class(
					cls.batch, "PM Class", add_days(nowdate(), -1), "10:00", 60, "Asia/Kolkata"
				)["name"]
		finally:
			frappe.set_user("Administrator")

	# --- states ------------------------------------------------------------------------

	def set_state(self, state: str) -> None:
		"""Run, Held, End or Frz, from any other."""
		frappe.set_user("Administrator")
		frappe.db.set_value(GRADING, {"batch": self.batch}, "frozen", int(state == "Frz"))
		end = add_days(nowdate(), -1 if state == "End" else 30)
		frappe.db.set_value(BATCH, self.batch, "end_date", end)
		frappe.db.set_value(SUBMISSION, {"assignment": self.assignment}, "status", "Pass")
		if state == "Held":
			classmate = frappe.db.get_value(
				SUBMISSION, {"assignment": self.assignment, "member": self.users["C"]}
			)
			frappe.db.set_value(SUBMISSION, classmate, "status", "Not Graded")

	def set_window(self, when: str) -> None:
		"""B's window for the quiz and the exercise: "before", "open" or "closed"."""
		now = now_datetime()
		start, end = {
			"before": (add_days(now, 1), add_days(now, 2)),
			"open": (add_days(now, -1), add_days(now, 1)),
			"closed": (add_days(now, -2), add_days(now, -1)),
		}[when]
		for doctype, name in ((QUIZ, self.quiz), (EXERCISE, self.exercise)):
			set_batch_assessment(self.batch, name, doctype, schedule_start=start, schedule_end=end)

	# --- running a path ----------------------------------------------------------------

	def served(self, user: str, fn) -> bool:
		"""Whether `fn` gives `user` anything: a refusal or an empty answer is no."""
		frappe.set_user(user)
		try:
			return bool(fn())
		except REFUSED:
			return False
		finally:
			frappe.set_user("Administrator")

	def held_back(self, user: str, path: str, fn) -> bool:
		"""Whether `fn` serves `user` their work with its marks left out; a list: not at all."""
		if path in LISTS:
			return not self.served(user, fn)
		frappe.set_user(user)
		try:
			answer = fn()
		finally:
			frappe.set_user("Administrator")
		if answer.get("assessments"):  # get_my_marks
			held = [row["row"] for row in answer["assessments"] if row["held"]]
			return bool(held) and all(answer["marks"][row]["obtained"] is None for row in held)
		return answer.get("status") == "Awaiting results" and not any(
			answer.get(field) for field in ("obtained_marks", "comments", "rubric_scores", "evaluator")
		)

	def changed(self, user: str, fn) -> bool:
		"""Whether `fn` goes through for `user`; whatever it did is rolled back."""
		frappe.db.savepoint("permission_matrix")
		frappe.set_user(user)
		try:
			fn()
			return True
		except REFUSED:
			return False
		finally:
			frappe.set_user("Administrator")
			frappe.db.rollback(save_point="permission_matrix")

	# --- the probes: {path: read fn}, and the change fn or None, per table and row ----

	def probe_batch(self, row):
		from frappe.client import get, get_list, set_value

		from lms.lms.utils import get_batch_details

		self.set_state(row)
		b = self.batch
		reads = {
			"get_batch_details": lambda: get_batch_details(b),
			"frappe.client.get": lambda: get(BATCH, b),
			"frappe.client.get_list": lambda: [
				r for r in get_list(BATCH, filters={"name": b}) if r["name"] == b
			],
		}
		return reads, lambda: set_value(BATCH, b, "description", "Changed by the permission matrix")

	def probe_delete(self, row):
		from frappe.client import delete

		self.set_state(row)
		return {}, lambda: delete(BATCH, self.batch)

	def probe_archive(self, row):
		from lms.lms.gradebook import archive_path, download_batch_archive

		self.set_state(row)
		path = archive_path("pm-archive.zip")
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "wb") as archive:
			archive.write(b"PK")
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		frappe.db.set_value(
			GRADING, {"batch": self.batch}, {"archive": "pm-archive.zip", "archive_status": "Ready"}
		)

		def download():
			with patch("frappe.utils.response.send_private_file", return_value=True):
				return download_batch_archive(self.batch)

		return {"download_batch_archive": download}, None

	def _submission_reads(self, name):
		from frappe.api.v1 import read_doc
		from frappe.client import get, get_count, get_list, get_value

		return {
			"frappe.client.get": lambda: get(SUBMISSION, name),
			"frappe.client.get_list": lambda: get_list(SUBMISSION, filters={"name": name}),
			"frappe.client.get_count": lambda: get_count(SUBMISSION, filters={"name": name}),
			"frappe.client.get_value": lambda: get_value(SUBMISSION, "name", {"name": name}),
			"/api/resource": lambda: read_doc(SUBMISSION, name),
		}

	def probe_submission(self, row):
		from lms.lms.grading import grade_submission

		self.set_state(row)
		name = self.submission
		return self._submission_reads(name), lambda: grade_submission(
			name, obtained_marks=7, comments="<p>Again.</p>"
		)

	def probe_self_graded(self, row):
		from frappe.api.v1 import read_doc
		from frappe.client import get, get_list, set_value

		kind, state = row.split(", ")
		self.set_state(state)
		doctype, name = self.self_graded[kind]
		reads = {
			"frappe.client.get": lambda: get(doctype, name),
			"frappe.client.get_list": lambda: get_list(doctype, filters={"name": name}),
			"/api/resource": lambda: read_doc(doctype, name),
		}
		return reads, lambda: set_value(doctype, name, "modified_by", frappe.session.user)

	def probe_file(self, row):
		self.set_state(row)
		url = self.file_url
		reads = {
			"find_file_by_url": lambda: find_file_by_url(url) is not None,
			"download_private_file": lambda: self.downloads(url),
		}
		return reads, None

	@staticmethod
	def downloads(url):
		"""download_private_file's decision; sending the file needs a live request."""
		with patch("frappe.utils.response.send_private_file", return_value=True):
			return download_private_file(url)

	def probe_group_work(self, row):
		from lms.lms.group_work import get_group_work

		self.set_state(row)
		return {"get_group_work": lambda: get_group_work(self.assignment).get("attachment")}, None

	def probe_marks(self, row):
		from lms.lms import gradebook

		what, state = row.split(", ")
		self.set_state(state)
		b = self.batch
		if what == "My marks":
			return {"get_my_marks": lambda: gradebook.get_my_marks(b)}, None
		assessment_row = frappe.db.get_value(
			"LMS Assessment", {"parent": b, "assessment_name": self.assignment}
		)
		reads = {
			"get_gradebook_setup": lambda: gradebook.get_gradebook_setup(b),
			"get_assessment_marks": lambda: gradebook.get_assessment_marks(b, assessment_row) is not None,
		}
		return reads, None

	CONTENT_WINDOW = {"L before": "before", "L open": "open", "L closed": "closed"}

	def probe_content(self, row, role):
		from lms.lms.api import get_programming_exercise
		from lms.lms.utils import get_quiz_with_questions

		row, _, state = row.partition(", ")
		self.set_state(state or "Run")
		self.set_window(self.CONTENT_WINDOW.get(role, "open"))
		quiz, question = self.quiz, self.question

		def questions():
			return get_quiz_with_questions(quiz).get("questions_by_name", {}).get(question)

		if row == "Questions":
			return {"get_quiz_with_questions": questions}, None
		if row == "Answer key":
			return {
				"get_quiz_with_questions": lambda: (questions() or {}).get("explanation_2") == EXPLANATION
			}, None
		hidden = lambda: get_programming_exercise(self.exercise)["test_cases"][1]["expected_output"] == "0"  # noqa: E731
		return {"get_programming_exercise": hidden}, None

	def probe_settings(self, row):
		from frappe.client import set_value

		from lms.lms.batch_assessment import get_batch_assessment_settings, save_batch_assessment_setting

		what, state = row.split(", ")
		self.set_state(state)
		self.set_window("open")
		b, quiz, assignment = self.batch, self.quiz, self.assignment
		reads = {"get_batch_assessment_settings": lambda: get_batch_assessment_settings(b)}
		if what == "Unfreeze":
			grading = frappe.db.get_value(GRADING, {"batch": b})
			return {}, lambda: set_value(GRADING, grading, "frozen", 0)
		start = add_days(now_datetime(), -1)
		later = str(add_days(now_datetime(), 3))
		if what == "An open assessment's close":
			change = lambda: save_batch_assessment_setting(b, QUIZ, quiz, schedule_end=later)  # noqa: E731
		else:
			change = lambda: save_batch_assessment_setting(  # noqa: E731
				b,
				ASSIGNMENT,
				assignment,
				evaluators=json.dumps([self.users["T"]]),
				schedule_start=str(start),
				schedule_end=later,
			)
		return reads, change

	def probe_discussion(self, row):
		from lms.lms.utils import get_discussion_topics

		self.set_state(row)
		b, topic = self.batch, self.topic
		reads = {"get_discussion_topics": lambda: get_discussion_topics(BATCH, b) is not None}
		return reads, lambda: frappe.get_doc(
			{"doctype": "Discussion Reply", "topic": topic, "reply": "<p>Hi</p>"}
		).insert()

	def probe_attendance(self, row):
		from lms.lms.minute_paper import attendance_close
		from lms.lms.offline_class import get_my_attendance, get_offline_attendance, save_offline_attendance

		what, state = row.split(", ")
		self.set_state(state)
		if what == "My attendance":
			return {"get_my_attendance": lambda: get_my_attendance(self.batch)}, None
		c = self.live_class
		reads = {"get_offline_attendance": lambda: get_offline_attendance(c)}
		mate = self.users["G"]

		def change():
			# G marked present beforehand, past every check (rolled back with the rest): unticking
			# G is then a real delete, which only a refusal stops; so is closing QR marking
			frappe.get_doc(
				{"doctype": "LMS Live Class Participant", "live_class": c, "member": mate}
			).db_insert()
			attendance_close(c)
			save_offline_attendance(c, json.dumps([mate]), present=0)

		return reads, change

	# --- the test ----------------------------------------------------------------------

	def test_deleting_a_frozen_batch_takes_everything_of_it(self):
		"""Its instructor deletes the frozen batch: no row anywhere still names it, its
		classes or its submissions. Rolled back."""
		from frappe.client import delete

		from lms.lms.exercise_grading import HIDDEN_OUTPUT, save_hidden_outputs

		self.set_state("Frz")
		batch, u = self.batch, self.users
		frappe.db.savepoint("pm_delete")
		try:
			# an exercise submission with its staff-only hidden-case outputs (System Manager's)
			run = frappe.get_doc(
				{
					"doctype": "LMS Programming Exercise Submission",
					"exercise": self.exercise,
					"member": u["L"],
					"batch": batch,
					"code": "print(0)",
				}
			)
			run.flags.ignore_validate = True
			run.db_insert()
			save_hidden_outputs(run.name, {"1": "0"})
			classes = frappe.get_all("LMS Live Class", {"batch_name": batch}, pluck="name")
			submissions = {d: frappe.get_all(d, {"batch": batch}, pluck="name") for d in SUBMISSIONS}
			self.assertTrue(classes and submissions[SUBMISSION] and frappe.db.exists(HIDDEN_OUTPUT, run.name))
			frappe.set_user(u["I"])
			delete(BATCH, batch)
			frappe.set_user("Administrator")
			left = {
				doctype: frappe.db.count(doctype, {field: ["in", names]})
				for doctype, field, names in [
					(BATCH, "name", [batch]),
					*[
						(d, "batch", [batch])
						for d in (
							"LMS Batch Enrollment",
							"LMS Assignment Group",
							"LMS Deadline Exemption",
							"LMS Batch Assessment Setting",
							GRADING,
							"LMS Closing Notice",
							"LMS External Assessment",
							*SUBMISSIONS,
						)
					],
					("LMS Live Class", "name", classes),
					*[
						(d, "live_class", classes)
						for d in (
							"LMS Live Class Participant",
							"Attendance Log",
							"Minute Paper Response",
							"Minute Paper Feedback",
						)
					],
					("Discussion Topic", "reference_docname", [batch]),
					("File", "file_url", [self.file_url]),
					*[("LMS Held Notification", "reference_name", names) for names in submissions.values()],
					(HIDDEN_OUTPUT, "submission", [run.name]),
				]
				if frappe.db.table_exists(doctype)
			}
			self.assertEqual({k: v for k, v in left.items() if v}, {})
		finally:
			frappe.set_user("Administrator")
			frappe.db.rollback(save_point="pm_delete")
			frappe.db.after_commit.reset()

	def test_running_batch_with_work_cant_be_deleted(self):
		from frappe.client import delete

		self.set_state("Run")
		for who in ("I", "M"):
			frappe.set_user(self.users[who])
			try:
				with self.assertRaises((frappe.PermissionError, frappe.LinkExistsError), msg=who):
					delete(BATCH, self.batch)
			finally:
				frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists(BATCH, self.batch))

	def observe(self, table, row, role):
		"""[(path, expected, got)] for the cell's mismatches."""
		probe = getattr(self, f"probe_{table}")
		reads, change = probe(row, role) if table == "content" else probe(row)
		user = self.users.get(role) or self.users["L"]  # content: "L before" and the like are L
		return reads, change, user

	def test_every_cell(self):
		tables = read_tables()
		self.assertEqual(
			set(tables),
			{
				"batch",
				"delete",
				"archive",
				"submission",
				"self_graded",
				"group_work",
				"file",
				"marks",
				"content",
				"settings",
				"discussion",
				"attendance",
			},
		)
		mismatches, checked = [], 0
		for table, rows in tables.items():
			for row, cells in rows.items():
				for role, cell in cells.items():
					if cell == "-":
						continue
					reads, change, user = self.observe(table, row, role)
					want_read = cell in ("R", "W")
					for path, fn in reads.items():
						checked += 1
						if cell == "H":
							if not self.held_back(user, path, fn):
								mismatches.append(f"{table} / {row} / {role} / {path}: marks not held back")
							continue
						got = self.served(user, fn)
						if got != want_read:
							mismatches.append(
								f"{table} / {row} / {role} / {path}: expected {cell}, got {'R' if got else '·'}"
							)
					if change:
						checked += 1
						reads, change, user = self.observe(
							table, row, role
						)  # the reads left the state as set
						got = self.changed(user, change)
						if got != (cell == "W"):
							mismatches.append(
								f"{table} / {row} / {role} / change: expected {cell}, got {'W' if got else 'no change'}"
							)
		self.assertGreater(checked, 300)
		self.assertFalse(
			mismatches, f"{len(mismatches)} of {checked} checks differ:\n" + "\n".join(mismatches)
		)
