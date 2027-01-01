"""Automatic grading of an Assignment Kit on the grading runner (grading_runner/).

Never at submission: `start_due_runs` (every 5 minutes) starts a run for each
submission of an Automatic kit once its learner's deadline is 2 hours past, when
every submission is final. The tests' image (the base kit's environment.yml) is
asked for then, the first time any run is due, and the runs start once it is built.
`poll_runner` (every minute) collects finished runs and finished image builds; the
runner never calls the site. `remove_unused_images` (hourly) removes an image once
no run is pending and the assignment's batches are over. A result is final as it
arrives while the submission is Not Graded, or was graded automatically before:
`graded_by` = Automatic and no grader recorded
(grading_lock.py). Marks a person set stay.
"""

import hashlib
import json
import time
from datetime import timedelta

import frappe
import requests
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document
from frappe.utils import flt, get_datetime, now_datetime, today

from lms.lms.access.assessment_placements import running_batches
from lms.lms.access.submission import require_grader
from lms.lms.assignment_attachment import stored_content
from lms.lms.assignment_kit.kit import (
	ASSIGNMENT,
	AUTOMATIC_METHODS,
	CONFIG,
	SUBMISSION,
	environment_yml,
	kit_files,
	read_archive,
)
from lms.lms.assignment_kit.mixed import is_mixed, tests_max
from lms.lms.batch_assessment import apply_batch_window, own_window
from lms.lms.frozen_batch import is_frozen
from lms.lms.group_work import work_of
from lms.lms.group_work.marks import after_tests
from lms.lms.learner_access import can_read
from lms.lms.learner_methods import allow_learners
from lms.lms.result_release import is_held
from lms.lms.submission_archive import compress
from lms.lms.utils import get_lms_route

TESTS_AFTER = timedelta(hours=2)
ATTEMPTS = 3
GRADED = ("Pass", "Fail")


class RunnerError(Exception):
	def __init__(self, message: str, status: int | None = None) -> None:
		super().__init__(message)
		self.status = status  # the runner's HTTP status, when it answered


def _runner(method: str, path: str, **kwargs: object) -> dict:
	settings = frappe.get_cached_doc("LMS Settings")
	if not settings.get("grading_runner_url"):
		raise RunnerError("No grading runner is set in LMS Settings.")
	token = settings.get_password("grading_runner_token", raise_exception=False) or ""
	try:
		response = requests.request(
			method,
			settings.grading_runner_url.rstrip("/") + path,
			headers={"Authorization": f"Bearer {token}"},
			timeout=120,
			**kwargs,
		)
		response.raise_for_status()
		return response.json()
	except requests.HTTPError as e:
		raise RunnerError(str(e), e.response.status_code) from None
	except (requests.RequestException, ValueError) as e:
		raise RunnerError(str(e)) from None


def limits(assignment: Document) -> dict:
	return {
		"timeout_minutes": flt(assignment.test_timeout),
		"memory_gb": flt(assignment.test_memory),
		"cpus": flt(assignment.test_cpus),
		"gpu": bool(assignment.test_gpu),
	}


def tests_hash(assignment: Document) -> str:
	"""The test kit and limits a run used, so a stale result shows."""
	content = stored_content((assignment.test_kit or "").split("?", 1)[0]) or b""
	return hashlib.sha256(content + json.dumps(limits(assignment), sort_keys=True).encode()).hexdigest()


# --- The image ---------------------------------------------------------------------


def image_ready(assignment: str) -> bool:
	"""Whether the assignment's runs can start: its image is Ready, or Failed (the runs
	then fail with its log, and the authors are told). Asked of the runner each time,
	which answers Ready at once when it has the image and builds it otherwise."""
	status = frappe.db.get_value(ASSIGNMENT, assignment, "test_image_status")
	if status not in ("Building", "Failed"):
		doc = frappe.get_doc(ASSIGNMENT, assignment)
		try:
			image = _runner(
				"POST",
				"/images",
				json={
					"environment": environment_yml(read_archive(doc.kit_source)) if doc.kit_source else "",
					"base": "lms-grader-gpu" if doc.test_gpu else "lms-grader",
				},
			)
		except RunnerError:
			return False  # the runner is down: asked again on the next tick
		status = image["status"]
		frappe.db.set_value(
			ASSIGNMENT,
			assignment,
			{
				"test_image": image["image"],
				"test_image_status": status,
				"test_image_log": image.get("log", ""),
			},
			update_modified=False,
		)
	return status in ("Ready", "Failed")


