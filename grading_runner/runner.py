# ruff: noqa: ANN001, ANN002, ANN003, ANN201, ANN202, ANN204, ANN206
"""The grading runner (ASSIGNMENT_KIT_SPEC.md §6.3): runs Assignment Kit tests in Docker.

A small HTTP service, standard library only, deployed apart from the Frappe site and
ideally on its own machine. Every call needs `Authorization: Bearer $RUNNER_TOKEN`.
Put it behind a reverse proxy that ends HTTPS.

    POST   /images        {"environment": "<environment.yml>", "base": "lms-grader"} -> {image, status}
    GET    /images                                                      -> {images: kit images present}
    GET    /images/<image>                                              -> {image, status, log}
    DELETE /images/<image> removes a kit's image (never a base image) -> {removed}
    POST   /runs          multipart: bundle (.tar.zst), spec (JSON: image, limits) -> {run}
    GET    /runs/<run>    -> {run, status, result, output, stopped, seconds}
    DELETE /runs/<run>    cancels a queued or running run

Settings (environment): RUNNER_TOKEN (required), RUNNER_PORT (18800), RUNNER_DATA
(./runner-data), RUNNER_SLOTS (runs at a time, 2; GPU runs go one at a time, beside them), RUNNER_GPU (1 or 0; found with
nvidia-smi and nvidia-ctk when unset), RUNNER_DOCKER (docker; podman works too), and caps RUNNER_MAX_MINUTES (60),
RUNNER_MAX_MEMORY_GB (16), RUNNER_MAX_CPUS (8), enforced again here, and
RUNNER_IDLE_MINUTES (0, never): exit after that long with nothing to do.

Started by systemd socket activation (systemd/ in this folder), it takes the socket
systemd listens on, so with RUNNER_IDLE_MINUTES it runs only while there is work: the
site's next request starts it again, and a request made while it exits waits for it.

Each run: a fresh container from the assignment's image, no network, the run's
memory and CPUs, a non-root user, no capabilities, no-new-privileges, a pids limit,
a read-only root with a writable /work and /tmp, killed at the time limit, output
kept to the last 64 KB, removed after the run with its files. Run states are kept as
JSON under RUNNER_DATA, so a restart loses no finished result.

Python 3.14+ (tar.zst through the standard library).
"""

import hashlib
import hmac
import json
import os
import queue
import shutil
import socket
import subprocess
import tarfile
import tempfile
import threading
import time
import uuid
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DOCKER = os.environ.get("RUNNER_DOCKER", "docker")
DATA = os.path.abspath(os.environ.get("RUNNER_DATA", "runner-data"))
SLOTS = int(os.environ.get("RUNNER_SLOTS", "2"))
IDLE_MINUTES = float(os.environ.get("RUNNER_IDLE_MINUTES", "0"))


def _has_gpu() -> bool:
	if os.environ.get("RUNNER_GPU") in ("0", "1"):
		return os.environ["RUNNER_GPU"] == "1"
	if not shutil.which("nvidia-ctk"):  # no NVIDIA Container Toolkit: containers can't reach the GPU
		return False
	try:
		return subprocess.run(["nvidia-smi"], capture_output=True).returncode == 0
	except OSError:
		return False


HAS_GPU = _has_gpu()
CAPS = {
	"timeout_minutes": float(os.environ.get("RUNNER_MAX_MINUTES", "60")),
	"memory_gb": float(os.environ.get("RUNNER_MAX_MEMORY_GB", "16")),
	"cpus": float(os.environ.get("RUNNER_MAX_CPUS", "8")),
}
BASES = {"lms-grader", "lms-grader-gpu"}
OUTPUT_TAIL = 64 * 1024
MAX_BUNDLE = 256 * 1024 * 1024
UID = "1000:1000"

images: dict = {}  # image -> {status, log}
runs: dict = {}  # run -> state
lock = threading.Lock()
last_request = time.monotonic()  # the site's last authorised call
waiting: queue.Queue = queue.Queue()
gpu_waiting: queue.Queue = queue.Queue()  # GPU runs, one at a time, beside the slots


def queue_for(run: str) -> queue.Queue:
	return gpu_waiting if runs[run]["limits"].get("gpu") else waiting


# --- Images ------------------------------------------------------------------------


# Where a kit's environment.yml is installed in its image: an environment of its own,
# so nothing the kit asks for can change, or ask conda to remove, the base environment
# conda itself lives in (pytorch for Python 3.15 and conda's own build can't share one).
KIT_PREFIX = "/opt/kit"
# The grader's own needs (as images/Dockerfile puts in base), added to the kit's.
GRADER_PACKAGES = "pytest nbformat ipython"


