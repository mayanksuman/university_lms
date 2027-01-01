# ruff: noqa: ANN001, ANN002, ANN003, ANN201, ANN202, ANN204, ANN206
"""pytest plugin of the grading runner (ASSIGNMENT_KIT_SPEC.md §6.2), baked into its images.

The run's work folder is the kit as the server built it, over it only the student's
files that the server's config lists as submission files and not as made by the
notebook (never the kit's data), and the test kit's tests/ over that
(lms/lms/assignment_kit/grading.py run_bundle). `.assets/config.json` (the
server's copy) names the instruction file. When it is a notebook, it runs once, top
to bottom, in one IPython shell, at the start of the session:
- a cell that raises is recorded and the next cell runs;
- each file it writes stops at 25 MB (the write fails in its cell, recorded);
- `!shell` lines are skipped and recorded, `input()` gets end-of-input, plots use Agg.
Tests get its namespace as the `nb` fixture and weigh themselves with
`@pytest.mark.marks(n)` (default 1). The result goes to $RESULT (default
/out/result.json). Without a readable config the result has an "error": the run is
an Error, not zero marks.

A teacher can run it on their own machine to check a test kit:
    PYTHONPATH=/path/to/grading_runner RESULT=result.json python -m pytest -p lms_grader tests/
"""

import builtins
import json
import os
import resource
import signal
import time
import types

import pytest

CONFIG = ".assets/config.json"
MAX_FILE_BYTES = 25 * 1024 * 1024  # each file the notebook writes
_ns = None
_report = {"error": "", "instruction_file": None, "cell_errors": [], "skipped_shell": [], "tests": []}


def instruction_file() -> str:
	try:
		with open(CONFIG, encoding="utf-8") as f:
			config = json.load(f)
	except (OSError, ValueError) as e:
		raise RuntimeError(f"{CONFIG} is missing or unreadable: {e}") from None
	name = config.get("instruction_file") if isinstance(config, dict) else None
	if not isinstance(name, str) or not name:
		raise RuntimeError(f"{CONFIG} names no instruction_file")
	return name


def _no_input(*args, **kwargs):
	raise EOFError("input() isn't available during grading")


def pytest_configure(config):
	config.addinivalue_line("markers", "marks(n): the test's weight (default 1)")


def pytest_sessionstart(session):
	global _ns
	try:
		notebook = _report["instruction_file"] = instruction_file()
	except RuntimeError as e:
		_report["error"] = str(e)
		return
	if not notebook.endswith(".ipynb") or not os.path.exists(notebook):
		return
	os.environ["MPLBACKEND"] = "Agg"
	builtins.input = _no_input
	import nbformat
	from IPython.core.interactiveshell import InteractiveShell

	shell = InteractiveShell.instance()
	shell.system = _report["skipped_shell"].append
	shell.getoutput = lambda cmd, *a, **k: _report["skipped_shell"].append(cmd)
	cells = nbformat.read(notebook, as_version=4).cells
	limits = resource.getrlimit(resource.RLIMIT_FSIZE)
	cap = MAX_FILE_BYTES if limits[1] == resource.RLIM_INFINITY else min(MAX_FILE_BYTES, limits[1])
	signal.signal(signal.SIGXFSZ, signal.SIG_IGN)  # a write past the cap fails, not the process
	resource.setrlimit(resource.RLIMIT_FSIZE, (cap, limits[1]))
	started = time.monotonic()
	try:
		for i, cell in enumerate(cells):
			if cell.cell_type != "code":
				continue
			result = shell.run_cell(cell.source, silent=True)
			if not result.success:
				err = result.error_in_exec or result.error_before_exec
				_report["cell_errors"].append({"cell": i, "error": f"{type(err).__name__}: {err}"[:2000]})
	finally:
		resource.setrlimit(resource.RLIMIT_FSIZE, limits)
	_report["run_seconds"] = round(time.monotonic() - started, 1)
	_ns = shell.user_ns


class _Notebook(types.SimpleNamespace):
	def __getattr__(self, name):
		raise AttributeError(f"the notebook defines no `{name}`")


@pytest.fixture(scope="session")
def nb():
	if _report["error"]:
		pytest.fail(_report["error"])
	if _ns is None:
		pytest.fail(f"there is no notebook to run: {_report['instruction_file']} is missing or not an .ipynb")
	return _Notebook(**{k: v for k, v in _ns.items() if not k.startswith("_")})


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
	outcome = yield
	marker = item.get_closest_marker("marks")
	outcome.get_result().weight = marker.args[0] if marker else 1


def pytest_runtest_logreport(report):
	# One entry per test: its call, or its setup when a fixture failed.
	if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
		crash = getattr(report.longrepr, "reprcrash", None)
		_report["tests"].append(
			{
				"name": report.nodeid.split("::")[-1],
				"outcome": "passed" if report.passed else "failed",
				"weight": report.weight,
				"message": str(crash.message)[:500] if report.failed and crash else "",
			}
		)
	_write()  # after every test, so a run stopped at its limit still has a result


def pytest_sessionfinish(session):
	_write()


def _write():
	with open(os.environ.get("RESULT", "/out/result.json"), "w") as f:
		json.dump(_report, f, indent=1)