def needs_image(assignment: str) -> bool:
	"""While a run is pending, or a batch using the assignment (or, with none, its own
	window plus the 2 hours) isn't over."""
	doc = frappe.db.get_value(ASSIGNMENT, assignment, ["grading_method", "schedule_end"], as_dict=True)
	if doc.grading_method not in AUTOMATIC_METHODS:
		return False
	submitted = {"assignment": assignment, "assignment_attachment": ["is", "set"]}
	if frappe.db.exists(SUBMISSION, {**submitted, "auto_status": ["is", "not set"]}) or frappe.db.exists(
		SUBMISSION, {**submitted, "auto_status": ["in", ["Queued", "Running"]]}
	):
		return True
	batches = running_batches(ASSIGNMENT, assignment)
	if batches:
		return bool(
			frappe.get_all(
				"LMS Batch",
				filters={"name": ["in", batches]},
				or_filters=[["end_date", ">=", today()], ["end_date", "is", "not set"]],
				limit=1,
			)
		)
	return bool(doc.schedule_end) and now_datetime() <= get_datetime(doc.schedule_end) + TESTS_AFTER


def remove_unused_images() -> None:
	"""Hourly: the runner's kit images that no assignment needs any more are removed,
	those of a changed environment included. One is built again if tests are due later
	(a re-run, say). shortcut: assumes the runner serves this site only; a shared
	runner needs its images listed per site."""
	try:
		present = set(_runner("GET", "/images")["images"])
	except (RunnerError, KeyError):
		return
	needed = {
		row.test_image
		for row in frappe.get_all(ASSIGNMENT, {"test_image": ["is", "set"]}, ["name", "test_image"])
		if needs_image(row.name)
	}
	for image in sorted(present - needed):
		try:
			_runner("DELETE", f"/images/{image}")
		except RunnerError:
			continue  # in use, or the runner is down: next hour
		for name in frappe.get_all(ASSIGNMENT, {"test_image": image}, pluck="name"):
			frappe.db.set_value(
				ASSIGNMENT, name, {"test_image": None, "test_image_status": ""}, update_modified=False
			)


# --- Starting runs -----------------------------------------------------------------


def is_due(assignment: str, batch: str | None) -> bool:
	"""`batch`: the submission's."""
	if is_frozen(batch):
		return False
	window = apply_batch_window(own_window(ASSIGNMENT, assignment), ASSIGNMENT, assignment, batch)
	end = window.get("schedule_end")
	return bool(end) and now_datetime() > get_datetime(end) + TESTS_AFTER


def start_due_runs() -> None:
	"""Every 5 minutes: queue a run for each submission due for its tests."""
	for assignment in frappe.get_all(
		ASSIGNMENT, {"type": "Assignment Kit", "grading_method": ["in", AUTOMATIC_METHODS]}, pluck="name"
	):
		_start_due(assignment)


def _start_due(assignment: str) -> None:
	due = [
		row.name
		for row in frappe.get_all(
			SUBMISSION,
			{
				"assignment": assignment,
				"assignment_attachment": ["is", "set"],
				"auto_status": ["is", "not set"],
			},
			["name", "batch"],
		)
		if is_due(assignment, row.batch)
	]
	if due and image_ready(assignment):
		for name in due:
			_queue_run(name)


def _queue_run(submission: str) -> None:
	# Claimed now, so the next tick doesn't start it again.
	frappe.db.set_value(
		SUBMISSION, submission, {"auto_status": "Queued", "auto_run": None}, update_modified=False
	)
	frappe.enqueue(start_run, submission=submission, queue="long", enqueue_after_commit=True)


def run_bundle(assignment: Document, submission: Document) -> bytes:
	"""The run's work folder as a .tar.zst, in layers, each over the last: the kit as
	built (without submit.py); from the submission, only the files the server's copy of
	.assets/config.json lists as submission files (the instruction file among them) and
	not as generated, since the notebook's run makes those again; the test kit. The
	kit's data and config stay the teacher's."""
	work = {path: data for path, data in kit_files(assignment.name).items() if path != "submit.py"}
	config = json.loads(work[CONFIG])

	def under(path: str, entries: list[str]) -> bool:
		return any(path == e or (e.endswith("/") and path.startswith(e)) for e in entries)

	for path, data in read_archive(submission.assignment_attachment, unwrap=False):
		if under(path, config["submission_files"]) and not under(path, config.get("generated_files", [])):
			work[path] = data
	work.update(read_archive(assignment.test_kit, unwrap=False))
	return compress(sorted(work.items()), "zst")


