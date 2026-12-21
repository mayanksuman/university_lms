import base64
import json
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms.doctype.lms_question.lms_question import serve_question_resource
from lms.lms.doctype.lms_quiz.lms_quiz import check_answer, submit_quiz
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_quiz_with_questions
from lms.tests.batch_assessment_helpers import batch_with

QUIZ = "LMS Quiz"
SUBMISSION = "LMS Quiz Submission"
EXPLANATION = "Four: two and two make four."


class TestQuizReview(BaseTestUtils):
	"""lms/lms/quiz_review.py: a learner gets marks only while attempts remain, and nothing
	checked live; the submit that uses their last attempt returns a review of it, once,
	when "Show answers" is on."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		h = frappe.generate_hash(length=6)
		user = cls._create_user
		cls.instructor = user(f"qr-ins-{h}@example.com", "Ivy", "Teach", ["Course Creator"]).name
		cls.student = user(f"qr-stu-{h}@example.com", "Sia", "Learn", ["LMS Student"]).name
		cls.question = cls._question(
			f"What is 2+2? {h}",
			type="Choices",
			option_1="Three",
			is_correct_1=0,
			option_2="Four",
			is_correct_2=1,
			explanation_2=EXPLANATION,
		)
		cls.essay = cls._question(f"Explain addition. {h}", type="Open Ended")
		cls.quiz = cls._quiz(f"Review Quiz {h}", [cls.question])
		cls.essays = cls._quiz(f"Review Open Quiz {h}", [cls.essay])
		cls.batch = batch_with(cls.quiz, [cls.student], f"Review Batch {h}", cls.instructor, doctype=QUIZ)
		course = frappe.db.get_value("Batch Course", {"parent": cls.batch}, "course")
		cls._create_enrollment(cls.student, course)
		cls._place_in_lesson(course, QUIZ, cls.essays)
		batch = frappe.get_doc("LMS Batch", cls.batch)  # graded in the batch too
		batch.append("assessment", {"assessment_type": QUIZ, "assessment_name": cls.essays})
		batch.save()
		# A practice quiz in a lesson that no batch lists: it acts as upstream's.
		cls.practice = cls._quiz(f"Practice Quiz {h}", [cls.question])
		cls._place_in_lesson(course, QUIZ, cls.practice)
		cls.practice_essay = cls._quiz(f"Practice Open Quiz {h}", [cls.essay])
		cls._place_in_lesson(course, QUIZ, cls.practice_essay)

	@classmethod
	def _question(cls, text, **values):
		doc = frappe.new_doc("LMS Question")
		doc.update({"question": text, **values})
		doc.save()
		return doc.name

	@classmethod
	def _quiz(cls, title, questions):
		quiz = frappe.new_doc(QUIZ)
		quiz.update({"title": title, "passing_percentage": 50, "show_answers": 1, "max_attempts": 2})
		for question in questions:
			quiz.append("questions", {"question": question, "marks": 5})
		quiz.save()
		return quiz.name

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		for quiz in (self.quiz, self.essays, self.practice):
			self._set(quiz, show_answers=1, max_attempts=2)
			frappe.db.delete(SUBMISSION, {"quiz": quiz, "member": self.student})

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _set(self, quiz, **values):
		frappe.db.set_value(QUIZ, quiz, values)
		frappe.clear_document_cache(QUIZ, quiz)

	def _submit(self, answer="Three", quiz=None):
		if quiz == self.essays:
			results = [{"question_name": self.essay, "answer": ["<p>Counting on.</p>"]}]
		else:
			results = [{"question_name": self.question, "answer": [answer]}]
		frappe.set_user(self.student)
		try:
			return submit_quiz(quiz or self.quiz, json.dumps(results))
		finally:
			frappe.set_user("Administrator")

	# --- the review --------------------------------------------------------------------

	def test_marks_only_while_attempts_remain(self):
		result = self._submit()
		self.assertIsNone(result["review"])
		self.assertEqual(result["answers"], [])  # not even which were right
		self.assertEqual((result["correct"], result["wrong"]), (0, 1))

	def test_the_last_attempt_returns_its_review(self):
		self._submit("Four")
		result = self._submit("Three")
		(row,) = result["review"]
		self.assertEqual((row["answer"], row["is_correct"], row["marks"]), ("Three", False, 0))
		options = {option["text"]: option for option in row["options"]}
		self.assertTrue(options["Three"]["chosen"])
		self.assertFalse(options["Three"]["correct"])
		self.assertTrue(options["Four"]["correct"])
		self.assertFalse(options["Four"]["chosen"])
		self.assertEqual(options["Four"]["explanation"], EXPLANATION)

	def test_no_review_with_show_answers_off(self):
		self._set(self.quiz, show_answers=0)
		self._submit()
		self.assertIsNone(self._submit()["review"])

	def test_no_review_without_an_attempt_limit(self):
		self._set(self.quiz, max_attempts=0)
		for _ in range(3):
			self.assertIsNone(self._submit()["review"])

	def test_an_open_ended_quiz_keeps_show_answers_on_save(self):
		quiz = frappe.get_doc(QUIZ, self.essays)
		quiz.show_answers = 1
		quiz.save()
		self.assertEqual(frappe.db.get_value(QUIZ, self.essays, "show_answers"), 1)

	def test_an_open_ended_quizs_review_has_no_marks(self):
		self._submit(quiz=self.essays)
		result = self._submit(quiz=self.essays)
		self.assertTrue(result["is_open_ended"])
		(essay,) = result["review"]  # graded by hand: no marks yet
		self.assertIsNone(essay["is_correct"])
		self.assertIsNone(essay["marks"])
		self.assertIn("Counting on.", essay["answer"])

	# --- a diagram in an explanation --------------------------------------------------

	def _diagram(self):
		"""A private image cited only by the correct option's explanation, as the explanation
		of a worked answer would be; the explanation is put back afterwards. The practice
		quiz that shares the question shows no answers here, so it opens nothing."""
		self._set(self.practice, show_answers=0)
		png = base64.b64decode(
			"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
		)
		image = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"worked_{frappe.generate_hash(length=6)}.png",
				"is_private": 1,
				"content": png + frappe.generate_hash().encode(),
			}
		).insert(ignore_permissions=True)
		owner = frappe.db.get_value("LMS Question", self.question, "owner")
		frappe.db.set_value("File", image.name, "owner", owner)
		explanation = f'{EXPLANATION} <img src="{image.file_url}">'
		frappe.db.set_value("LMS Question", self.question, "explanation_2", explanation)
		self.addCleanup(frappe.db.set_value, "LMS Question", self.question, "explanation_2", EXPLANATION)
		return image.file_url

	def _served(self, file_url):
		frappe.set_user(self.student)
		try:
			with patch(
				"lms.lms.doctype.course_lesson.course_lesson._serve_private_file", return_value="bytes"
			):
				serve_question_resource(file_url)
			return True
		except frappe.PermissionError:
			return False
		finally:
			frappe.set_user("Administrator")

	def test_the_reviews_diagram_loads_and_only_then(self):
		file_url = self._diagram()
		self.assertFalse(self._served(file_url))  # before any attempt
		self._submit("Four")
		self.assertFalse(self._served(file_url))  # attempts remain: marks only
		(row,) = self._submit("Three")["review"]
		(right,) = [option for option in row["options"] if option["correct"]]
		self.assertIn("serve_question_resource", right["explanation"])  # the review cites it
		self.assertTrue(self._served(file_url))  # and its page loads it

		# The review is shown once: an hour on, the diagram is refused again.
		last = frappe.get_all(SUBMISSION, {"quiz": self.quiz, "member": self.student}, pluck="name")
		for name in last:
			frappe.db.set_value(SUBMISSION, name, "creation", add_to_date(now_datetime(), hours=-2))
		self.assertFalse(self._served(file_url))

	def test_no_diagram_without_a_review(self):
		file_url = self._diagram()
		self._set(self.quiz, show_answers=0)
		self._submit()
		self._submit()
		self.assertFalse(self._served(file_url))

	# --- nothing live ------------------------------------------------------------------

	def _payload(self, user, quiz=None):
		frappe.set_user(user)
		try:
			data = get_quiz_with_questions(quiz or self.quiz)
		finally:
			frappe.set_user("Administrator")
		row = data["questions_by_name"].get(self.question) or {}
		return bool(data["quiz"]["show_answers"]), row.get("explanation_2") == EXPLANATION

	def test_a_learner_checks_nothing_live(self):
		for quiz in (self.quiz, self.essays):  # graded in the batch
			self.assertEqual(self._payload(self.student, quiz), (False, False))
		frappe.set_user(self.student)
		try:
			with self.assertRaises(frappe.PermissionError):
				check_answer(self.quiz, self.question, "Choices", json.dumps(["Four"]))
		finally:
			frappe.set_user("Administrator")

	def test_staff_see_the_stored_setting(self):
		self.assertEqual(self._payload(self.instructor), (True, True))

	# --- a practice quiz no batch lists: as upstream ------------------------------------

	def _check_live(self, quiz):
		frappe.set_user(self.student)
		try:
			return check_answer(quiz, self.question, "Choices", json.dumps(["Four"]))
		finally:
			frappe.set_user("Administrator")

	def test_a_practice_quiz_checks_live_with_show_answers(self):
		self.assertEqual(self._payload(self.student, self.practice), (True, True))
		self.assertTrue(self._check_live(self.practice))

	def test_a_practice_quiz_without_show_answers_checks_nothing(self):
		self._set(self.practice, show_answers=0)
		self.assertEqual(self._payload(self.student, self.practice), (False, False))
		with self.assertRaises(frappe.PermissionError):
			self._check_live(self.practice)

	def test_a_spent_practice_attempt_opens_the_explanations(self):
		self._set(self.practice, show_answers=0)
		self._submit("Three", quiz=self.practice)
		self.assertEqual(self._payload(self.student, self.practice), (False, True))

	def test_a_practice_quiz_says_which_were_right_and_has_no_review(self):
		first = self._submit("Three", quiz=self.practice)
		last = self._submit("Four", quiz=self.practice)
		for result in (first, last):
			self.assertTrue(result["answers"])  # upstream: which were right, every attempt
			self.assertIsNone(result["review"])

	def test_an_open_ended_practice_quiz_checks_nothing(self):
		# Upstream turns "Show answers" off when an open-ended quiz is saved.
		self._set(self.practice_essay, show_answers=1)
		self.assertEqual(self._payload(self.student, self.practice_essay), (False, False))

	# --- the stored submission ---------------------------------------------------------

	def _stored_row(self, user):
		self._submit("Four")
		name = frappe.db.get_value(SUBMISSION, {"quiz": self.quiz, "member": self.student})
		frappe.set_user(user)
		try:
			return frappe.call("frappe.client.get", doctype=SUBMISSION, name=name)["result"][0]
		finally:
			frappe.set_user("Administrator")

	def test_a_learner_reads_their_answers_but_not_which_were_right(self):
		row = self._stored_row(self.student)
		self.assertEqual(row.get("answer"), "Four")
		# Removed by permlevel; a Check or Float the reader can't see comes back as 0.
		self.assertFalse(row.get("is_correct"))
		self.assertFalse(row.get("marks"))

	def test_staff_read_which_were_right(self):
		row = self._stored_row(self.instructor)
		self.assertEqual((row.get("is_correct"), row.get("marks")), (1, 5))
