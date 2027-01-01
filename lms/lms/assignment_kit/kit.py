"""The kit: the teacher's base kit checked, and built into what students download.

The teacher uploads a base kit (`upload_base_kit`), picks its instruction file and
lists the files students send back (`additional_submission_files`). Saving the
assignment (`validate_kit`, from the LMS Assignment controller) checks it all and
builds the kit: the base kit, `submit.py`, `.assets/config.json` and
`.assets/fingerprint.py` (lms/lms/kit_fingerprint.py, unchanged), zipped under one
top folder and stored as the private File in `kit`. The config inside that File is
the server's own copy (`server_config`); a student's copy is never trusted.
"""

import fnmatch
import hashlib
import io
import ipaddress
import json
import os
import re
import tempfile
import zipfile
from urllib.parse import urlsplit

import frappe
import yaml
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, get_url

from lms.lms import kit_fingerprint
from lms.lms.access.assessment import can_access_assessment
from lms.lms.assignment_attachment import ARCHIVES, is_document, stored_content
from lms.lms.assignment_kit.upload import receive_upload, refuse_type, store_upload
from lms.lms.course_package_upload import SKIPPED_NAMES
from lms.lms.group_work import group_max
from lms.lms.group_work.contributions import for_kit
from lms.lms.learner_methods import allow_learners
from lms.lms.submission_archive import uncompress
from lms.lms.submission_batch import told_batch

Files = list[tuple[str, bytes]]  # (path, content)
ASSIGNMENT = "LMS Assignment"
SUBMISSION = "LMS Assignment Submission"
SUBMIT_PY = os.path.join(os.path.dirname(__file__), "submit.py")
FINGERPRINT_PY = os.path.splitext(kit_fingerprint.__file__)[0] + ".py"
CONFIG = ".assets/config.json"
CONFIG_SUM = ".assets/config.sum"  # submit.py warns when config.json no longer matches
SYSTEM_FILES = SKIPPED_NAMES | {"__MACOSX", ".DS_Store"}
JUNK = SYSTEM_FILES | {"__pycache__", ".ipynb_checkpoints"}
RESERVED_TOP = (".assets", "tests")
ANSWER_LIKE = ("solution*", "answer*", "*key*", "reference*")
# submit.py's BARE_NAME; lms/tests/test_assignment_kit.py checks the two agree.
BARE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,99}")
# Fields whose change gives students a different kit: locked once anyone submits.
KIT_FIELDS = ("kit_source", "kit_instruction_file", "additional_submission_files")
# The methods whose tests run; Manual + Automatic also has a manual part (mixed.py).
AUTOMATIC_METHODS = ("Automatic", "Manual + Automatic")
LOCK_OVERRIDE_ROLES = {"Moderator", "System Manager"}
LIMITS = {  # field: (default, cap field in LMS Settings)
	"test_timeout": (5, "max_test_timeout"),
	"test_memory": (2, "max_test_memory"),
	"test_cpus": (1, "max_test_cpus"),
}


def sha256_file(path: str) -> str:
	with open(path, "rb") as f:
		return hashlib.sha256(f.read()).hexdigest()


def pdf_name(instruction_file: str) -> str:
	return os.path.splitext(instruction_file)[0] + ".pdf"


# --- Reading an uploaded archive ---------------------------------------------------


def read_archive(file_url: str, unwrap: bool = True) -> list[tuple[str, bytes]]:
	"""The files of a stored archive as (path, bytes), within Frappe's extraction
	limits, without junk (__MACOSX/, .DS_Store, __pycache__/...). With `unwrap`, a
	single top folder holding everything is removed."""
	url = (file_url or "").split("?", 1)[0]
	content = stored_content(url)
	if content is None:
		frappe.throw(_("The uploaded file {0} is missing.").format(url))
	files = [(p, d) for p, d in uncompress(content, os.path.basename(url)) if not JUNK & set(p.split("/"))]
	tops = {p.split("/", 1)[0] for p, _d in files}
	if unwrap and len(tops) == 1 and all("/" in p for p, _d in files):
		top = tops.pop()
		files = [(p[len(top) + 1 :], d) for p, d in files]
	return files