def start_run(submission: str) -> None:
	from lms.lms.archive_review import is_current, unpack

	doc = frappe.get_doc(SUBMISSION, submission)
	if not is_current(doc):
		unpack(doc)  # records submitted_incomplete
	image = frappe.db.get_value(
		ASSIGNMENT, doc.assignment, ["test_image_status", "test_image_log"], as_dict=True
	)
	if image.test_image_status == "Failed":
		return _fail(
			doc, _("The test image couldn't be built:\n{0}").format((image.test_image_log or "")[-4000:])
		)
	reason = ""
	for attempt in range(ATTEMPTS):
		if attempt:
			time.sleep(30 * attempt)
		assignment = frappe.get_doc(ASSIGNMENT, doc.assignment)
		try:
			if assignment.test_image_status != "Ready":
				raise RunnerError(f"The test image isn't ready ({assignment.test_image_status}).")
			run = _runner(
				"POST",
				"/runs",
				files={"bundle": ("bundle.tar.zst", run_bundle(assignment, doc))},
				data={"spec": json.dumps({"image": assignment.test_image, "limits": limits(assignment)})},
			)["run"]
		except (RunnerError, KeyError) as e:
			reason = str(e)
			continue
		frappe.db.set_value(
			SUBMISSION,
			submission,
			{"auto_run": run, "auto_status": "Queued", "auto_tests_hash": tests_hash(assignment)},
			update_modified=False,
		)
		return
	_fail(doc, reason)


def _fail(doc: Document, reason: str) -> None:
	frappe.db.set_value(
		SUBMISSION,
		doc.name,
		{"auto_status": "Error", "auto_report": json.dumps({"error": reason})},
		update_modified=False,
	)
	assignment = frappe.get_doc(ASSIGNMENT, doc.assignment)
	instructors = {row.author for row in assignment.get("authors") or [] if row.author} or {assignment.owner}
	make_notification_logs(
		frappe._dict(
			{
				"subject": _("Automatic tests couldn't run for {0}'s submission to {1}").format(
					doc.member_name or doc.member, frappe.bold(assignment.title)
				),
				"email_content": reason,
				"document_type": SUBMISSION,
				"document_name": doc.name,
				"type": "Alert",
				"link": get_lms_route(f"assignment-submission/{doc.assignment}/{doc.name}"),
			}
		),
		sorted(instructors),
	)


# --- Results -----------------------------------------------------------------------


def score(tests: list, max_marks: float) -> float:
	total = sum(flt(t.get("weight", 1)) for t in tests)
	passed = sum(flt(t.get("weight", 1)) for t in tests if t.get("outcome") == "passed")
	return round(passed / total * flt(max_marks), 2) if total else 0.0


def apply_result(submission: str, run: dict) -> None:
	"""A finished run: its report, and the marks when they are the tests' to set."""
	doc = frappe.get_doc(SUBMISSION, submission)
	result = run.get("result") or {}
	limit = run.get("stopped")  # "timeout" or "memory": the student's result, not an Error
	if (not result or result.get("error")) and limit not in ("timeout", "memory"):
		return _fail(
			doc,
			result.get("error") or _("The run ended without a result.\n{0}").format(run.get("output", "")),
		)
	max_marks = tests_max(doc.assignment)  # the automatic part on Manual + Automatic (mixed.py)
	tests = [t for t in result.get("tests") or [] if isinstance(t, dict)]
	if limit:
		tests = [t if t.get("outcome") == "passed" else {**t, "outcome": "failed"} for t in tests]
	report = {
		"tests": tests,
		"cell_errors": result.get("cell_errors") or [],
		"skipped_shell": result.get("skipped_shell") or [],
		"run_seconds": result.get("run_seconds"),
		"stopped": {"timeout": "Timed out", "memory": "Out of memory"}.get(limit, ""),
		"output": (run.get("output") or "")[-4000:],
	}
	doc.auto_score = score(tests, max_marks) if tests or limit else 0.0
	doc.auto_report = json.dumps(report)
	doc.auto_ran_on = now_datetime()
	doc.auto_status = "Done"
	if not is_mixed(doc.assignment) and (doc.status not in GRADED or doc.graded_by == "Automatic"):
		doc.obtained_marks = doc.auto_score
		doc.status = "Pass"  # or Fail, as grade_assignment_by_marks finds
	doc.flags.graded_by_tests = True  # grading_lock.py, and mixed.py adds the manual part
	# nosemgrep: lms-unjustified-ignore-permissions - the scheduler records the runner's result
	doc.save(ignore_permissions=True)
	after_tests(doc)


