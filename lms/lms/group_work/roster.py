"""The groups of a group-work assignment in a batch, which its editors make with a CSV: one
row per learner with their roll number, name, group and "yes" for the group's captain."""

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.batch import can_edit_batch
from lms.lms.gradebook import learners_of
from lms.lms.group_work import ASSIGNMENT, GROUP, SUBMISSION, is_group_work
from lms.lms.group_work.work import give_members_submissions

COLUMNS = ["roll_number", "name", "group", "captain"]
YES = {"yes", "y", "1", "true", "x"}


def _learners(batch: str) -> list[dict]:
	"""The batch's learners (name, full_name, roll_number) in roll-number order."""
	rows = frappe.get_all(
		"User", {"name": ["in", list(learners_of(batch))]}, ["name", "full_name", "roll_number"]
	)
	return sorted(rows, key=lambda row: ((row.roll_number or "").zfill(30), row.full_name or ""))


def _groups(batch: str, assignment: str) -> list[Document]:
	names = frappe.get_all(GROUP, {"batch": batch, "assignment": assignment}, pluck="name")
	return [frappe.get_doc(GROUP, name) for name in names]


def ungrouped(batch: str, assignment: str) -> list[str]:
	"""The names of the batch's learners without a group."""
	grouped = {row.member for group in _groups(batch, assignment) for row in group.members}
	return [user.full_name for user in _learners(batch) if user.name not in grouped]


def add_ungrouped(batch: str, settings: list[dict]) -> None:
	"""For get_batch_assessment_settings: who has no group yet, on group work only."""
	names = [row["assessment_name"] for row in settings if row["assessment_type"] == ASSIGNMENT]
	shared = names and frappe.get_all(ASSIGNMENT, {"name": ["in", names], "group_work": 1}, pluck="name")
	for row in settings:
		if row["assessment_type"] == ASSIGNMENT and row["assessment_name"] in shared:
			row["ungrouped"] = ungrouped(batch, row["assessment_name"])


def check_everyone_grouped(batch: str, doctype: str, name: str) -> None:
	"""From save_batch_assessment_setting: group work is set up once every learner has a group."""
	missing = ungrouped(batch, name) if doctype == ASSIGNMENT and is_group_work(name) else []
	if missing:
		frappe.throw(
			_("{0} learners have no group: {1}. Upload the groups CSV first.").format(
				len(missing), ", ".join(missing[:10]) + ("…" if len(missing) > 10 else "")
			)
		)


def _check_editor(batch: str, assignment: str) -> None:
	if not can_edit_batch(batch):
		frappe.throw(_("You are not allowed to change this batch's groups."), frappe.PermissionError)
	listed = {"parenttype": "LMS Batch", "parent": batch, "assessment_type": ASSIGNMENT}
	if not is_group_work(assignment) or not frappe.db.exists(
		"LMS Assessment", {**listed, "assessment_name": assignment}
	):
		frappe.throw(_("That is not a group-work assignment of this batch."))


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_groups(batch: str, assignment: str) -> list[list[str]]:
	"""The groups CSV's rows, its header first: every learner with their group and captain as
	last uploaded, empty for who has none."""
	_check_editor(batch, assignment)
	return group_rows(batch, assignment)


def group_rows(batch: str, assignment: str) -> list[list[str]]:
	"""`get_groups`, unchecked."""
	placed = {
		row.member: (group.group_name, "yes" if row.captain else "")
		for group in _groups(batch, assignment)
		for row in group.members
	}
	return [
		COLUMNS,
		*(
			[user.roll_number or "", user.full_name or "", *placed.get(user.name, ("", ""))]
			for user in _learners(batch)
		),
	]


@frappe.whitelist(methods=["POST"])
def save_groups(batch: str, assignment: str, rows: list[list[str]]) -> int:
	"""Replace the assignment's groups in the batch with the CSV's `rows` (its header first),
	all or none. Returns how many there are."""
	_check_editor(batch, assignment)
	groups = read_groups(rows, _learners(batch))
	existing = {group.group_name: group for group in _groups(batch, assignment)}
	_keep_work_holders(existing, groups)
	for name, members in groups.items():
		new = {"batch": batch, "assignment": assignment, "group_name": name}
		_save_group(existing.pop(name, None) or frappe.new_doc(GROUP, **new), members)
	for group in existing.values():  # nobody is in it any more, and it has no work
		# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; the caller edits the batch, checked above
		frappe.delete_doc(GROUP, group.name, ignore_permissions=True)
	return len(groups)