def _is_notebook(content: bytes) -> bool:
	try:
		notebook = json.loads(content)
	except ValueError:
		return False
	return isinstance(notebook, dict) and "nbformat" in notebook and isinstance(notebook.get("cells"), list)


INSTRUCTION_CHECKS = {".ipynb": _is_notebook, ".docx": is_document, ".odt": is_document}


def instruction_choices(files: Files) -> list[str]:
	"""Top-level files that can be the instruction file, checked by content."""
	return sorted(
		path
		for path, data in files
		if "/" not in path
		and (check := INSTRUCTION_CHECKS.get(os.path.splitext(path)[1].lower()))
		and check(data)
	)


def answer_like(files: Files) -> list[str]:
	return [
		path
		for path, _d in files
		if any(fnmatch.fnmatch(path.rsplit("/", 1)[-1].lower(), pattern) for pattern in ANSWER_LIKE)
	]


def check_base_kit(files: Files) -> None:
	refused = sorted({p for p, _d in files if p == "submit.py" or p.split("/", 1)[0] in RESERVED_TOP})
	if refused:
		frappe.throw(
			_("The base kit can't hold submit.py, .assets/ or tests/, which the server adds: {0}").format(
				", ".join(refused)
			)
		)
	if not instruction_choices(files):
		frappe.throw(_("The base kit needs an instruction file at its top level: a .ipynb, .docx or .odt."))
	environment_yml(files)


def check_test_kit(files: Files) -> None:
	others = sorted(p for p, _d in files if not p.startswith("tests/"))
	if others:
		frappe.throw(_("A test kit holds only a tests/ folder. Remove: {0}").format(", ".join(others)))
	if not any(re.fullmatch(r"tests/test_[^/]*\.py", p) for p, _d in files):
		frappe.throw(_("A test kit needs at least one test_*.py directly in tests/."))


ENVIRONMENT_MAX = 64 * 1024


def environment_yml(files: Files) -> str:
	"""The base kit's environment.yml, checked and cut to its channels and dependencies
	(a name or prefix would point the build elsewhere): the text the runner builds the
	tests' image from, so kits with the same environment share one. "" without one."""
	content = dict(files).get("environment.yml")
	if content is None:
		return ""
	if len(content) > ENVIRONMENT_MAX:
		frappe.throw(_("environment.yml is over 64 KB."))
	try:
		data = yaml.safe_load(content)
	except yaml.YAMLError as e:
		frappe.throw(_("environment.yml isn't valid YAML: {0}").format(e))
	if not isinstance(data, dict) or not isinstance(data.get("dependencies"), list):
		frappe.throw(_("environment.yml needs a dependencies list."))
	channels = data.get("channels") or []

	def spec(dep: object) -> bool:
		if isinstance(dep, dict):  # a pip: list
			return (
				set(dep) == {"pip"}
				and isinstance(dep["pip"], list)
				and all(isinstance(p, str) for p in dep["pip"])
			)
		return isinstance(dep, str)

	if not (isinstance(channels, list) and all(isinstance(c, str) for c in channels)) or not all(
		spec(dep) for dep in data["dependencies"]
	):
		frappe.throw(
			_(
				"environment.yml may hold channels (names) and dependencies (package specs and a pip: list) only."
			)
		)
	kept = (
		{"channels": channels, "dependencies": data["dependencies"]}
		if channels
		else {"dependencies": data["dependencies"]}
	)
	return yaml.safe_dump(kept, sort_keys=False)


# --- Submission paths --------------------------------------------------------------


def extra_paths(doc: Document) -> list[dict]:
	"""`additional_submission_files` as [{path, expected_to_match, generated}]: generated
	paths are made by the notebook, so Automatic grading regenerates them."""
	rows = frappe.parse_json(doc.get("additional_submission_files") or "[]") or []
	return [
		{
			"path": str(row.get("path") or "").strip(),
			"expected_to_match": bool(row.get("expected_to_match")),
			"generated": bool(row.get("generated")),
		}
		for row in rows
		if isinstance(row, dict)
	]


