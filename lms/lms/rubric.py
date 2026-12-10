"""A rubric on an LMS Assignment, and grading with it (spec-assignment-rubric.md).

`LMS Assignment.rubric` is JSON in the shape every screen uses:
{description, criteria: [{key, question, description, levels: [{key, label, description, marks}]}]}.
It is active exactly when `use_rubric` is 1, which needs max_marks > 0; while
active it adds up to max_marks, which can't change.
"""

import frappe
from frappe import _

from lms.lms.assessment_marks import CLEAR, GRADE
from lms.lms.assignment_kit.mixed import is_mixed
from lms.lms.quiz_marks import round_marks
from lms.lms.utils import PRIVILEGED_ROLES

ASSIGNMENT = "LMS Assignment"


def _text(value) -> str:
	return value.strip() if isinstance(value, str) else ""


def parse_rubric(value) -> dict | None:
	"""The stored rubric, cleaned: known keys only, marks rounded, levels ascending by marks.
	Throws on anything malformed. None when there is no rubric."""
	data = frappe.parse_json(value) if value else None
	if not data:
		return None
	if not isinstance(data, dict) or not isinstance(data.get("criteria"), list):
		frappe.throw(_("The rubric is malformed."))
	criteria, keys = [], []
	for number, criterion in enumerate(data["criteria"], 1):
		levels = criterion.get("levels") if isinstance(criterion, dict) else None
		if not isinstance(levels, list) or len(levels) < 2:
			frappe.throw(_("Rubric criterion {0} needs at least 2 levels.").format(number))
		clean_levels = []
		for level in levels:
			marks = level.get("marks") if isinstance(level, dict) else None
			if not isinstance(marks, int | float) or marks < 0:
				frappe.throw(_("Rubric criterion {0} has a level without marks of 0 or more.").format(number))
			clean_levels.append(
				{
					"key": _text(level.get("key")),
					"label": _text(level.get("label")),
					"description": _text(level.get("description")),
					"marks": round_marks(marks),
				}
			)
		clean = {
			"key": _text(criterion.get("key")),
			"question": _text(criterion.get("question")),
			"description": _text(criterion.get("description")),
			"levels": sorted(clean_levels, key=lambda level: level["marks"]),
		}
		if not (
			clean["question"] and all(level["label"] and level["description"] for level in clean["levels"])
		):
			frappe.throw(
				_("Rubric criterion {0} needs a question, and each level a label and a description.").format(
					number
				)
			)
		keys += [clean["key"]] + [level["key"] for level in clean["levels"]]
		criteria.append(clean)
	if not all(keys) or len(set(keys)) != len(keys):
		frappe.throw(_("Every rubric criterion and level needs its own key."))
	return {"description": _text(data.get("description")), "criteria": criteria}


def rubric_total(rubric: dict) -> float:
	return round_marks(sum(criterion["levels"][-1]["marks"] for criterion in rubric["criteria"]))


def validate_rubric(doc) -> None:
	"""LMS Assignment validate: a well-formed rubric, adding up to max_marks while active."""
	stored = None if doc.is_new() else doc.get_doc_before_save()
	if stored and stored.get("use_rubric") and doc.use_rubric:
		doc.max_marks = stored.max_marks  # locked while the rubric is active
	rubric = parse_rubric(doc.rubric)
	doc.rubric = frappe.as_json(rubric) if rubric else None
	if round_marks(doc.max_marks) <= 0:
		doc.use_rubric = 0
	if not doc.use_rubric:
		return
	if not rubric or not rubric["criteria"]:
		frappe.throw(_("Define a rubric before turning on Use a Rubric."))
	if not doc.grade_assignment:
		frappe.throw(_("A rubric needs a graded assignment."))
	from lms.lms.group_work import graded_max

	total, max_marks = rubric_total(rubric), graded_max(doc)  # fork: group marks on group work
	if doc.get("type") == "Assignment Kit" and doc.get("grading_method") == "Manual + Automatic":
		manual = round_marks(max_marks - (doc.get("test_marks") or 0))  # assignment_kit/mixed.py
		if total != manual:
			frappe.throw(
				_("The rubric adds up to {0} but the manual part's max marks is {1}.").format(total, manual),
				title=_("Rubric doesn't match the manual part"),
			)
	elif total != max_marks:
		frappe.throw(
			_("The rubric adds up to {0} but max marks is {1}.").format(total, max_marks),
			title=_("Rubric doesn't match max marks"),
		)


def active_rubric(assignment: str) -> dict | None:
	use_rubric, max_marks, value = frappe.db.get_value(
		ASSIGNMENT, assignment, ["use_rubric", "max_marks", "rubric"]
	)
	return parse_rubric(value) if use_rubric and round_marks(max_marks) > 0 else None


def parse_scores(value) -> list:
	try:
		rows = frappe.parse_json(value) if value else []
	except ValueError:
		return []
	return rows if isinstance(rows, list) else []


def score_rubric(rubric: dict, picks) -> list[dict]:
	"""The submission's rubric_scores for a Grade: one frozen row per current criterion,
	in rubric order, from `picks` ([{criterion, level, comment}])."""
	picks = parse_scores(picks)
	by_criterion = {pick.get("criterion"): pick for pick in picks if isinstance(pick, dict)}
	criteria = {criterion["key"] for criterion in rubric["criteria"]}
	if len(by_criterion) != len(picks) or set(by_criterion) != criteria:
		frappe.throw(_("Pick one level on each criterion of the rubric."))
	rows = []
	for criterion in rubric["criteria"]:
		pick = by_criterion[criterion["key"]]
		level = next((level for level in criterion["levels"] if level["key"] == pick.get("level")), None)
		if not level:
			frappe.throw(_("Pick a current level for: {0}").format(criterion["question"]))
		rows.append(
			{
				"criterion": criterion["key"],
				"criterion_question": criterion["question"],
				"criterion_description": criterion["description"],
				"level": level["key"],
				"level_label": level["label"],
				"level_description": level["description"],
				"marks": level["marks"],
				"comment": _text(pick.get("comment")),
			}
		)
	return rows


def guard_rubric_scores(doc) -> None:
	"""LMS Assignment Submission validate, after the marks rules: only a Grade sets the
	picks; a clear or Not Graded drops them; any other save keeps the stored rows,
	taking only a grader's new per-criterion comments."""
	action = doc.flags.grading_action
	if action == GRADE:
		return
	# Manual + Automatic: a rubric graded before the tests stays while the grade waits.
	if action == CLEAR or (doc.status == "Not Graded" and not is_mixed(doc.assignment)):
		doc.rubric_scores = None
		return
	stored = None if doc.is_new() else doc.get_doc_before_save()
	rows = parse_scores(stored.get("rubric_scores")) if stored else []
	if PRIVILEGED_ROLES & set(frappe.get_roles()):
		sent = {row.get("criterion"): row for row in parse_scores(doc.rubric_scores) if isinstance(row, dict)}
		for row in rows:
			if row["criterion"] in sent:
				row["comment"] = _text(sent[row["criterion"]].get("comment"))
	doc.rubric_scores = frappe.as_json(rows) if rows else None
