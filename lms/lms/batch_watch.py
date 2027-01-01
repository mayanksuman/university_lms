"""Fork: which of a batch's learners are at risk, and the weekly report on them.

One rule for the batch dashboard and the email. Any of four signs puts a learner at risk: an
assessment that closed without their submission, attendance below the batch's minimum, no activity
for INACTIVE_AFTER_DAYS with courses left to finish, or falling scores.

Each week a batch's instructors get one email for all their running batches: who is at risk, most
signs first, and what waits to be graded. A batch can also nudge learners with NUDGE_SIGNS or more."""

from itertools import pairwise

import frappe
from frappe import _
from frappe.query_builder import Case
from frappe.utils import cint, flt, get_email_address, get_fullname, nowdate

from lms.lms.batch_assessment import evaluators_in
from lms.lms.dashboard.batch_context import batch_dashboard_context
from lms.lms.dashboard.batch_members import batch_member_facts
from lms.lms.dashboard.common import INACTIVE_AFTER_DAYS
from lms.lms.gradebook import EXTERNAL, Marks, assessments_of, learners_of, marks_in, window_closed
from lms.lms.live_classes.invites import get_batch_instructors

FALLING_RUN = 3
FALLING_DROP = 15
NUDGE_SIGNS = 2
# Ties on the number of signs: the weightier sign first.
WEIGHT = {"missed": 4, "falling": 3, "attendance": 2, "inactive": 1}
SUBMITTED_FIELD = {"LMS Quiz": "quiz", "LMS Assignment": "assignment", "LMS Programming Exercise": "exercise"}


def work_signs(context: frappe._dict) -> dict[str, list[dict]]:
	"""User -> missed work and falling scores. Worked out once per dashboard context."""
	if context.work_signs is None:
		signs: dict[str, list[dict]] = {}
		if context.assessments:
			learners = learners_of(context.name)
			work = batch_work(context.name, learners)
			_add_missed(signs, context.name, work, learners)
			_add_falling(signs, context.name, work)
		context.work_signs = signs
	return context.work_signs


def risk_signs(context: frappe._dict) -> dict[str, list[dict]]:
	"""User -> their signs, the weightiest first, for every learner at risk: those the dashboard's
	at_risk filter finds (batch_conditions)."""
	signs = {user: list(found) for user, found in work_signs(context).items()}
	query, facts = batch_member_facts(context)
	for row in query.select(
		facts.enrollment.member,
		facts.attended.as_("attended"),
		Case().when(facts.low_attendance, 1).else_(0).as_("low_attendance"),
		Case().when(facts.inactive & facts.finished.negate(), 1).else_(0).as_("inactive"),
	).run(as_dict=True):
		if row.low_attendance:
			signs.setdefault(row.member, []).append(
				{"kind": "attendance", "attended": cint(row.attended), "held": len(context.held)}
			)
		if row.inactive:
			signs.setdefault(row.member, []).append({"kind": "inactive"})
	return signs


def batch_work(batch: str, learners: dict[str, str]) -> list[tuple[frappe._dict, Marks]]:
	"""The batch's assessments that learners submit, each with their marks."""
	work = []
	for row in assessments_of(batch):
		if row.type != EXTERNAL:
			row.title = frappe.db.get_value(row.type, row.name, "title") or row.name
			work.append((row, marks_in(batch, row.type, row.name, learners)))
	return work


def _add_missed(signs: dict, batch: str, work: list, learners: dict) -> None:
	closed = [(row, marks) for row, marks in work if window_closed(batch, row.type, row.name)]
	for user in learners:
		if titles := [row.title for row, marks in closed if user not in marks.by_member]:
			signs.setdefault(user, []).append({"kind": "missed", "items": titles})


def _add_falling(signs: dict, batch: str, work: list) -> None:
	scores: dict[str, list] = {}
	for row, marks in work:
		graded = {
			user: flt(mark["obtained"]) * 100 / mark["maximum"]
			for user, mark in marks.by_member.items()
			if mark["state"] == "graded" and mark["maximum"]
		}
		if not graded:
			continue
		first_submitted = {}
		for user, at in frappe.get_all(
			f"{row.type} Submission",
			{SUBMITTED_FIELD[row.type]: row.name, "batch": batch, "member": ["in", list(graded)]},
			["member", "creation"],
			order_by="creation",
			as_list=True,
		):
			first_submitted.setdefault(user, at)
		for user, percent in graded.items():
			scores.setdefault(user, []).append((first_submitted[user], percent))
	for user, entries in scores.items():
		if run := falling([percent for _at, percent in sorted(entries)]):
			signs.setdefault(user, []).append({"kind": "falling", "scores": run})