def check_paths(paths: list[str], instruction_file: str) -> None:
	taken = (instruction_file, pdf_name(instruction_file))
	for path in paths:
		name = path.rstrip("/")
		parts = name.split("/")
		if not name or any(not BARE_NAME.fullmatch(p) or p.endswith((".", " ")) for p in parts):
			frappe.throw(
				_(
					"{0} isn't a plain relative path: use letters, digits, '.', '_', '-' and spaces, "
					"with no '..' or hidden parts."
				).format(path)
			)
		if name == "submit.py" or parts[0] in RESERVED_TOP:
			frappe.throw(_("{0} is reserved for the kit itself.").format(path))
		if name in taken:
			frappe.throw(_("{0} is already submitted as the instruction file or its PDF.").format(path))
	for i, path in enumerate(paths):
		for j, other in enumerate(paths):
			if i != j and (path == other or (other.endswith("/") and path.startswith(other))):
				frappe.throw(_("{0} is listed twice, or inside the listed folder {1}.").format(path, other))


# --- Building the kit --------------------------------------------------------------


def _is_local(host: str | None) -> bool:
	host = (host or "").lower()
	if host == "localhost" or host.endswith(".localhost"):
		return True
	try:
		return ipaddress.ip_address(host).is_loopback
	except ValueError:
		return False


def _site_url() -> str:
	url = get_url()
	if urlsplit(url).scheme != "https" and not _is_local(urlsplit(url).hostname):
		frappe.throw(
			_(
				"The site's address is {0}, so submit.py couldn't send work safely. Set host_name in "
				"the site config to its https:// address first."
			).format(url)
		)
	return url


def fingerprints(files: Files) -> dict:
	with tempfile.TemporaryDirectory() as folder:
		result = {}
		for i, (path, data) in enumerate(files):
			disk = os.path.join(folder, f"{i}{os.path.splitext(path)[1]}")
			with open(disk, "wb") as f:
				f.write(data)
			result[path] = kit_fingerprint.fingerprint(disk)
		return result


def kit_content(doc: Document, files: Files | None = None, site_url: str | None = None) -> bytes:
	"""The kit students download, as zip bytes. Checks the base kit, the instruction
	file and the submission paths on the way."""
	files = files if files is not None else read_archive(doc.kit_source)
	check_base_kit(files)
	choices = instruction_choices(files)
	if not doc.kit_instruction_file and len(choices) == 1:
		doc.kit_instruction_file = choices[0]
	if doc.kit_instruction_file not in choices:
		frappe.throw(_("Choose the instruction file: {0}.").format(", ".join(choices)))
	instruction = doc.kit_instruction_file
	if any(path == pdf_name(instruction) for path, _d in files):
		frappe.throw(
			_("Remove {0} from the base kit: that name is for the student's PDF.").format(
				pdf_name(instruction)
			)
		)
	rows = extra_paths(doc)
	extra = [row["path"] for row in rows]
	check_paths(extra, instruction)
	config = {
		"version": 2,
		"lms_base_url": site_url or _site_url(),
		"lms_assignment": doc.name,
		"assignment_id": doc.name,
		"instruction_file": instruction,
		"submission_files": [instruction, pdf_name(instruction), *extra],
		"generated_files": [row["path"] for row in rows if row["generated"]],
		"base_files": fingerprints(files),
		"submit_py": sha256_file(SUBMIT_PY),
		"fingerprint_py": sha256_file(FINGERPRINT_PY),
	}
	folders = {p.rsplit("/", 1)[0] + "/" for p, _d in files if "/" in p}
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
		for path, data in files:
			zf.writestr(f"{doc.name}/{path}", data)
		for path in extra:
			folder = path if path.endswith("/") else (path.rsplit("/", 1)[0] + "/" if "/" in path else "")
			if folder and not any(f.startswith(folder) for f in folders):
				zf.mkdir(f"{doc.name}/{folder}")  # shows as an empty folder when unzipped
				folders.add(folder)  # once, though several paths share it
		with open(SUBMIT_PY, "rb") as f:
			zf.writestr(f"{doc.name}/submit.py", f.read())
		with open(FINGERPRINT_PY, "rb") as f:
			zf.writestr(f"{doc.name}/.assets/fingerprint.py", f.read())
		text = json.dumps(config, indent=2)
		zf.writestr(f"{doc.name}/{CONFIG}", text)
		zf.writestr(f"{doc.name}/{CONFIG_SUM}", hashlib.sha256(text.encode()).hexdigest() + "\n")
	return buffer.getvalue()


