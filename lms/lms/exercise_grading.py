# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

"""fork: how a programming exercise submission is graded, and who sees what of it.

The learner's Run tries their code on the visible cases, in the browser. A
submission is graded on the server on every case, hidden ones included, as
upstream grades it; the learner sees a hidden case's input, never its answer.

The learner reads their submission's rows, so a hidden case's row holds its input
and verdict alone: its answer and the program's output (which, for a passing
program, is the answer) stay out. The output is kept for staff in LMS Hidden Case
Output, read through get_graded_cases."""

import json

import frappe
from frappe import _

SUBMISSION = "LMS Programming Exercise Submission"
HIDDEN_OUTPUT = "LMS Hidden Case Output"


def graded_rows(cases: list, scored: list[dict]) -> tuple[list[dict], dict]:
	"""The submission's rows for the scored `cases`, and the hidden cases' outputs
	by idx, which the rows leave out."""
	rows, hidden = [], {}
	for case, row in zip(cases, scored, strict=True):
		if case.hidden:
			rows.append({"input": case.input, "status": row["status"]})
			hidden[str(case.idx)] = row["output"]
		else:
			rows.append(
				{
					"input": case.input,
					"output": row["output"],
					"expected_output": row["expected_output"],
					"status": row["status"],
				}
			)
	return rows, hidden


def save_hidden_outputs(submission: str, outputs: dict) -> None:
	"""Keep a submission's hidden-case outputs for staff, replacing earlier ones."""
	if frappe.db.exists(HIDDEN_OUTPUT, submission):
		frappe.db.set_value(HIDDEN_OUTPUT, submission, "outputs", json.dumps(outputs))
	elif outputs:
		frappe.get_doc(
			{"doctype": HIDDEN_OUTPUT, "submission": submission, "outputs": json.dumps(outputs)}
		).insert(ignore_permissions=True)


def delete_hidden_outputs(submission: str) -> None:
	"""They go with the submission, whoever deleted it: they are System Manager's alone."""
	if frappe.db.exists(HIDDEN_OUTPUT, submission):
		# nosemgrep: lms-unjustified-ignore-permissions - goes with the submission whose delete was authorised
		frappe.delete_doc(HIDDEN_OUTPUT, submission, force=True, ignore_permissions=True)


@frappe.whitelist()
def get_graded_cases(submission: str) -> list[dict]:
	"""Every case a submission was graded on, hidden ones whole, for staff who can
	read the submission; never for the learner it belongs to."""
	if not isinstance(submission, str) or not submission:
		frappe.throw(_("Invalid submission."))
	doc = frappe.get_doc(SUBMISSION, submission)
	doc.check_permission("read")
	if doc.member == frappe.session.user:
		frappe.throw(_("Only staff see how each graded case went."), frappe.PermissionError)
	exercise = frappe.get_doc("LMS Programming Exercise", doc.exercise)
	stored = frappe.db.get_value(HIDDEN_OUTPUT, submission, "outputs")
	outputs = json.loads(stored) if stored else {}
	# The rows were written in the cases' order; a case added since has no row.
	return [
		{
			"idx": case.idx,
			"hidden": case.hidden,
			"input": case.input,
			"expected_output": case.expected_output,
			"output": outputs.get(str(case.idx)) if case.hidden else row.output,
			"status": row.status,
		}
		for case, row in zip(exercise.test_cases, doc.test_cases, strict=False)
	]
