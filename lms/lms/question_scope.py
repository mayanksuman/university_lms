"""fork: who reads an LMS Question.

Upstream narrows writing a question to its authors and leaves reading to the DocPerm,
so every Course Creator read every question on the site with its answer key over
/api/resource. Here reading is narrowed too: a question's authors, the authors of a
quiz that uses it (they edit the quiz, so they read its questions), Moderators and
site administrators. Learners and graders get questions through the quiz endpoints,
which read them on the server; the bank picker lists questions without answers.
"""

import frappe
from frappe.query_builder import Bracket
from pypika.terms import LiteralValue

from lms.lms.permissions import (
	NARROWED_PTYPES,
	_authored_condition,
	_is_unrestricted,
	has_authored_content_permission,
	is_content_author,
)

READ_PTYPES = ("read", "select", "print", "export", "report", "email", "share")


def has_permission(doc, ptype: str | None = None, user: str | None = None) -> bool:
	if ptype in NARROWED_PTYPES or ptype not in READ_PTYPES:
		return has_authored_content_permission(doc, ptype, user)
	user = user or frappe.session.user
	if _is_unrestricted(user) or doc is None or doc.get("__islocal") or not doc.get("name"):
		return True
	if is_content_author("LMS Question", doc.name, user):
		return True
	quizzes = frappe.get_all(
		"LMS Quiz Question", {"question": doc.name, "parenttype": "LMS Quiz"}, pluck="parent"
	)
	return any(is_content_author("LMS Quiz", quiz, user) for quiz in set(quizzes))


def query_conditions(user: str | None = None) -> str:
	"""has_permission as SQL, for the list read."""
	user = user or frappe.session.user
	if _is_unrestricted(user):
		return ""
	question = frappe.qb.DocType("LMS Question")
	quiz = frappe.qb.DocType("LMS Quiz")
	row = frappe.qb.DocType("LMS Quiz Question")
	authored_quizzes = frappe.qb.from_(quiz).select(quiz.name).where(_authored_condition("LMS Quiz", quiz, user))
	in_their_quiz = (
		frappe.qb.from_(row)
		.select(row.question)
		.where((row.parenttype == LiteralValue("'LMS Quiz'")) & row.parent.isin(authored_quizzes))
	)
	condition = Bracket(_authored_condition("LMS Question", question, user) | question.name.isin(in_their_quiz))
	return condition.get_sql(with_namespace=True, quote_char="`" if frappe.db.db_type == "mariadb" else '"')