def store_kit(doc: Document, content: bytes) -> str:
	"""Store the kit as a private File on the assignment, replacing the last one."""
	old = doc.get("kit")
	# nosemgrep: lms-unjustified-ignore-permissions - the server's own build of a kit the saver may edit, or that a learner may download
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{doc.name}.zip",
			"is_private": 1,
			"content": content,
			"attached_to_doctype": ASSIGNMENT,
			"attached_to_name": doc.name,
			"attached_to_field": "kit",
		}
	).insert(ignore_permissions=True)
	if old and frappe.db.exists(ASSIGNMENT, doc.name):
		# Frappe won't delete a File an Attach field still names.
		frappe.db.set_value(ASSIGNMENT, doc.name, "kit", file.file_url, update_modified=False)
	for name in frappe.get_all(
		"File",
		{"file_url": old, "attached_to_doctype": ASSIGNMENT, "attached_to_name": doc.name},
		pluck="name",
	):
		# nosemgrep: lms-unjustified-ignore-permissions - the replaced build of this very kit
		frappe.delete_doc("File", name, ignore_permissions=True)
	return file.file_url


def _zip_files(content: bytes) -> dict:
	"""{path: bytes} of a built kit, without its top folder."""
	with zipfile.ZipFile(io.BytesIO(content)) as zf:
		return {
			info.filename.split("/", 1)[1]: zf.read(info)
			for info in zf.infolist()
			if not info.is_dir() and "/" in info.filename
		}


def kit_files(assignment: str) -> dict:
	"""{path: bytes} of the assignment's kit as built, submit.py included."""
	url = frappe.db.get_value(ASSIGNMENT, assignment, "kit")
	content = url and stored_content(url.split("?", 1)[0])
	return _zip_files(content) if content else {}


def server_config(assignment: str) -> dict | None:
	"""The server's own copy of the kit's .assets/config.json; None without a kit."""
	data = kit_files(assignment).get(CONFIG)
	return json.loads(data) if data else None


# --- Saving the assignment ---------------------------------------------------------


def validate_kit(doc: Document) -> None:
	"""LMS Assignment validate: an Assignment Kit's rules, and its build."""
	if doc.type != "Assignment Kit":
		return
	if not doc.enable_scheduling or not doc.schedule_end:
		frappe.throw(
			_("An Assignment Kit needs a submission deadline: enable scheduling and set Schedule End.")
		)
	_check_lock(doc)
	if doc.get("grading_method") in AUTOMATIC_METHODS:
		_check_automatic(doc)
	if doc.test_kit and doc.has_value_changed("test_kit"):
		check_test_kit(read_archive(doc.test_kit, unwrap=False))
	if doc.kit_source and (not doc.kit or any(doc.has_value_changed(f) for f in KIT_FIELDS)):
		doc.kit = store_kit(doc, kit_content(doc))
	if (
		doc.get("grading_method") in AUTOMATIC_METHODS
		and doc.kit_instruction_file
		and not doc.kit_instruction_file.endswith(".ipynb")
	):
		frappe.throw(
			_(
				"Automatic grading runs the student's notebook to make the outputs it tests, "
				"so the instruction file must be a .ipynb."
			)
		)
	if any(doc.has_value_changed(f) for f in ("kit_source", "test_gpu", "grading_method")):
		# Built again, from the new environment, when the tests are next due.
		doc.test_image, doc.test_image_status, doc.test_image_log = None, "", ""