def environment_key(environment: str) -> str:
	"""environment.yml as it counts for the cache: each line stripped, blank and comment
	lines left out, so a reworded comment or re-indented file needs no new image."""
	lines = (line.strip() for line in environment.splitlines())
	return "\n".join(line for line in lines if line and not line.startswith("#"))


def image_name(base: str, environment: str) -> str:
	"""Cached by base and environment.yml, so kits with the same environment share it."""
	key = environment_key(environment)
	if not key:
		return base
	return f"{base}-{hashlib.sha256(f'{base}\n{key}'.encode()).hexdigest()[:16]}"


def image_exists(image: str) -> bool:
	return subprocess.run([DOCKER, "image", "inspect", image], capture_output=True).returncode == 0


def request_image(base: str, environment: str) -> dict:
	if base not in BASES:
		raise ValueError(f"unknown base image {base}")
	image = image_name(base, environment)
	with lock:
		known = images.get(image)
		if known and known["status"] != "Failed":
			return {"image": image, **known}
		if image_exists(image):
			images[image] = {"status": "Ready", "log": ""}
		elif image == base:
			images[image] = {"status": "Failed", "log": f"The base image {base} isn't built on this host."}
		else:
			images[image] = {"status": "Building", "log": ""}
			threading.Thread(target=_build, args=(image, base, environment), daemon=True).start()
		return {"image": image, **images[image]}


def _build(image: str, base: str, environment: str) -> None:
	with tempfile.TemporaryDirectory() as context:
		with open(os.path.join(context, "environment.yml"), "w") as f:
			f.write(environment)
		with open(os.path.join(context, "Dockerfile"), "w") as f:
			# The network is on for the build only. One layer, cleaned in it: the image
			# stays as small as the environment allows.
			f.write(
				# The kit's environment goes to KIT_PREFIX, base stays as built; the
				# grader's packages join it, in the kit's own python version.
				f"FROM {base}\nUSER root\nCOPY environment.yml /tmp/environment.yml\n"
				f"RUN PIP_NO_CACHE_DIR=1 conda env create -p {KIT_PREFIX} -f /tmp/environment.yml"
				f" && conda install -y -p {KIT_PREFIX} {GRADER_PACKAGES}"
				" && conda clean -afy\nUSER 1000:1000\n"
			)
		done = subprocess.run([DOCKER, "build", "-t", image, context], capture_output=True, text=True)
	with lock:
		images[image] = {
			"status": "Ready" if done.returncode == 0 else "Failed",
			"log": (done.stdout + done.stderr)[-OUTPUT_TAIL:],
		}


def kit_images() -> list[str]:
	"""The kit images Docker holds (named <base>-<hash>), not the bases."""
	listed = subprocess.run(
		[DOCKER, "image", "ls", "--format", "{{.Repository}}"], capture_output=True, text=True
	).stdout.split()
	return sorted(
		{name for name in listed if name not in BASES and name.startswith(tuple(f"{b}-" for b in BASES))}
	)


def remove_image(image: str) -> bool:
	"""A kit's image, once the site no longer needs it. A base image stays; one a
	queued or running run uses is refused."""
	if image in BASES:
		return False
	with lock:
		if any(r["status"] in ("queued", "running") and r.get("image") == image for r in runs.values()):
			raise ValueError(f"{image} is in use")
		if images.get(image, {}).get("status") == "Building":
			raise ValueError(f"{image} is being built")
		images.pop(image, None)
	subprocess.run([DOCKER, "image", "rm", image], capture_output=True)
	return True


# --- Runs --------------------------------------------------------------------------


def _folder(run: str) -> str:
	return os.path.join(DATA, "runs", run)


def _save(run: str) -> None:
	with open(os.path.join(_folder(run), "state.json"), "w") as f:
		json.dump(runs[run], f)


def check_limits(limits: dict) -> dict:
	clean = {}
	for key, cap in CAPS.items():
		value = float(limits.get(key) or 0)
		if not 0 < value <= cap:
			raise ValueError(f"{key} must be above 0 and at most {cap}")
		clean[key] = value
	clean["gpu"] = bool(limits.get("gpu"))
	if clean["gpu"] and not HAS_GPU:
		raise ValueError("this host has no GPU")
	return clean


def queue_run(bundle: bytes, spec: dict) -> str:
	limits = check_limits(spec.get("limits") or {})
	image = spec.get("image")
	if images.get(image, {}).get("status") != "Ready" and not image_exists(image or "-"):
		raise ValueError(f"image {image} isn't ready")
	run = uuid.uuid4().hex
	os.makedirs(_folder(run))
	with open(os.path.join(_folder(run), "bundle.tar.zst"), "wb") as f:
		f.write(bundle)
	with lock:
		runs[run] = {
			"run": run,
			"status": "queued",
			"image": image,
			"limits": limits,
			"queued_at": time.time(),
		}
		_save(run)
	queue_for(run).put(run)
	return run