def poll_runner() -> None:
	"""Every minute: finished runs and image builds."""
	for row in frappe.get_all(
		SUBMISSION,
		{"auto_status": ["in", ["Queued", "Running"]], "auto_run": ["is", "set"]},
		["name", "auto_run", "auto_status"],
	):
		_collect_run(row)
	for row in frappe.get_all(
		ASSIGNMENT, {"test_image_status": "Building", "test_image": ["is", "set"]}, ["name", "test_image"]
	):
		_collect_image(row)


def _collect_run(row: frappe._dict) -> None:
	try:
		run = _runner("GET", f"/runs/{row.auto_run}")
	except RunnerError:
		return  # the runner is down: try again next minute
	if run.get("status") in ("queued", "running"):
		if run["status"] == "running" and row.auto_status != "Running":
			frappe.db.set_value(SUBMISSION, row.name, "auto_status", "Running", update_modified=False)
		return
	try:
		apply_result(row.name, run)
	except Exception:
		frappe.log_error(title=f"Could not record the tests of {row.name}")


def _collect_image(row: frappe._dict) -> None:
	try:
		image = _runner("GET", f"/images/{row.test_image}")
	except RunnerError as e:
		if e.status == 404:  # the runner restarted mid-build: asked for again when due
			frappe.db.set_value(ASSIGNMENT, row.name, "test_image_status", "", update_modified=False)
		return
	if image.get("status") != "Building":
		found = {"test_image_status": image["status"], "test_image_log": image.get("log", "")}
		frappe.db.set_value(ASSIGNMENT, row.name, found, update_modified=False)


# --- Endpoints ---------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def rerun_tests(submission: str | None = None, assignment: str | None = None) -> int:
	"""Run the tests again on one submission, or on every one of the assignment that
	is past its learner's deadline plus 2 hours. Returns how many were queued."""
	if submission:
		doc = frappe.get_doc(SUBMISSION, submission)
		require_grader(doc)
		rows = [doc]
	else:
		frappe.get_doc(ASSIGNMENT, assignment).check_permission("write")
		rows = frappe.get_all(
			SUBMISSION,
			{"assignment": assignment, "assignment_attachment": ["is", "set"]},
			["name", "assignment", "batch"],
		)
	due = [row.name for row in rows if is_due(row.assignment, row.batch)]
	if not due:
		return 0
	assignment = rows[0].assignment
	# Cleared, so they start with the rest once the image is ready; a failed image is tried again.
	frappe.db.set_value(
		SUBMISSION, {"name": ["in", due]}, {"auto_status": None, "auto_run": None}, update_modified=False
	)
	if frappe.db.get_value(ASSIGNMENT, assignment, "test_image_status") == "Failed":
		frappe.db.set_value(ASSIGNMENT, assignment, "test_image_status", "", update_modified=False)
	_start_due(assignment)
	return len(due)


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_test_results(submission: str) -> dict | None:
	"""A student's own test outcomes, once their grade is final: the score and each
	test's name and outcome, never the test source, data or messages."""
	if not frappe.db.exists(SUBMISSION, submission) or not can_read(SUBMISSION, submission):
		frappe.throw(_("You cannot read this submission."), frappe.PermissionError)
	doc = frappe.get_doc(SUBMISSION, submission)
	work = work_of(doc)
	if doc.status not in GRADED or work.auto_status != "Done":
		return None
	if doc.member == frappe.session.user and is_held(doc.batch, ASSIGNMENT, doc.assignment, doc.member):
		return None
	report = frappe.parse_json(work.auto_report or "{}") or {}
	in_part = is_mixed(doc.assignment) or doc.assignment_group
	return {
		"score": work.auto_score,
		"max_marks": tests_max(doc.assignment) if in_part else doc.max_marks,
		"stopped": report.get("stopped", ""),
		"tests": [{"name": t.get("name"), "outcome": t.get("outcome")} for t in report.get("tests") or []],
	}
