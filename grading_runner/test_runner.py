"""Tests of the grading runner and its pytest plugin.

    cd grading_runner && python3 -m pytest -q test_runner.py

The plugin tests need pytest, IPython and nbformat. The Docker tests run only with
RUNNER_DOCKER_TESTS=1, on a host where `docker build -t lms-grader -f
images/Dockerfile .` was run.
"""

import io
import json
import os
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("RUNNER_TOKEN", "test-token")

import runner  # noqa: E402

NOTEBOOK = {
	"nbformat": 4,
	"nbformat_minor": 5,
	"metadata": {},
	"cells": [
		{"cell_type": "markdown", "metadata": {}, "source": "# Task"},
		{"cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None, "source": "1 / 0"},
		{
			"cell_type": "code",
			"metadata": {},
			"outputs": [],
			"execution_count": None,
			"source": "!pip install x",
		},
		{
			"cell_type": "code",
			"metadata": {},
			"outputs": [],
			"execution_count": None,
			"source": "try:\n    name = input()\nexcept EOFError:\n    name = 'eof'\n"
			"def double(x):\n    return 2 * x\n"
			"import os\nos.makedirs('output', exist_ok=True)\nopen('output/r.csv', 'w').write('a\\n1\\n')\n",
		},
	],
}

TESTS = """
import os
import pytest

@pytest.mark.marks(3)
def test_double(nb):
    assert nb.double(2) == 4

def test_input_got_eof(nb):
    assert nb.name == 'eof'

def test_submitted_output_kept():
    assert open('output/submitted.csv').read() == 'uploaded'

def test_fails():
    assert False, 'expected'

def test_missing_name(nb):
    nb.normalise
"""


def work_folder(instruction="instructions.ipynb", config=True) -> str:
	folder = tempfile.mkdtemp()
	os.makedirs(os.path.join(folder, ".assets"))
	os.makedirs(os.path.join(folder, "tests"))
	os.makedirs(os.path.join(folder, "output"))
	if config:
		with open(os.path.join(folder, ".assets", "config.json"), "w") as f:
			json.dump({"version": 2, "instruction_file": instruction}, f)
	with open(os.path.join(folder, "instructions.ipynb"), "w") as f:
		json.dump(NOTEBOOK, f)
	with open(os.path.join(folder, "output", "submitted.csv"), "w") as f:
		f.write("uploaded")
	with open(os.path.join(folder, "tests", "test_task.py"), "w") as f:
		f.write(TESTS)
	return folder


def run_plugin(folder: str) -> dict:
	result = os.path.join(folder, "result.json")
	subprocess.run(
		[sys.executable, "-m", "pytest", "-q", "-p", "lms_grader", "-p", "no:cacheprovider", "tests/"],
		cwd=folder,
		env={**os.environ, "PYTHONPATH": HERE, "RESULT": result},
		capture_output=True,
	)
	with open(result) as f:
		return json.load(f)


class TestPlugin(unittest.TestCase):
	def test_the_notebook_runs_once_and_tests_see_it(self):
		report = run_plugin(work_folder())
		outcomes = {t["name"]: (t["outcome"], t["weight"]) for t in report["tests"]}
		self.assertEqual(outcomes["test_double"], ("passed", 3))
		self.assertEqual(outcomes["test_input_got_eof"][0], "passed")
		self.assertEqual(outcomes["test_submitted_output_kept"][0], "passed")
		self.assertEqual(outcomes["test_fails"][0], "failed")
		missing = next(t for t in report["tests"] if t["name"] == "test_missing_name")
		self.assertIn("the notebook defines no `normalise`", missing["message"])
		self.assertEqual([e["cell"] for e in report["cell_errors"]], [1])
		self.assertEqual(report["skipped_shell"], ["pip install x"])
		self.assertEqual(report["error"], "")

	def test_each_file_the_notebook_writes_stops_at_25_mb(self):
		folder = work_folder()
		cells = [
			"open('output/small.bin', 'wb').write(b'x' * 1024)",
			"open('output/big.bin', 'wb').write(b'x' * (26 * 1024 * 1024))",
			"after = 1",
		]
		with open(os.path.join(folder, "instructions.ipynb"), "w") as f:
			json.dump(
				{
					**NOTEBOOK,
					"cells": [
						{
							"cell_type": "code",
							"metadata": {},
							"outputs": [],
							"execution_count": None,
							"source": c,
						}
						for c in cells
					],
				},
				f,
			)
		with open(os.path.join(folder, "tests", "test_task.py"), "w") as f:
			f.write("def test_after(nb):\n    assert nb.after == 1\n")
		report = run_plugin(folder)
		self.assertEqual([e["cell"] for e in report["cell_errors"]], [1])
		self.assertIn("File too large", report["cell_errors"][0]["error"])
		self.assertEqual(os.path.getsize(os.path.join(folder, "output", "small.bin")), 1024)
		self.assertEqual(report["tests"][0]["outcome"], "passed")  # the result was still written

	def test_no_config_is_an_error_not_zero(self):
		report = run_plugin(work_folder(config=False))
		self.assertIn(".assets/config.json", report["error"])

	def test_a_document_kit_has_no_nb(self):
		report = run_plugin(work_folder(instruction="instructions.docx"))
		double = next(t for t in report["tests"] if t["name"] == "test_double")
		self.assertEqual(double["outcome"], "failed")
		self.assertIn("no notebook to run", double["message"])


class TestRunner(unittest.TestCase):
	def test_an_image_is_shared_by_environment(self):
		a = runner.image_name("lms-grader", "dependencies: [pandas=2.2]\n")
		self.assertEqual(a, runner.image_name("lms-grader", "dependencies: [pandas=2.2]\n"))
		self.assertNotEqual(a, runner.image_name("lms-grader", "dependencies: [pandas=2.1]\n"))
		self.assertNotEqual(a, runner.image_name("lms-grader-gpu", "dependencies: [pandas=2.2]\n"))
		self.assertEqual(runner.image_name("lms-grader", "  \n"), "lms-grader")

	def test_blank_and_comment_lines_and_spacing_need_no_new_image(self):
		yml = "name: aiml\ndependencies:\n  - python=3.14\n  - numpy\n"
		same = "# AI and ML lab\n\nname: aiml   \ndependencies:\n\n    # core\n    - python=3.14\n\t- numpy\n"
		self.assertEqual(runner.image_name("lms-grader", yml), runner.image_name("lms-grader", same))
		self.assertNotEqual(
			runner.image_name("lms-grader", yml), runner.image_name("lms-grader", yml + "  - scipy\n")
		)
		self.assertEqual(runner.image_name("lms-grader", "# only a comment\n\n"), "lms-grader")

	def test_a_kits_environment_is_its_own_and_base_is_left_alone(self):
		image = runner.image_name("lms-grader", "dependencies: [numpy]\n")
		written = {}

		def docker(command, **kwargs):
			with open(os.path.join(command[-1], "Dockerfile")) as f:
				written["Dockerfile"] = f.read()
			return subprocess.CompletedProcess(command, 0, "", "")

		with patch.object(runner.subprocess, "run", side_effect=docker), patch.dict(runner.images, {}):
			runner._build(image, "lms-grader", "dependencies: [numpy]\n")
		dockerfile = written["Dockerfile"]
		self.assertIn("conda env create -p /opt/kit -f /tmp/environment.yml", dockerfile)
		self.assertIn("conda install -y -p /opt/kit pytest nbformat ipython", dockerfile)
		self.assertNotIn("-n base", dockerfile)
		for name, python in ((image, "/opt/kit/bin/python"), ("lms-grader", "python")):
			state = {"image": name, "limits": {"memory_gb": 1, "cpus": 1, "gpu": False}}
			with self.subTest(image=name), patch.dict(runner.runs, {"r": state}):
				command = runner._docker_command("r", "/w", "/o")
				self.assertEqual(command[command.index(name) + 1], python)

	def test_limits_above_the_caps_are_refused(self):
		ok = {"timeout_minutes": 5, "memory_gb": 2, "cpus": 1}
		self.assertEqual(runner.check_limits(ok)["cpus"], 1)
		for bad in ({**ok, "cpus": 99}, {**ok, "memory_gb": 0}, {**ok, "gpu": True}):
			with self.subTest(bad=bad), patch.object(runner, "HAS_GPU", False), self.assertRaises(ValueError):
				runner.check_limits(bad)

	def test_a_kits_image_is_removed_unless_in_use(self):
		image = runner.image_name("lms-grader", "dependencies: [numpy]\n")
		self.assertFalse(runner.remove_image("lms-grader"), "a base image stays")
		with patch.dict(runner.runs, {"r": {"status": "running", "image": image}}):
			with self.assertRaises(ValueError):
				runner.remove_image(image)
		with (
			patch.object(runner.subprocess, "run") as docker,
			patch.dict(runner.images, {image: {"status": "Ready"}}),
		):
			self.assertTrue(runner.remove_image(image))
			self.assertNotIn(image, runner.images)
		self.assertEqual(docker.call_args.args[0][1:], ["image", "rm", image])

	def test_gpu_runs_queue_apart_to_go_one_at_a_time(self):
		limits = {"timeout_minutes": 5, "memory_gb": 2, "cpus": 1}
		with (
			tempfile.TemporaryDirectory() as data,
			patch.object(runner, "DATA", data),
			patch.object(runner, "HAS_GPU", True),
			patch.object(runner, "waiting", runner.queue.Queue()),
			patch.object(runner, "gpu_waiting", runner.queue.Queue()),
			patch.dict(runner.images, {"img": {"status": "Ready"}}),
		):
			cpu = runner.queue_run(b"x", {"image": "img", "limits": limits})
			gpu = runner.queue_run(b"x", {"image": "img", "limits": {**limits, "gpu": True}})
			self.assertEqual(runner.waiting.get_nowait(), cpu)
			self.assertEqual(runner.gpu_waiting.get_nowait(), gpu)
			self.assertTrue(runner.waiting.empty())
		for run in (cpu, gpu):
			runner.runs.pop(run, None)

	def test_a_bundle_and_spec_are_read_from_multipart(self):
		body = (
			b'--x\r\nContent-Disposition: form-data; name="bundle"; filename="b.tar.zst"\r\n\r\n\x00\x01\r\n'
			b'--x\r\nContent-Disposition: form-data; name="spec"\r\n\r\n{"image": "i"}\r\n--x--\r\n'
		)
		fields = runner.parse_multipart("multipart/form-data; boundary=x", body)
		self.assertEqual(fields["bundle"], b"\x00\x01")
		self.assertEqual(json.loads(fields["spec"]), {"image": "i"})

	def test_a_wrong_token_is_refused(self):
		server = ThreadingHTTPServer(("127.0.0.1", 0), runner.Handler)
		threading.Thread(target=server.serve_forever, daemon=True).start()
		self.addCleanup(server.shutdown)
		url = f"http://127.0.0.1:{server.server_port}/runs/nope"
		for token, status in (("wrong", 401), (os.environ["RUNNER_TOKEN"], 404)):
			request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
			with self.subTest(token=token), self.assertRaises(urllib.error.HTTPError) as caught:
				urllib.request.urlopen(request)
			self.assertEqual(caught.exception.code, status)

	def test_an_idle_runner_stops_and_a_busy_one_waits(self):
		server = ThreadingHTTPServer(("127.0.0.1", 0), runner.Handler)
		self.addCleanup(server.server_close)
		with patch.dict(runner.runs, {"r": {"status": "running"}}), patch.object(runner, "last_request", 0):
			stopper = threading.Thread(target=runner.stop_when_idle, args=(server, 0.005), daemon=True)
			stopper.start()
			serving = threading.Thread(target=server.serve_forever, daemon=True)
			serving.start()
			time.sleep(0.5)
			self.assertTrue(serving.is_alive(), "stopped during a run")
			runner.runs["r"]["status"] = "finished"
			serving.join(5)
			self.assertFalse(serving.is_alive(), "still serving while idle")

	def test_it_takes_the_socket_systemd_passes(self):
		listener = socket.create_server(("127.0.0.1", 0))
		port = listener.getsockname()[1]
		code = (
			"import os, threading, runner\n"
			"os.dup2(int(os.environ['FD']), 3)  # where systemd puts it\n"
			"os.environ['LISTEN_PID'] = str(os.getpid())\n"
			"server = runner.make_server()\n"
			"print(server.server_address[1], flush=True)\n"
			"threading.Thread(target=server.serve_forever, daemon=True).start()\n"
			"import time; time.sleep(5)\n"
		)
		child = subprocess.Popen(
			[sys.executable, "-c", code],
			cwd=HERE,
			env={**os.environ, "LISTEN_FDS": "1", "FD": str(listener.fileno())},
			pass_fds=(listener.fileno(),),
			stdout=subprocess.PIPE,
			text=True,
		)
		self.addCleanup(child.kill)
		listener.close()
		self.assertEqual(int(child.stdout.readline()), port)
		request = urllib.request.Request(
			f"http://127.0.0.1:{port}/runs/nope", headers={"Authorization": "Bearer x"}
		)
		with self.assertRaises(urllib.error.HTTPError) as caught:
			urllib.request.urlopen(request, timeout=5)
		self.assertEqual(caught.exception.code, 401)


def bundle(folder: str) -> bytes:
	out = io.BytesIO()
	with tarfile.open(fileobj=out, mode="w:zst") as tar:
		tar.add(folder, arcname=".")
	return out.getvalue()


@unittest.skipUnless(os.environ.get("RUNNER_DOCKER_TESTS") == "1", "needs Docker and the lms-grader image")
class TestDocker(unittest.TestCase):
	def setUp(self):
		patcher = patch.object(runner, "DATA", tempfile.mkdtemp())
		patcher.start()
		self.addCleanup(patcher.stop)
		os.makedirs(os.path.join(runner.DATA, "runs"))

	def run_tests(self, tests: str, **limits) -> dict:
		folder = work_folder()
		with open(os.path.join(folder, "tests", "test_task.py"), "w") as f:
			f.write(tests)
		spec = {"image": "lms-grader", "limits": {"timeout_minutes": 1, "memory_gb": 1, "cpus": 1, **limits}}
		run = runner.queue_run(bundle(folder), spec)
		runner.execute(run)
		return runner.runs[run]

	def test_there_is_no_network(self):
		state = self.run_tests(
			"import socket\ndef test_net():\n    socket.create_connection(('1.1.1.1', 80), timeout=5)\n"
		)
		self.assertEqual(state["result"]["tests"][0]["outcome"], "failed")

	def test_the_time_limit_stops_a_run(self):
		state = self.run_tests("import time\ndef test_slow():\n    time.sleep(600)\n", timeout_minutes=0.2)
		self.assertEqual(state["stopped"], "timeout")

	def test_the_memory_limit_stops_a_run(self):
		state = self.run_tests("def test_big():\n    x = bytearray(3 * 1024 ** 3)\n", memory_gb=0.5)
		self.assertEqual(state["stopped"], "memory")

	def test_the_notebook_runs_inside(self):
		started = time.time()
		state = self.run_tests(TESTS)
		self.assertLess(time.time() - started, 60)
		passed = {t["name"] for t in state["result"]["tests"] if t["outcome"] == "passed"}
		self.assertIn("test_double", passed)


if __name__ == "__main__":
	unittest.main()
