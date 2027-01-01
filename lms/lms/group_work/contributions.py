"""An Assignment Kit done as group work: its kit, for the captain only, carries contribution.csv
(roll_number, name, contribution), which submit.py checks before it packs and the server again
when the archive arrives."""

import csv
import io

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_fullname

from lms.lms.access.assessment import can_read_as_staff
from lms.lms.group_work import ASSIGNMENT, group_of, is_group_work
from lms.lms.group_work.work import captains_group, hand_in, roll_numbers
from lms.lms.learner_methods import allow_learners

FILE = "contribution.csv"
HEADER = ["roll_number", "name", "contribution"]


def _rows(group: Document | None) -> list[list[str]]:
	rolls = roll_numbers(group) if group else {}
	return [
		[rolls.get(row.member) or "", row.member_name or "", row.contribution or ""]
		for row in (group.members if group else [])
	]


def for_kit(assignment: str) -> tuple[dict, dict[str, bytes]]:
	"""From download_kit: what a group kit's config and files have beside any other's. Staff
	without a group get an empty contribution.csv; who isn't the captain is refused."""
	if not is_group_work(assignment):
		return {}, {}
	user = frappe.session.user
	group = group_of(assignment, user)
	if group or not can_read_as_staff(ASSIGNMENT, assignment):
		group = captains_group(assignment)
	rows = _rows(group)
	out = io.StringIO()
	csv.writer(out, lineterminator="\n").writerows([HEADER, *rows])
	content = out.getvalue().encode()
	config = {
		"contribution_file": FILE,
		"group_members": [row[0] for row in rows],
		"group_member_names": {row[0]: row[1] for row in rows},
	}
	return config, {FILE: content}


@allow_learners
@frappe.whitelist(methods=["POST"])
def get_contribution_state(assignment: str, batch: str | None = None) -> dict:
	"""For submit.py, before it packs anything: the contributions the group last handed in, by
	whom and when. Refuses who isn't the captain, and a kit of another batch."""
	from lms.lms.submission_grace import check_archive_assignment

	check_archive_assignment(assignment, batch)
	group = captains_group(assignment)
	return {
		"rows": _rows(group) if group.submission else None,
		"submitted_by": get_fullname(group.submitted_by) if group.submitted_by else None,
		"submitted_on": str(group.submitted_on) if group.submitted_on else None,
	}


def hand_in_archive(assignment: str, file_url: str) -> str:
	"""From attach_archive: the captain's archive becomes the group's work."""
	group = captains_group(assignment)
	contributions = read_contributions(group, file_url)
	return hand_in(group, contributions, {"attached_by_submit_py": True}, assignment_attachment=file_url)


def read_contributions(group: Document, file_url: str) -> dict[str, str]:
	"""member -> contribution from the archive's contribution.csv, which names exactly the
	group's members. `hand_in` refuses an empty one."""
	from lms.lms.assignment_kit.kit import read_archive

	content = dict(read_archive(file_url, unwrap=False)).get(FILE)
	if content is None:
		frappe.throw(_("The archive has no {0}: download the kit again.").format(FILE))
	header, *rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig", "replace")))) or [[]]
	if [cell.strip() for cell in header] != HEADER:
		frappe.throw(_("{0} is damaged: download the kit again.").format(FILE))
	given = {row[0].strip(): row[2] if len(row) > 2 else "" for row in rows if row}
	rolls = {roll or "": member for member, roll in roll_numbers(group).items()}
	if set(given) != set(rolls):
		frappe.throw(
			_(
				"{0} doesn't name your group's members. Put their lines back, or download the kit again."
			).format(FILE)
		)
	return {rolls[roll]: text for roll, text in given.items()}