def read_groups(rows: list[list[str]], learners: list[dict]) -> dict[str, list[tuple[str, bool]]]:
	"""{group: [(member, is captain)]}, or a refusal that lists every problem."""
	header, *lines = [[str(cell or "").strip() for cell in row] for row in rows] or [[]]
	if header[:4] != COLUMNS:
		frappe.throw(_("The CSV needs the columns {0}.").format(", ".join(COLUMNS)))
	by_roll = {user.roll_number.lower(): user.name for user in learners if user.roll_number}
	errors: list[str] = []
	groups: dict[str, list[tuple[str, bool]]] = {}
	seen: set[str] = set()
	for number, line in enumerate(lines, start=2):
		roll, _name, group, captain = [*line, "", "", "", ""][:4]
		member = by_roll.get(roll.lower())
		if problem := _row_problem(roll, member, group, seen, groups):
			errors.append(_("Row {0}: {1}").format(number, problem))
		else:
			groups.setdefault(group, []).append((member, captain.lower() in YES))
		seen.add(member)
	errors += _missing_problems(learners, seen) + _captain_problems(groups)
	if errors:
		frappe.throw("<br>".join(frappe.utils.escape_html(error) for error in errors))
	return groups


def _row_problem(
	roll: str, member: str | None, group: str, seen: set[str], groups: dict[str, list]
) -> str | None:
	if not member:
		return _("{0} is not a roll number of this batch's learners.").format(roll or "—")
	if member in seen:
		return _("roll number {0} appears more than once.").format(roll)
	if not group:
		return _("roll number {0} has no group.").format(roll)
	other = next((name for name in groups if name.lower() == group.lower()), group)
	if other != group:
		return _("groups {0} and {1} differ only in letter case.").format(other, group)
	return None


def _missing_problems(learners: list[dict], seen: set[str]) -> list[str]:
	errors = []
	no_roll = [user.full_name for user in learners if not user.roll_number]
	if no_roll:
		errors.append(_("These learners have no roll number yet: {0}.").format(", ".join(no_roll)))
	missing = [user.roll_number for user in learners if user.roll_number and user.name not in seen]
	if missing:
		errors.append(_("Learners missing from the CSV: {0}.").format(", ".join(missing)))
	return errors


def _captain_problems(groups: dict[str, list[tuple[str, bool]]]) -> list[str]:
	captains = {name: sum(captain for _m, captain in members) for name, members in groups.items()}
	return [
		_("Group {0} needs exactly one captain; it has {1}.").format(name, count)
		for name, count in captains.items()
		if count != 1
	]


def _keep_work_holders(existing: dict[str, Document], groups: dict[str, list[tuple[str, bool]]]) -> None:
	"""shortcut: who holds a group's work on their submission stays in it; moving the work to
	another member's submission is not built."""
	for name, group in existing.items():
		holder = group.submission and frappe.db.get_value(SUBMISSION, group.submission, "member")
		if holder and holder not in {member for member, _captain in groups.get(name, [])}:
			frappe.throw(
				_("{0}'s submission holds group {1}'s work, so they must stay in it.").format(
					frappe.db.get_value("User", holder, "full_name"), name
				)
			)


def _save_group(group: Document, members: list[tuple[str, bool]]) -> None:
	"""A member who stays keeps their row: contribution and marks."""
	kept = {row.member: row for row in group.members}
	group.set("members", [])
	for member, captain in members:
		row = group.append("members", kept.get(member) or {"member": member})
		row.captain = captain
	# nosemgrep: lms-unjustified-ignore-permissions - System Manager-only doctype; the caller edits the batch, checked above
	group.save(ignore_permissions=True)
	if group.submission:
		give_members_submissions(group)
