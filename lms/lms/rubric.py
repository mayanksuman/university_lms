"""Fork: a rubric on an assignment, and grading with it.

`LMS Assignment.rubric` is JSON: {description, criteria: [{key, question, description,
levels: [{key, label, description, marks}]}]}. In use, it adds up to max_marks. A graded
submission keeps its own copy of what was picked, so editing the rubric changes no grade."""

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.assignment_kit.mixed import manual_max
from lms.lms.quizzes.marks import format_marks, round_marks


def _text(value: object) -> str:
	return value.strip() if isinstance(value, str) else ""


def parse_rubric(value: str | dict | None) -> dict | None:
	"""The rubric with only the known keys, marks rounded and levels from the lowest."""
	data = frappe.parse_json(value) if value else None
	if not data:
		return None
	if not isinstance(data, dict) or not isinstance(data.get("criteria"), list):
		frappe.throw(_("The rubric is malformed."))
	criteria = [_parse_criterion(number, criterion) for number, criterion in enumerate(data["criteria"], 1)]
	keys = [each["key"] for criterion in criteria for each in (criterion, *criterion["levels"])]
	if not all(keys) or len(set(keys)) != len(keys):
		frappe.throw(_("Every rubric criterion and level needs its own key."))
	return {"description": _text(data.get("description")), "criteria": criteria}


def _parse_criterion(number: int, data: object) -> dict:
	data = data if isinstance(data, dict) else {}
	levels = data.get("levels")
	if not isinstance(levels, list) or len(levels) < 2:
		frappe.throw(_("Rubric criterion {0} needs at least 2 levels.").format(number))
	question = _text(data.get("question"))
	if not question:
		frappe.throw(_("Rubric criterion {0} needs a question.").format(number))
	return {
		"key": _text(data.get("key")),
		"question": question,
		"description": _text(data.get("description")),
		"levels": sorted((_parse_level(number, level) for level in levels), key=lambda level: level["marks"]),
	}


def _parse_level(number: int, data: object) -> dict:
	data = data if isinstance(data, dict) else {}
	marks = data.get("marks")
	level = {key: _text(data.get(key)) for key in ("key", "label", "description")}
	if not isinstance(marks, int | float) or marks < 0 or not level["label"] or not level["description"]:
		frappe.throw(
			_("Each level of rubric criterion {0} needs a label, a description and marks.").format(number)
		)
	return level | {"marks": round_marks(marks)}


def rubric_total(rubric: dict) -> float:
	return round_marks(sum(criterion["levels"][-1]["marks"] for criterion in rubric["criteria"]))


def validate_rubric(doc: Document) -> None:
	"""For LMS Assignment."""
	rubric = parse_rubric(doc.rubric)
	doc.rubric = frappe.as_json(rubric) if rubric else None
	if not doc.use_rubric:
		return
	if not rubric or not rubric["criteria"]:
		frappe.throw(_("Add a criterion to the rubric."))
	marks = manual_max(doc)  # all of max marks, but for an Assignment Kit its tests share
	if not marks or rubric_total(rubric) != marks:
		frappe.throw(
			_("The rubric adds up to {0} but max marks is {1}.").format(
				format_marks(rubric_total(rubric)), format_marks(marks)
			)
		)


def active_rubric(assignment: str) -> dict | None:
	use_rubric, rubric = frappe.db.get_value("LMS Assignment", assignment, ["use_rubric", "rubric"])
	return parse_rubric(rubric) if use_rubric else None


def score_rubric(rubric: dict, picks: str | None) -> list[dict]:
	"""A submission's rubric_scores: one copied row per criterion, in rubric order, from
	`picks` ([{criterion, level, comment}] as JSON)."""
	picks = frappe.parse_json(picks) if picks else []
	if not isinstance(picks, list):
		frappe.throw(_("The rubric scores are malformed."))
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