def _docker_command(run: str, work: str, out: str) -> list[str]:
	state = runs[run]
	limits = state["limits"]
	memory = f"{limits['memory_gb']}g"
	command = [DOCKER, "run", "--name", f"lms-run-{run}", "--network", "none"]
	command += ["--memory", memory, "--memory-swap", memory, "--cpus", str(limits["cpus"])]
	command += ["--user", UID, "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
	command += ["--pids-limit", "512", "--read-only", "--tmpfs", "/tmp:rw,size=1g"]
	command += ["-v", f"{work}:/work", "-v", f"{out}:/out", "-w", "/work", "-e", "RESULT=/out/result.json"]
	if limits["gpu"]:
		command += ["--gpus", "all"]
	# A kit's image runs its own environment's python; a base image has only base.
	python = "python" if state["image"] in BASES else f"{KIT_PREFIX}/bin/python"
	return command + [
		state["image"],
		python,
		"-m",
		"pytest",
		"-q",
		"-p",
		"lms_grader",
		"-p",
		"no:cacheprovider",
		"tests/",
	]


def _unpack(bundle: str, work: str) -> None:
	with tarfile.open(bundle, "r:zst") as tar:
		tar.extractall(work, filter="data")
	for base, dirs, files in os.walk(work):
		# The container's user must write its outputs; nothing here is secret from it.
		for name in dirs:
			os.chmod(os.path.join(base, name), 0o777)
		for name in files:
			os.chmod(os.path.join(base, name), 0o666)
	os.chmod(work, 0o777)


def execute(run: str) -> None:
	folder = _folder(run)
	work, out = os.path.join(folder, "work"), os.path.join(folder, "out")
	os.makedirs(work)
	os.makedirs(out)
	os.chmod(out, 0o777)
	name = f"lms-run-{run}"
	state = runs[run]
	stopped, output = "", ""
	started = time.monotonic()
	try:
		_unpack(os.path.join(folder, "bundle.tar.zst"), work)
		with lock:
			state["status"] = "running"
			_save(run)
		try:
			done = subprocess.run(
				_docker_command(run, work, out),
				capture_output=True,
				timeout=state["limits"]["timeout_minutes"] * 60,
			)
			output = (done.stdout + done.stderr)[-OUTPUT_TAIL:].decode("utf-8", "replace")
			inspect = subprocess.run(
				[DOCKER, "inspect", "-f", "{{.State.OOMKilled}}", name], capture_output=True, text=True
			)
			if inspect.stdout.strip() == "true":
				stopped = "memory"
		except subprocess.TimeoutExpired as e:
			subprocess.run([DOCKER, "kill", name], capture_output=True)
			output = ((e.stdout or b"") + (e.stderr or b""))[-OUTPUT_TAIL:].decode("utf-8", "replace")
			stopped = "timeout"
		try:
			with open(os.path.join(out, "result.json")) as f:
				result = json.load(f)
		except (OSError, ValueError):
			result = None
		with lock:
			if state["status"] != "cancelled":
				state.update(status="finished", result=result, output=output, stopped=stopped)
	except Exception as e:  # the runner's fault: reported as a run with no result
		with lock:
			state.update(status="finished", result=None, output=f"runner error: {e}", stopped="")
	finally:
		subprocess.run([DOCKER, "rm", "-f", name], capture_output=True)
		with lock:
			state["seconds"] = round(time.monotonic() - started, 1)
			state["finished_at"] = time.time()
			_save(run)
		for path in (work, out, os.path.join(folder, "bundle.tar.zst")):
			shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) else os.path.exists(
				path
			) and os.remove(path)


def worker(source: queue.Queue) -> None:
	while True:
		run = source.get()
		if runs.get(run, {}).get("status") == "queued":
			execute(run)


def cancel(run: str) -> bool:
	with lock:
		state = runs.get(run)
		if not state or state["status"] not in ("queued", "running"):
			return False
		was_running = state["status"] == "running"
		state.update(status="cancelled", finished_at=time.time())
		_save(run)
	if was_running:
		subprocess.run([DOCKER, "kill", f"lms-run-{run}"], capture_output=True)
	return True


def load_state() -> None:
	"""After a restart: finished runs as they were; queued ones queue again; a run cut
	off mid-way has no result, which the site records as an Error."""
	root = os.path.join(DATA, "runs")
	os.makedirs(root, exist_ok=True)
	for run in sorted(os.listdir(root), key=lambda r: os.path.getmtime(os.path.join(root, r))):
		try:
			with open(os.path.join(root, run, "state.json")) as f:
				runs[run] = json.load(f)
		except (OSError, ValueError):
			continue
		if runs[run]["status"] == "running":
			runs[run].update(status="finished", result=None, output="the runner restarted", stopped="")
			_save(run)
		elif runs[run]["status"] == "queued":
			queue_for(run).put(run)


