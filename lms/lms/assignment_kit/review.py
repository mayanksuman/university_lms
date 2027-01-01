"""What the server works out when it unpacks a kit submission, and the Same files report.

`check_submission` runs after archive_review.unpack (in the review, nightly, or
before an automatic run). Against the server's own config it records the listed
files missing and folders empty (`submitted_incomplete`); it fingerprints every
extracted file (`file_hashes`, the checked manifest) and compares them with the
archive's .assets/manifest.json (`manifest_issues`). The archive is never changed.
"""

import hashlib
import json
import os
from collections import defaultdict
from collections.abc import Collection

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms import kit_fingerprint
from lms.lms.access.assessment import can_administer_assessment
from lms.lms.access.submission import require_grader
from lms.lms.assignment_kit.kit import ASSIGNMENT, AUTOMATIC_METHODS, SUBMISSION, extra_paths, server_config

MANIFEST = ".assets/manifest.json"
EMPTY = hashlib.sha256(b"").hexdigest()


def _sha256(path: str) -> str:
	digest = hashlib.sha256()
	with open(path, "rb") as f:
		while chunk := f.read(1024 * 1024):
			digest.update(chunk)
	return digest.hexdigest()


def _extracted(folder: str) -> dict:
	found = {}
	for base, _dirs, names in os.walk(folder):
		for name in names:
			path = os.path.join(base, name)
			found[os.path.relpath(path, folder).replace(os.sep, "/")] = path
	return found


def incomplete(submission_files: list[str], paths: Collection[str]) -> list[str]:
	missing = []
	for entry in submission_files:
		if entry.endswith("/"):
			if not any(p.startswith(entry) for p in paths):
				missing.append(_("{0} was empty").format(entry))
		elif entry not in paths:
			missing.append(_("{0} was missing").format(entry))
	return missing


def manifest_issues(manifest_path: str | None, hashes: dict) -> list[str]:
	try:
		with open(manifest_path) as f:
			listed = json.load(f)["files"]
		if not isinstance(listed, dict):
			raise TypeError
	except (OSError, TypeError, ValueError, KeyError):
		return [_("The archive has no readable manifest ({0}).").format(MANIFEST)]
	issues = []
	for path in sorted(set(listed) | set(hashes)):
		if path not in hashes:
			issues.append(_("{0} is in the manifest but not in the archive").format(path))
		elif path not in listed:
			issues.append(_("{0} is in the archive but not in the manifest").format(path))
		elif listed[path] != hashes[path]["fingerprint"]:
			issues.append(_("{0} differs from the manifest").format(path))
	return issues


def check_submission(doc: Document, folder: str) -> None:
	"""After unpacking `doc`'s archive into `folder`: record what it lacks and how it
	compares with its manifest."""
	config = server_config(doc.assignment)
	if not config:
		return
	found = _extracted(folder)
	hashes = {
		path: {"fingerprint": kit_fingerprint.fingerprint(disk), "sha256": _sha256(disk)}
		for path, disk in found.items()
		if path != MANIFEST
	}
	frappe.db.set_value(
		SUBMISSION,
		doc.name,
		{
			"submitted_incomplete": "; ".join(incomplete(config["submission_files"], hashes)),
			"file_hashes": json.dumps(hashes, sort_keys=True),
			"manifest_issues": "\n".join(manifest_issues(found.get(MANIFEST), hashes)),
		},
		update_modified=False,
	)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_kit_review(submission: str) -> dict:
	"""For graders, beside the files: what was missing, the manifest check and the
	automatic run."""
	from lms.lms.assignment_kit.grading import tests_hash
	from lms.lms.assignment_kit.mixed import is_mixed, tests_max, waiting_for

	doc = frappe.get_doc(SUBMISSION, submission)
	require_grader(doc)
	assignment = frappe.get_doc(ASSIGNMENT, doc.assignment)
	automatic = assignment.get("grading_method") in AUTOMATIC_METHODS
	mixed = is_mixed(assignment.name)
	return {
		"submitted_incomplete": doc.submitted_incomplete or "",
		"manifest_issues": doc.manifest_issues or "",
		"automatic": automatic,
		"auto_status": doc.auto_status,
		"auto_score": doc.auto_score,
		"auto_report": frappe.parse_json(doc.auto_report) if doc.auto_report else None,
		"stale": bool(automatic and doc.auto_tests_hash and doc.auto_tests_hash != tests_hash(assignment)),
		"graded_by": doc.graded_by,
		"status": doc.status,
		"obtained_marks": doc.obtained_marks,
		"max_marks": doc.max_marks or assignment.max_marks,
		"tests_max": tests_max(assignment.name) if mixed else doc.max_marks or assignment.max_marks,
		"mixed": mixed,  # Manual + Automatic
		"waiting_for": waiting_for(doc) if mixed else "",
		"manual_marks": doc.manual_marks if doc.manual_graded else None,
		"evaluator_name": doc.evaluator_name,
	}


def _is_empty(fingerprint: str) -> bool:
	return fingerprint.endswith(":" + EMPTY)


@frappe.whitelist(methods=["POST"])  # it may unpack archives first
def get_same_files(assignment: str) -> dict:
	"""Files that two or more learners submitted with the same fingerprint. A file
	unchanged from the base kit (its fingerprint is any of the server's base_files),
	an empty one and the kit's own .assets/ files are left out. Matches under a path
	marked "expected to match" come back apart."""
	from lms.lms.archive_review import is_current, unpack

	if not can_administer_assessment(ASSIGNMENT, assignment):
		frappe.throw(_("Only the assignment's staff can do this."), frappe.PermissionError)
	doc = frappe.get_doc(ASSIGNMENT, assignment)
	config = server_config(assignment) or {"base_files": {}}
	unchanged = set(config["base_files"].values())
	expected = [row["path"] for row in extra_paths(doc) if row["expected_to_match"]]
	# get_list, not get_all: a TA of one batch sharing the assignment sees their batch's only.
	rows = frappe.get_list(
		SUBMISSION,
		filters={"assignment": assignment, "assignment_attachment": ["is", "set"]},
		fields=["name", "assignment", "member", "member_name", "assignment_attachment", "file_hashes"],
	)
	groups = defaultdict(list)
	for row in rows:
		if not is_current(row) or not row.file_hashes:
			unpack(row)
			row.file_hashes = frappe.db.get_value(SUBMISSION, row.name, "file_hashes")
		for path, hashes in (frappe.parse_json(row.file_hashes or "{}") or {}).items():
			fingerprint = hashes["fingerprint"]
			if path.startswith(".assets/") or fingerprint in unchanged or _is_empty(fingerprint):
				continue
			groups[fingerprint].append(
				{"submission": row.name, "member": row.member, "member_name": row.member_name, "path": path}
			)
	matches, expected_matches = [], []
	for fingerprint, files in groups.items():
		if len({f.pop("member") for f in files}) < 2:  # user IDs stay on the server
			continue
		match = {
			"check": "bytes" if fingerprint.startswith("sha256:") else "content",
			"files": sorted(files, key=lambda f: (f["member_name"] or "", f["path"])),
		}
		is_expected = all(
			any(f["path"] == e or (e.endswith("/") and f["path"].startswith(e)) for e in expected)
			for f in files
		)
		(expected_matches if is_expected else matches).append(match)
	return {"matches": matches, "expected": expected_matches}
