"""What a batch gets when it is made, called from LMSBatch.validate.

A batch with neither an image (meta_image) nor a color gets a random color, as
LMSCourse.validate_card_gradient gives a course.

A batch made by an instructor (Course Creator) lists them as an Editor.

The fork lets Course Creators create batches (not Batch Evaluators), but upstream
lets only a Batch Evaluator or a Moderator own one (lms/lms/people.py OWNER_SITE_ROLE),
so a Course Creator who left themselves out would lose the batch they just made.
Moderators and site administrators manage every batch already, so they are not added.
Called from LMSBatch.validate before PeopleTable.sync; does nothing once the batch exists.
"""

import random

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms.people import EDITOR
from lms.lms.permissions import is_site_administrator
from lms.lms.utils import has_course_instructor_role, has_moderator_role


def add_creator_as_editor(batch) -> None:
	if not batch.is_new():
		return
	user = frappe.session.user
	if is_site_administrator(user) or has_moderator_role(user) or not has_course_instructor_role(user):
		return
	# A writer that sets People gets a People row; one that sets only the old
	# instructors field (the new-batch page) gets an instructor, which People adopts.
	if batch.get("people"):
		if not any(row.member == user and row.role == EDITOR for row in batch.people):
			batch.append("people", {"member": user, "role": EDITOR})
	elif not any(row.instructor == user for row in batch.get("instructors") or []):
		batch.append("instructors", {"instructor": user})


def validate_minimum_attendance(batch) -> None:
	"""A share of the held live classes (the batch dashboard's at-risk rule): 0 to 100."""
	if cint(batch.minimum_attendance) > 100:
		frappe.throw(_("Minimum Attendance is a percentage, from 0 to 100."))


def set_card_gradient(batch) -> None:
	if batch.meta_image or batch.card_gradient:
		return
	colors = batch.meta.get_field("card_gradient").options.split("\n")
	batch.card_gradient = random.choice([color for color in colors if color])
