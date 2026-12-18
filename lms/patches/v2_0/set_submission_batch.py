"""Each existing quiz, assignment and programming exercise submission gets the batch it
was made in (lms/lms/submission_batch.py): one of the learner's batches that lists the
assessment. With several, the one whose dates hold the submission's creation, else the
latest that started on or before it, else the earliest. Work in no such batch stays
without one."""

import frappe
from frappe.utils import getdate

from lms.lms.submission_batch import SUBMISSIONS


def execute():
	batches = {
		row.name: row for row in frappe.get_all("LMS Batch", fields=["name", "start_date", "end_date"])
	}
	listed = {}
	for row in frappe.get_all(
		"LMS Assessment",
		{"parenttype": "LMS Batch"},
		["parent", "assessment_type", "assessment_name"],
	):
		listed.setdefault((row.assessment_type, row.assessment_name), set()).add(row.parent)
	enrolled = {}
	for row in frappe.get_all("LMS Batch Enrollment", fields=["member", "batch"]):
		enrolled.setdefault(row.member, set()).add(row.batch)

	for doctype, (assessment_type, field) in SUBMISSIONS.items():
		for row in frappe.get_all(
			doctype, {"batch": ["is", "not set"]}, ["name", "member", field, "creation"]
		):
			found = listed.get((assessment_type, row.get(field)), set()) & enrolled.get(row.member, set())
			batch = _pick([batches[b] for b in found if b in batches], getdate(row.creation))
			if batch:
				frappe.db.set_value(doctype, row.name, "batch", batch, update_modified=False)


def _pick(rows: list, made) -> str | None:
	if not rows:
		return None
	if len(rows) == 1:
		return rows[0].name

	def start(row):
		return getdate(row.start_date) if row.start_date else getdate("1900-01-01")

	holding = [
		row for row in rows if start(row) <= made and (not row.end_date or getdate(row.end_date) >= made)
	]
	if holding:
		return max(holding, key=start).name
	started = [row for row in rows if start(row) <= made]
	return (max(started, key=start) if started else min(rows, key=start)).name
