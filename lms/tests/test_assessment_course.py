"""An assessment's author-picked Course (lms/lms/assessment_course.py): a quiz with a
course belongs to it, and a programming exercise's course, like an assignment's,
gives that course's instructors staff access."""

import frappe

from lms.lms.permissions import can_access_assessment, can_review_submission
from lms.lms.test_helpers import BaseTestUtils

QUIZ = "LMS Quiz"
EXERCISE = "LMS Programming Exercise"


class TestAssessmentCourse(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user = cls._create_user
		cls.teacher_a = user("ac.teacher.a@example.com", "Ada", "Teacher", ["Course Creator"]).name
		cls.teacher_b = user("ac.teacher.b@example.com", "Bea", "Teacher", ["Course Creator"]).name
		cls.learner = user("ac.learner@example.com", "Lia", "Learner", ["LMS Student"]).name
		cls._require_no_moderators(cls.teacher_a, cls.teacher_b, cls.learner)
		cls.course_a = cls._create_course("Assessment Course A", instructor=cls.teacher_a).name
		cls.course_b = cls._create_course("Assessment Course B", instructor=cls.teacher_b).name
		cls.questions = cls._create_quiz_questions()

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _quiz(self, course=None):
		quiz = self._create_quiz(self.questions, f"Course Quiz {frappe.generate_hash(length=6)}")
		if course:
			quiz.course = course
			quiz.save()
		return quiz.name

	def _course_of(self, quiz):
		return frappe.db.get_value(QUIZ, quiz, "course")

	def test_a_quiz_with_a_course_goes_only_into_that_courses_lessons(self):
		quiz = self._quiz(course=self.course_a)
		with self.assertRaisesRegex(frappe.ValidationError, "only that course's lessons"):
			self._place_in_lesson(self.course_b, QUIZ, quiz)
		self._place_in_lesson(self.course_a, QUIZ, quiz)
		self.assertEqual(self._course_of(quiz), self.course_a)

	def test_a_quiz_without_a_course_takes_its_first_lessons(self):
		quiz = self._quiz()
		self._place_in_lesson(self.course_a, QUIZ, quiz)
		self.assertEqual(self._course_of(quiz), self.course_a)
		with self.assertRaisesRegex(frappe.ValidationError, "only that course's lessons"):
			self._place_in_lesson(self.course_b, QUIZ, quiz)

	def test_the_course_cant_move_away_from_lessons_placing_the_quiz(self):
		quiz = self._quiz()
		lesson = self._place_in_lesson(self.course_a, QUIZ, quiz)
		doc = frappe.get_doc(QUIZ, quiz)
		doc.course = self.course_b
		with self.assertRaisesRegex(frappe.ValidationError, "Remove it from them"):
			doc.save()
		# Out of the lesson, the quiz can move; the stale lesson stamp goes with it.
		lesson.reload()
		lesson.content = frappe.as_json({"blocks": []})
		lesson.save()
		doc.reload()
		doc.course = self.course_b
		doc.save()
		self.assertEqual(frappe.db.get_value(QUIZ, quiz, ["course", "lesson"]), (self.course_b, None))

	def test_the_author_sets_and_clears_a_quizs_course(self):
		quiz = self._quiz(course=self.course_a)
		doc = frappe.get_doc(QUIZ, quiz)
		doc.course = None
		doc.save()
		self.assertIsNone(self._course_of(quiz))

	def test_a_programming_exercises_course_lets_its_instructors_in(self):
		exercise = self._create_programming_exercise("Course Exercise")
		self.assertFalse(can_access_assessment(EXERCISE, exercise.name, user=self.teacher_a))
		frappe.db.set_value(EXERCISE, exercise.name, "course", self.course_a)
		self.assertTrue(can_access_assessment(EXERCISE, exercise.name, user=self.teacher_a))
		self.assertFalse(can_access_assessment(EXERCISE, exercise.name, user=self.teacher_b))
		self._create_enrollment(self.learner, self.course_a)
		self.assertTrue(can_review_submission(EXERCISE, exercise.name, self.learner, user=self.teacher_a))
		# A learner gets nothing from the course alone.
		self.assertFalse(can_access_assessment(EXERCISE, exercise.name, user=self.learner))

	def test_the_course_is_optional_on_every_assessment(self):
		assignment = self._create_assignment(f"Courseless {frappe.generate_hash(length=6)}")
		exercise = self._create_programming_exercise(f"Courseless {frappe.generate_hash(length=6)}")
		for doctype, name in (
			("LMS Assignment", assignment.name),
			(QUIZ, self._quiz()),
			(EXERCISE, exercise.name),
		):
			with self.subTest(doctype=doctype):
				self.assertFalse(frappe.get_meta(doctype).get_field("course").reqd)
				doc = frappe.get_doc(doctype, name)
				self.assertFalse(doc.course)
				doc.course = self.course_a
				doc.save()
				doc.course = None
				doc.save()
				self.assertIsNone(frappe.db.get_value(doctype, name, "course"))