def _check_lock(doc: Document) -> None:
	if doc.is_new() or not any(doc.has_value_changed(f) for f in KIT_FIELDS):
		return
	if LOCK_OVERRIDE_ROLES & set(frappe.get_roles()):
		return
	if frappe.db.exists(SUBMISSION, {"assignment": doc.name}):
		frappe.throw(
			_(
				"Students have submitted already, so the base kit, instruction file and submission files "
				"can't change: earlier students would have a different kit."
			)
		)


def _check_automatic(doc: Document) -> None:
	if flt(doc.max_marks) <= 0:
		frappe.throw(_("Automatic grading needs Max Marks above 0."))
	if doc.grading_method == "Automatic" and doc.get("use_rubric"):
		frappe.throw(_("Automatic grading has no rubric: choose Manual + Automatic for a graded part."))
	if doc.grading_method == "Manual + Automatic" and not 0 < flt(doc.test_marks) < group_max(doc):
		frappe.throw(
			_(
				"The manual and automatic parts each need marks: set the automatic part's marks above 0 "
				"and below Max Marks ({0})."
			).format(group_max(doc))
		)
	if not doc.test_kit:
		frappe.throw(_("Automatic grading needs a test kit."))
	_check_limits(doc)


def _check_limits(doc: Document) -> None:
	"""The test run's limits: a default for each one left empty, and within the site's caps."""
	settings = frappe.get_cached_doc("LMS Settings")
	for field, (default, cap_field) in LIMITS.items():
		if not flt(doc.get(field)):
			doc.set(field, default)
		cap = flt(settings.get(cap_field))
		if flt(doc.get(field)) <= 0 or (cap and flt(doc.get(field)) > cap):
			frappe.throw(
				_("{0} must be above 0 and at most the site's cap ({1}).").format(
					doc.meta.get_label(field), cap
				)
			)
	if doc.test_gpu and not cint(settings.get("allow_test_gpu")):
		frappe.throw(_("This site doesn't allow a GPU for tests."))


# --- Endpoints ---------------------------------------------------------------------


def _staff_editing(assignment: str) -> Document:
	doc = frappe.get_doc(ASSIGNMENT, assignment)
	doc.check_permission("write")
	return doc


def _receive_archive() -> str:
	upload = frappe.request.files.get("file")
	name = (upload.filename or "") if upload else ""
	ext = next((ext for ext in ARCHIVES if name.lower().endswith(ext)), None)
	if not ext:
		refuse_type()
	received = receive_upload(upload, ARCHIVES[ext])
	try:
		return store_upload(received, name, ext).file_url
	finally:
		received.discard()


@frappe.whitelist(methods=["POST"])
def upload_base_kit(assignment: str) -> dict:
	"""Store a base kit for the form: its files with sizes, the instruction-file
	choices and the names that look like answers. Saving the assignment builds it."""
	_staff_editing(assignment)
	file_url = _receive_archive()
	files = read_archive(file_url)
	check_base_kit(files)
	return {
		"file_url": file_url,
		"files": [{"path": p, "size": len(d)} for p, d in sorted(files)],
		"choices": instruction_choices(files),
		"answer_like": answer_like(files),
	}


@frappe.whitelist(methods=["POST"])
def upload_test_kit(assignment: str) -> dict:
	"""Store a test kit for the form, and list its files. Saving the assignment uses it."""
	_staff_editing(assignment)
	file_url = _receive_archive()
	files = read_archive(file_url, unwrap=False)
	check_test_kit(files)
	return {"file_url": file_url, "files": [{"path": p, "size": len(d)} for p, d in sorted(files)]}


