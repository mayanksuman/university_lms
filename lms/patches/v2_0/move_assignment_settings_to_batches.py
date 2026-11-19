"""The assigned evaluator and evaluation reminders moved from the assignment to each
batch using it (LMS Batch Assessment Setting). Copy them into every such batch. The
assignment's own window stays where it is: a batch that sets no times uses it.

The dropped `assigned_evaluator` column and `LMS Evaluation Reminder` table are read
raw: their meta is gone, the data stays until migrate removes the orphan doctype.
"""

import frappe

from lms.lms.batch_assessment import ASSIGNMENT, ROW, batches_using

REMINDER = "tabLMS Evaluation Reminder"


def execute():
	evaluators = {}
	if frappe.db.has_column("LMS Assignment", "assigned_evaluator"):
		evaluators = dict(
			frappe.db.sql(
				"select name, assigned_evaluator from `tabLMS Assignment` where ifnull(assigned_evaluator, '') != ''"
			)
		)
	reminders = {}
	if frappe.db.table_exists("LMS Evaluation Reminder"):
		for row in frappe.db.sql(
			f"select assignment, deadline, reminders_sent, first_sent_on, last_sent_on, finished from `{REMINDER}`",
			as_dict=True,
		):
			reminders[row.pop("assignment")] = row

	for assignment in evaluators:
		for batch in batches_using(ASSIGNMENT, assignment):
			row = {"batch": batch, "assessment_type": ASSIGNMENT, "assessment_name": assignment}
			if frappe.db.exists(ROW, row):
				continue
			doc = frappe.get_doc(
				{
					"doctype": ROW,
					**row,
					"evaluators": [{"evaluator": evaluators[assignment]}],
					**reminders.get(assignment, {}),
				}
			)
			# Copied as it was: an evaluator who has since lost their grading role stays named.
			doc.flags.ignore_validate = True
			doc.insert(ignore_permissions=True)
