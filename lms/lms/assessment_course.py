"""An assessment's Course, picked by its author on a quiz, assignment or programming
exercise. That course's instructors get staff access to it and its submissions
(lms.lms.permissions, LEGACY_STAMP_DOCTYPES), and the lesson editor's pickers can
list only the current course's ones.

A quiz with a course belongs to it: only that course's lessons may place it, and
its course can't change while another course's lessons place it. Upstream still
fills an empty course in from the first lesson that places the quiz. Its own module,
so the upstream controllers gain one-line hooks.
"""

import frappe
from frappe import _

QUIZ = "LMS Quiz"


def _title(doctype: str, name: str) -> str:
	return frappe.db.get_value(doctype, name, "title") or name


def placing_courses(quiz: str) -> set[str]:
	"""The courses of the lessons that place the quiz, as a block or as their quiz_id."""
	lessons = set(
		frappe.get_all(
			"LMS Lesson Assessment",
			{"parenttype": "Course Lesson", "assessment_type": QUIZ, "assessment_name": quiz},
			pluck="parent",
		)
	)
	lessons |= set(frappe.get_all("Course Lesson", {"quiz_id": quiz}, pluck="name"))
	if not lessons:
		return set()
	return set(frappe.get_all("Course Lesson", {"name": ["in", list(lessons)]}, pluck="course"))


def validate_quiz_course(doc) -> None:
	"""LMS Quiz validate: a new course must be the course of every lesson placing it.
	A stamped lesson of another course no longer stands for it."""
	if not doc.course or not doc.has_value_changed("course"):
		return
	others = placing_courses(doc.name) - {doc.course} if not doc.is_new() else set()
	if others:
		frappe.throw(
			_("{0} is in lessons of {1}. Remove it from them before giving it another course.").format(
				doc.title or doc.name, ", ".join(_title("LMS Course", c) for c in sorted(others))
			)
		)
	if doc.lesson and frappe.db.get_value("Course Lesson", doc.lesson, "course") != doc.course:
		doc.lesson = None


def refuse_quizzes_of_other_courses(lesson, rows: list) -> None:
	"""Course Lesson validate: a lesson may newly place a quiz only if the quiz has no
	course or has this lesson's. Placements the lesson already had stay as they are.
	A course import keeps upstream's rule: its lessons reuse a quiz the site already has."""
	if lesson.flags.get("from_course_import"):
		return
	quizzes = {row["assessment_name"] for row in rows if row["assessment_type"] == QUIZ}
	if lesson.quiz_id:
		quizzes.add(lesson.quiz_id)
	stored = {name for doctype, name in lesson.stored_placements() if doctype == QUIZ}
	for quiz in sorted(quizzes - stored):
		course = frappe.db.get_value(QUIZ, quiz, "course")
		if course and course != lesson.course:
			frappe.throw(
				_("{0} belongs to the course {1}, so only that course's lessons can include it.").format(
					_title(QUIZ, quiz), _title("LMS Course", course)
				)
			)