# --- HTTP --------------------------------------------------------------------------


def parse_multipart(content_type: str, body: bytes) -> dict:
	"""{field name: bytes} of a multipart/form-data body."""
	message = BytesParser(policy=HTTP).parsebytes(f"Content-Type: {content_type}\r\n\r\n".encode() + body)
	if not message.is_multipart():
		raise ValueError("expected multipart/form-data")
	return {
		part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
		for part in message.iter_parts()
	}


class Handler(BaseHTTPRequestHandler):
	def _send(self, status: int, body: dict) -> None:
		data = json.dumps(body).encode()
		self.send_response(status)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(data)))
		self.end_headers()
		self.wfile.write(data)

	def _authorised(self) -> bool:
		expected = f"Bearer {os.environ['RUNNER_TOKEN']}"
		if hmac.compare_digest(self.headers.get("Authorization", ""), expected):
			global last_request
			last_request = time.monotonic()
			return True
		self._send(401, {"error": "wrong token"})
		return False

	def _body(self) -> bytes:
		length = int(self.headers.get("Content-Length") or 0)
		if length > MAX_BUNDLE:
			raise ValueError("request too large")
		return self.rfile.read(length)

	def do_GET(self):
		if not self._authorised():
			return
		kind, _, name = self.path.strip("/").partition("/")
		if kind == "images" and not name:
			return self._send(200, {"images": kit_images()})
		with lock:
			if kind == "images" and name in images:
				return self._send(200, {"image": name, **images[name]})
			if kind == "runs" and name in runs:
				return self._send(200, {k: v for k, v in runs[name].items() if k != "limits"})
		if kind == "images" and image_exists(name):
			return self._send(200, {"image": name, "status": "Ready", "log": ""})
		self._send(404, {"error": "not found"})

	def do_POST(self):
		if not self._authorised():
			return
		try:
			if self.path == "/images":
				spec = json.loads(self._body())
				return self._send(
					200, request_image(spec.get("base") or "lms-grader", spec.get("environment") or "")
				)
			if self.path == "/runs":
				fields = parse_multipart(self.headers.get("Content-Type", ""), self._body())
				return self._send(200, {"run": queue_run(fields["bundle"], json.loads(fields["spec"]))})
		except (ValueError, KeyError) as e:
			return self._send(400, {"error": str(e)})
		self._send(404, {"error": "not found"})

	def do_DELETE(self):
		if not self._authorised():
			return
		kind, _, name = self.path.strip("/").partition("/")
		if kind == "images":
			try:
				return self._send(200, {"removed": remove_image(name)})
			except ValueError as e:
				return self._send(409, {"error": str(e)})
		self._send(200 if kind == "runs" and cancel(name) else 404, {})


def busy() -> bool:
	with lock:
		return any(r["status"] in ("queued", "running") for r in runs.values()) or any(
			i["status"] == "Building" for i in images.values()
		)


def stop_when_idle(server: ThreadingHTTPServer, minutes: float) -> None:
	while True:
		time.sleep(min(30, minutes * 60 / 4))
		if not busy() and time.monotonic() - last_request > minutes * 60:
			server.shutdown()
			return


def make_server() -> ThreadingHTTPServer:
	"""On the socket systemd passed (fd 3, sd_listen_fds), else on RUNNER_PORT."""
	if os.environ.get("LISTEN_PID") == str(os.getpid()) and os.environ.get("LISTEN_FDS") == "1":
		server = ThreadingHTTPServer(("", 0), Handler, bind_and_activate=False)
		server.socket.close()
		server.socket = socket.socket(fileno=3)
		server.server_address = server.socket.getsockname()[:2]
		return server
	return ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("RUNNER_PORT", "18800"))), Handler)


def main() -> None:
	if not os.environ.get("RUNNER_TOKEN"):
		raise SystemExit("Set RUNNER_TOKEN.")
	load_state()
	for _ in range(SLOTS):
		threading.Thread(target=worker, args=(waiting,), daemon=True).start()
	if HAS_GPU:  # each GPU run has the GPU to itself
		threading.Thread(target=worker, args=(gpu_waiting,), daemon=True).start()
	server = make_server()
	if IDLE_MINUTES > 0:
		threading.Thread(target=stop_when_idle, args=(server, IDLE_MINUTES), daemon=True).start()
	server.serve_forever()
	server.server_close()  # waits for the requests in hand
	while busy():  # one of them queued a run: finish it before exiting
		time.sleep(5)


if __name__ == "__main__":
	main()
