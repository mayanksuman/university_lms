"""Shared fixtures for the tests of an assessment in a batch."""

import frappe

from lms.lms.batch_assessment import ASSIGNMENT, SETTING
from lms.lms.people import GRADER
from lms.tests.test_helpers import BaseTestUtils


def batch_with(
	assessment: str, members: list[str], title: str, instructor: str, graders: list[str] | None = None
) -> str:
	"""A batch `instructor` teaches that lists the assignment, with `members` enrolled and
	`graders` as its Graders; its name."""
	BaseTestUtils._create_evaluator(instructor)
	course = BaseTestUtils._create_course(title=f"{title} Course", instructor=instructor)
	batch = BaseTestUtils._create_batch(course.name, instructor=instructor, title=title, evaluator=instructor)
	batch.reload()
	batch.append("assessment", {"assessment_type": ASSIGNMENT, "assessment_name": assessment})
	for user in graders or []:
		batch.append("people", {"member": user, "role": GRADER})
	batch.save()
	for member in members:
		BaseTestUtils._create_batch_enrollment(member, batch.name)
	return batch.name


def set_batch_assessment(batch: str, assessment: str, **values: object) -> str:
	"""Write the batch's settings for the assignment as stored, unchecked; the row's name."""
	filters = {"batch": batch, "assessment_type": ASSIGNMENT, "assessment_name": assessment}
	name = frappe.db.get_value(SETTING, filters)
	doc = frappe.get_doc(SETTING, name) if name else frappe.new_doc(SETTING, **filters)
	doc.update(values)
	doc.flags.ignore_validate = True
	# nosemgrep: lms-unjustified-ignore-permissions - a test fixture
	return doc.save(ignore_permissions=True).name
