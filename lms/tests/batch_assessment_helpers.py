"""Shared fixtures for the tests of an assessment's per-batch settings (LMS Batch Assessment Setting)."""

import frappe

from lms.lms.batch_assessment import ASSIGNMENT, ROW
from lms.lms.test_helpers import BaseTestUtils


def batch_with(
	assessment: str,
	members: list[str],
	title: str,
	instructor: str,
	doctype: str = ASSIGNMENT,
	graders: list[str] | None = None,
) -> str:
	"""A batch `instructor` teaches that lists the assessment, with `members` enrolled and
	`graders` as its Graders (TAs see a batch's work as its Graders); its name."""
	BaseTestUtils._create_evaluator(instructor)
	course = BaseTestUtils._create_course(title=f"{title} Course", instructor=instructor)
	batch = BaseTestUtils._create_batch(course.name, instructor=instructor, title=title, evaluator=instructor)
	if not any(row.assessment_name == assessment for row in batch.assessment):
		batch.append("assessment", {"assessment_type": doctype, "assessment_name": assessment})
		batch.save()
	if graders:
		from lms.lms.people import GRADER

		known = {(row.member, row.role) for row in batch.people}
		for user in graders:
			if (user, GRADER) not in known:
				batch.append("people", {"member": user, "role": GRADER})
		batch.save()
	for member in members:
		BaseTestUtils._create_batch_enrollment(member, batch.name)
	return batch.name


def set_batch_assessment(batch: str, assessment: str, doctype: str = ASSIGNMENT, **values) -> str:
	"""Write the batch's settings for the assessment as stored, unchecked; the row's name.
	`assigned_evaluator` (one user, or None) or `evaluators` (a list) sets its evaluators."""
	filters = {"batch": batch, "assessment_type": doctype, "assessment_name": assessment}
	evaluators = values.pop("evaluators", None)
	if "assigned_evaluator" in values:
		single = values.pop("assigned_evaluator")
		evaluators = [single] if single else []
	name = frappe.db.get_value(ROW, filters)
	doc = frappe.get_doc(ROW, name) if name else frappe.get_doc({"doctype": ROW, **filters})
	doc.update(values)
	if evaluators is not None:
		doc.set("evaluators", [{"evaluator": user} for user in evaluators])
	doc.flags.ignore_validate = True
	if name:
		doc.save(ignore_permissions=True)
		return name
	return doc.insert(ignore_permissions=True).name