@frappe.whitelist(methods=["GET"])
def get_kit_files(assignment: str) -> dict:
	"""For the form: the saved base kit's files, choices and answer-like names."""
	doc = _staff_editing(assignment)
	if not doc.kit_source:
		return {"files": [], "choices": [], "answer_like": []}
	files = read_archive(doc.kit_source)
	return {
		"files": [{"path": p, "size": len(d)} for p, d in sorted(files)],
		"choices": instruction_choices(files),
		"answer_like": answer_like(files),
	}


def for_learner(content: bytes, assignment: str) -> bytes:
	"""A built kit, its config naming the batch it is downloaded for. submit.py reports it, and
	the server takes the archive only for that batch (submission_grace.py). Group work adds its
	contribution.csv, one more submission file."""
	batch = told_batch(ASSIGNMENT, assignment, frappe.session.user)
	added, files = for_kit(assignment)
	if not batch and not files:
		return content
	out = io.BytesIO()
	with zipfile.ZipFile(io.BytesIO(content)) as kit, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
		top = kit.namelist()[0].split("/", 1)[0]
		config = {**json.loads(kit.read(f"{top}/{CONFIG}")), "batch": batch, **added}
		config["submission_files"] += list(files)
		text = json.dumps(config, indent=2)
		changed = {
			f"{top}/{CONFIG}": text,
			f"{top}/{CONFIG_SUM}": hashlib.sha256(text.encode()).hexdigest() + "\n",
		}
		for info in kit.infolist():
			zf.writestr(info, changed.get(info.filename) or kit.read(info))
		for path, data in files.items():
			zf.writestr(f"{top}/{path}", data)
	return out.getvalue()


def is_stale(config: dict | None) -> bool:
	return not config or (config.get("submit_py"), config.get("fingerprint_py")) != (
		sha256_file(SUBMIT_PY),
		sha256_file(FINGERPRINT_PY),
	)


@allow_learners
@frappe.whitelist(methods=["GET"])
def download_kit(assignment: str) -> None:
	"""The kit, for anyone who can open the assignment, before and after the deadline: it
	is part of the brief. A kit built with an older submit.py or fingerprint.py is rebuilt
	first."""
	if frappe.db.get_value(ASSIGNMENT, assignment, "type") != "Assignment Kit":
		frappe.throw(_("This assignment has no kit."))
	if not can_access_assessment(ASSIGNMENT, assignment):
		frappe.throw(_("You do not have access to this assignment."), frappe.PermissionError)
	doc = frappe.get_doc(ASSIGNMENT, assignment)
	if not doc.kit:
		frappe.throw(_("The kit isn't ready yet."))
	content = stored_content(doc.kit.split("?", 1)[0])
	if content is None or is_stale(json.loads(_zip_files(content).get(CONFIG) or "null")):
		content = kit_content(doc)
		# A GET isn't committed, so the stored kit is replaced in a job, with this request's
		# address: a job has no request, and get_url() there loses a port such as :8000.
		frappe.enqueue(
			rebuild_kit,
			assignment=doc.name,
			site_url=_site_url(),
			deduplicate=True,
			job_id=f"rebuild-kit-{doc.name}",
		)
	content = for_learner(content, doc.name)
	frappe.local.response.update(filename=f"{doc.name}.zip", filecontent=content, type="download")


def rebuild_kit(assignment: str, site_url: str | None = None) -> None:
	doc = frappe.get_doc(ASSIGNMENT, assignment)
	content = kit_content(doc, site_url=site_url)
	frappe.db.set_value(ASSIGNMENT, doc.name, "kit", store_kit(doc, content), update_modified=False)


def validate_batch_window(row: Document) -> None:
	"""LMS Batch Assessment Setting validate: a batch window for a kit closes too."""
	if (
		row.assessment_type == ASSIGNMENT
		and (row.schedule_start or row.schedule_end)
		and not row.schedule_end
		and frappe.db.get_value(ASSIGNMENT, row.assessment_name, "type") == "Assignment Kit"
	):
		frappe.throw(_("An Assignment Kit's batch window needs a close."))
