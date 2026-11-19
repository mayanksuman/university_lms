"""A batch assessment's evaluator became a list (LMS Batch Assessment Evaluator rows):
copy each setting's single `assigned_evaluator` into it. The dropped column is read
raw: its field is gone, the data stays until the column is trimmed.
"""

import frappe

from lms.lms.batch_assessment import EVALUATOR, ROW


def execute():
	if not frappe.db.has_column(ROW, "assigned_evaluator"):
		return
	for name, user in frappe.db.sql(
		f"select name, assigned_evaluator from `tab{ROW}` where ifnull(assigned_evaluator, '') != ''"
	):
		if frappe.db.exists(EVALUATOR, {"parent": name, "parenttype": ROW}):
			continue
		frappe.get_doc(
			{
				"doctype": EVALUATOR,
				"parent": name,
				"parenttype": ROW,
				"parentfield": "evaluators",
				"evaluator": user,
				"idx": 1,
			}
		).db_insert()