def falling(scores: list[float]) -> list[int] | None:
	"""The last FALLING_RUN scores, when each is below the one before and they drop
	FALLING_DROP points or more in all."""
	run = scores[-FALLING_RUN:]
	if len(run) < FALLING_RUN or run[0] - run[-1] < FALLING_DROP or any(b >= a for a, b in pairwise(run)):
		return None
	return [round(score) for score in run]


def describe(sign: dict) -> str:
	if sign["kind"] == "missed":
		return _("Missed {0}: {1}").format(len(sign["items"]), ", ".join(sign["items"]))
	if sign["kind"] == "attendance":
		return _("Attended {0} of {1} classes").format(sign["attended"], sign["held"])
	if sign["kind"] == "inactive":
		return _("No activity in {0} days").format(INACTIVE_AFTER_DAYS)
	return _("Scores falling: {0}").format(" → ".join(f"{score}%" for score in sign["scores"]))


def describe_risk(context: frappe._dict, user: str) -> list[str]:
	return [describe(sign) for sign in risk_signs(context).get(user, [])]


# --- The weekly report ---


def batch_report(batch: str) -> dict:
	"""The learners at risk, most signs first, and how many submissions wait for which graders."""
	signs = risk_signs(batch_dashboard_context(batch))
	users = sorted(
		signs, key=lambda user: (-len(signs[user]), -sum(WEIGHT[sign["kind"]] for sign in signs[user]))
	)
	to_grade = []
	for row, marks in batch_work(batch, learners_of(batch)):
		if waiting := sum(mark["state"] == "not_graded" for mark in marks.by_member.values()):
			graders = ", ".join(get_fullname(user) for user in evaluators_in(batch, row.type, row.name))
			to_grade.append({"title": row.title, "graders": graders, "waiting": waiting})
	return {
		"at_risk": [
			{
				"user": user,
				"name": get_fullname(user),
				"roll_number": frappe.db.get_value("User", user, "roll_number"),
				"signs": [describe(sign) for sign in signs[user]],
			}
			for user in users
		],
		"to_grade": to_grade,
	}


def send_weekly_reports() -> None:
	"""Weekly job. One batch failing leaves the others."""
	batches = frappe.get_all(
		"LMS Batch",
		{"start_date": ["<=", nowdate()], "end_date": [">=", nowdate()], "weekly_report": 1, "frozen": 0},
		["name", "title", "nudge_students_at_risk"],
		order_by="title",
	)
	reports: dict[str, list] = {}
	for batch in batches:
		frappe.db.savepoint("weekly_report")
		try:
			batch.update(batch_report(batch.name))
			instructors = get_batch_instructors(batch.name)
			if batch.nudge_students_at_risk:
				_nudge(batch, instructors)
			for user in instructors:
				reports.setdefault(user, []).append(batch)
		except Exception:
			frappe.db.rollback(save_point="weekly_report")
			frappe.log_error(title=f"Weekly report failed for batch {batch.name}")
	for user, own in reports.items():
		frappe.sendmail(
			recipients=get_email_address(user),
			subject=_("Weekly report: {0}").format(own[0].title)
			if len(own) == 1
			else _("Weekly report: your {0} batches").format(len(own)),
			template="batch_weekly_report",
			args={"batches": own},
		)


def _nudge(batch: frappe._dict, instructors: list[str]) -> None:
	for learner in batch.at_risk:
		if len(learner["signs"]) >= NUDGE_SIGNS:
			frappe.sendmail(
				recipients=get_email_address(learner["user"]),
				reply_to=get_email_address(instructors[0]) if instructors else None,
				subject=_("Checking in: {0}").format(batch.title),
				template="batch_nudge",
				args={"title": batch.title, **learner},
			)
