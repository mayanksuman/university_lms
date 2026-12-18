"""Submit an Assignment Kit: run it from inside the unzipped kit folder.

    python submit.py

It reads .assets/config.json, logs in, runs the notebook (if the instruction file
is one), makes or checks the instruction file's PDF, reports anything missing,
then packs the files the config lists and sends them (ASSIGNMENT_KIT_SPEC.md §5).
Only the PDF stops it, besides a damaged kit, a refused login or a failed send:
everything else is reported and the work is submitted anyway.

The server copies this file into every kit (lms/lms/assignment_kit/submit.py)
and only ever hashes it.
"""

import configparser
import getpass
import hashlib
import importlib
import importlib.metadata
import importlib.util
import io
import ipaddress
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit


def has_module(name):
	try:
		importlib.import_module(name)
		return True
	except ImportError:
		return False


def has_playwright_min(major=1, minor=49):
	try:
		ver = importlib.metadata.version("playwright")
		nums = [int(m.group()) for p in ver.split(".")[:2] if (m := re.match(r"\d+", p))]
		return tuple(nums) >= (major, minor)
	except importlib.metadata.PackageNotFoundError:
		return False


def install_missing():
	"""Install what submit.py needs and lacks, in one pip call, into the Python running
	it, which also runs the notebook: zstd for tar (the stdlib has it from Python 3.14;
	backports.zstd before), requests, nbconvert with webpdf (Playwright 1.49+, for
	--only-shell) and ipykernel, for a notebook saved with the default python3 kernel."""
	missing = [] if has_module("compression.zstd") or has_module("backports.zstd") else ["backports.zstd"]
	missing += [] if has_module("requests") else ["requests"]
	# find_spec, not an import: nbconvert is slow to import. The webpdf extra is Playwright.
	missing += [] if importlib.util.find_spec("nbconvert") else ["nbconvert[webpdf]"]
	missing += [] if has_playwright_min(1, 49) else ["playwright>=1.49,<2.0"]
	missing += [] if importlib.util.find_spec("ipykernel") else ["ipykernel"]

	if not missing:
		return
	print(f"Required {', '.join(missing)} not found. Installing...", flush=True)
	try:
		# sys.executable installs into the Python running this script
		subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])
	except Exception as e:
		print(f"Critical Error: Could not install {', '.join(missing)} automatically.")
		print(f"Reason: {e}")
		sys.exit(1)
	importlib.invalidate_caches()


install_missing()
if has_module("compression.zstd"):
	import tarfile  # Python 3.14+: "w:zst" built in
else:
	tarfile = importlib.import_module("backports.zstd.tarfile")
import requests  # noqa: E402

# --- GLOBALS ---
CONFIG_FILE = ".assets/config.json"
CONFIG_SUM_FILE = ".assets/config.sum"  # config.json as downloaded, digested
MANIFEST_FILE = ".assets/manifest.json"  # packed into the archive
STATE_FILE = ".assets/.last_pack.json"  # local only, never packed
TICKET_FILE = ".assets/.ticket.json"  # local only, never packed
MANIFEST_VERSION = 2  # each file's fingerprint, from .assets/fingerprint.py
CONFIG_VERSION = 2
FINGERPRINT_FILE = ".assets/fingerprint.py"  # the server's kit_fingerprint.py, with the kit
OUT_OF_DATE = "This kit is out of date or damaged; download it again from the assignment page."
EXEC_CELL_TIMEOUT = 300  # maximum seconds per cell
EXEC_TOTAL_TIMEOUT = 1200  # maximum seconds for the whole run
MAX_UPLOAD_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 5
# Each part of a path the kit may pack: a plain name, not "..", not hidden.
BARE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,99}")


# --- FRAPPE LOGIN ---
RC_PATH = os.environ.get("FRAPPE_RC", os.path.expanduser("~/.frapperc"))
TIMEOUT = 30  # seconds


class FrappeError(Exception):
	"""Something went wrong; the message is meant for the person running the script."""


class LoginError(FrappeError):
	"""Signing in failed."""


def server_message(r):
	"""The reason Frappe gave, from a JSON body; None if there is none."""
	try:
		body = r.json()
	except ValueError:
		return None
	if isinstance(body.get("message"), str):
		return body["message"]
	try:
		return json.loads(json.loads(body["_server_messages"])[0])["message"]
	except (KeyError, IndexError, TypeError, ValueError):
		return None


def read_rc(profile="default", path=RC_PATH):
	"""One [profile] section of the rc file, as a dict; {} if there is no file."""
	if not os.path.exists(path):
		return {}
	# Unix only: Windows has no such bits (st_mode always looks readable by all) and
	# guards files with ACLs instead; a file under the user's profile is private.
	if os.name != "nt" and os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
		raise LoginError(f"{path} can be read by other users. Run:  chmod 600 {path}")
	rc = configparser.ConfigParser(interpolation=None)
	try:
		with open(path, encoding="utf-8") as f:
			rc.read_file(f)
	except OSError as e:
		raise LoginError(f"Could not read {path}: {e.strerror}.") from None
	except UnicodeDecodeError:
		raise LoginError(f"{path} is not a text file. Save it as UTF-8 text.") from None
	except configparser.Error as e:
		first = str(e).splitlines()[0]
		raise LoginError(
			f"{path} is not laid out as expected ({first}). It needs [sections] of name = value lines."
		) from None
	if not rc.has_section(profile):
		raise LoginError(f"{path} has no [{profile}] section.")
	return dict(rc[profile])


def is_local(host):
	"""localhost, *.localhost (bench's dev sites) or a loopback address."""
	host = (host or "").lower()
	if host == "localhost" or host.endswith(".localhost"):
		return True
	try:
		return ipaddress.ip_address(host).is_loopback
	except ValueError:
		return False


class Frappe:
	def __init__(self, base):
		self.base = base.rstrip("/")
		self.s = requests.Session()
		self.token = False

	@classmethod
	def connect(cls, profile="default", url=None, key=None, secret=None, user=None, password=None):
		rc = read_rc(profile)

		def pick(arg, env, name):
			return arg or os.environ.get(env) or rc.get(name)

		url = pick(url, "FRAPPE_URL", "url")
		if not url:
			raise LoginError(f"No site URL: add url to [{profile}] in {RC_PATH}, or set FRAPPE_URL.")
		if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
			raise LoginError(f"{url!r} is not a site address. Write it in full, like https://lms.example.org")
		site = cls(url)
		key, secret = pick(key, "FRAPPE_KEY", "key"), pick(secret, "FRAPPE_SECRET", "secret")
		if bool(key) != bool(secret):
			raise LoginError("Only half of the API credentials are set: give both key and secret.")
		if key and secret:
			site.use_token(key, secret)
		else:
			user = pick(user, "FRAPPE_USER", "user") or input("User: ")
			password = pick(password, "FRAPPE_PASSWORD", "password") or getpass.getpass("Password: ")
			site.login(user, password)
		return site

	def require_https(self):
		"""Credentials go only over HTTPS, or to this machine."""
		url = urlsplit(self.base)
		if url.scheme != "https" and not is_local(url.hostname):
			raise LoginError(
				f"Not sending your credentials to {url.hostname} over plain {url.scheme}://, where "
				f"anyone on the network could read them. Use https://{url.netloc} instead."
			)

	def use_token(self, key, secret):
		self.require_https()
		self.s.headers["Authorization"] = f"token {key}:{secret}"
		self.token = True

	def request(self, method, url, **kwargs):
		"""One request, with network trouble turned into a LoginError that says what to check."""
		host = urlsplit(self.base).hostname
		try:
			return self.s.request(method, url, timeout=TIMEOUT, **kwargs)
		except requests.exceptions.SSLError:
			raise FrappeError(
				f"The security certificate of {host} could not be verified. If the site uses your "
				"organisation's own certificate, point REQUESTS_CA_BUNDLE at it."
			) from None
		except requests.exceptions.Timeout:
			raise FrappeError(f"{host} did not answer within {TIMEOUT} seconds. Try again later.") from None
		except requests.exceptions.ConnectionError:
			raise FrappeError(
				f"Could not reach {host}. Check the URL ({self.base}) and your connection."
			) from None
		except requests.exceptions.TooManyRedirects:
			raise FrappeError(f"{self.base} keeps redirecting. Check the URL.") from None

	def login(self, user, password):
		self.require_https()
		r = self.request("POST", f"{self.base}/api/method/login", data={"usr": user, "pwd": password})
		reason = server_message(r)
		if r.status_code == 401:
			if reason in (None, "Invalid login credentials", "Incomplete login details"):
				reason = "Wrong username or password."
			raise LoginError(f"{reason} ({self.base})")
		if r.status_code == 404:
			raise LoginError(f"There is no Frappe site at {self.base}. Check the URL.")
		if r.status_code == 429:
			raise LoginError("Too many login attempts from this machine. Wait a minute and try again.")
		if r.status_code >= 500:
			raise LoginError(
				f"{self.base} had an internal error ({reason or f'HTTP {r.status_code}'}). Try again later."
			)
		try:
			body = r.json()
		except ValueError:
			raise LoginError(f"{self.base} did not answer like a Frappe site. Check the URL.") from None
		if r.ok and "verification" in body:
			raise LoginError(
				"This account uses two-factor login, which this script cannot complete. "
				"Use an API key and secret instead (My Settings > API Access)."
			)
		if not r.ok or body.get("message") not in (
			"Logged In",
			"No App",
		):  # "No App": a website user, e.g. a student
			raise LoginError(f"{self.base} refused the login: {reason or f'HTTP {r.status_code}'}.")
		return body.get("full_name")

	def session_ended(self):
		"""Whether the site now sees this session as Guest."""
		r = self.request("GET", f"{self.base}/api/method/frappe.auth.get_logged_user")
		return r.status_code in (401, 403) or server_message(r) == "Guest"

	def logout(self):
		"""Best effort: a failed logout must not hide the error that ended the script."""
		if not self.token:  # a token has no session to end
			try:
				self.request("POST", f"{self.base}/api/method/logout")
			except FrappeError:
				pass

	def call(self, method, post=False, files=None, **params):
		# Lists and dicts go as JSON strings; the server decodes them.
		params = {k: json.dumps(v) if isinstance(v, list | dict) else v for k, v in params.items()}
		url = f"{self.base}/api/method/{method}"
		if post or files:
			r = self.request("POST", url, data=params, files=files)
		else:
			r = self.request("GET", url, params=params)
		reason = server_message(r)
		if r.status_code == 401:
			raise LoginError(
				"The site did not accept your API key and secret. Check them, or generate new ones "
				"(My Settings > API Access)."
				if self.token
				else "Your session has ended. Log in again."
			)
		if r.status_code == 403:
			if reason == "Invalid Request":  # CSRF check
				raise FrappeError(f"{method} was refused as a cross-site request. Use an API key and secret.")
			if not self.token and self.session_ended():
				raise LoginError("Your session has ended. Log in again.")
			if not post:  # Frappe refuses a GET to a POST-only method with the same 403
				raise FrappeError(
					f"You are not allowed to call {method}, or it must be called with post=True."
				)
			raise FrappeError(f"You are not allowed to call {method}{f': {reason}' if reason else '.'}")
		if r.status_code == 404:
			raise FrappeError(f"{method}: {reason or 'not found'}.")
		if r.status_code == 405:
			raise FrappeError(
				f"{method} accepts {'GET' if post else 'POST'} only: call it with post={not post}."
			)
		if r.status_code == 429:
			raise FrappeError(f"The site is limiting requests. Wait a minute before calling {method} again.")
		if r.status_code >= 500:
			raise FrappeError(
				f"{method} hit an error on the server ({reason or f'HTTP {r.status_code}'}). "
				"The site's Error Log has the details."
			)
		if reason and reason.startswith("Failed to get method"):
			raise FrappeError(f"There is no method {method} on {self.base}. Check the name.")
		if not r.ok:  # usually 417: the method refused the input
			raise FrappeError(reason or f"{method}: the site answered HTTP {r.status_code}")
		try:
			return r.json().get("message")
		except ValueError:
			raise FrappeError(f"{method} did not answer with JSON. Is {self.base} a Frappe site?") from None

	def __enter__(self):
		return self

	def __exit__(self, *exc):
		self.logout()


_hashes = {}  # (path, algorithm, mtime, size): hex digest, for this run only


def _hash_key(filepath, algorithm="sha256"):
	st = os.stat(filepath)
	return (os.fspath(filepath), algorithm, st.st_mtime_ns, st.st_size)


def get_file_hash(filepath, algorithm="sha256"):
	"""The file's digest, read once per run while its size and mtime stay the same.
	A stale hit can only make the next run repack: the snapshot is rechecked then."""
	key = _hash_key(filepath, algorithm)
	if key not in _hashes:
		file_hash = hashlib.new(algorithm)
		with open(filepath, "rb") as f:
			for byte_block in iter(lambda: f.read(65536), b""):
				file_hash.update(byte_block)
		_hashes[key] = file_hash.hexdigest()
	return _hashes[key]


def plain_path(entry):
	"""A config path every part of which is a plain name: nothing like ../../x,
	/etc/x or C:\\x can be named into the archive."""
	parts = entry.rstrip("/").split("/") if isinstance(entry, str) else [None]
	return all(isinstance(p, str) and BARE_NAME.fullmatch(p) and not p.endswith((".", " ")) for p in parts)


def load_config():
	"""The kit's config, version 2, with plain paths, and its fingerprint module present."""
	if not os.path.exists(CONFIG_FILE):
		raise FrappeError(f"{CONFIG_FILE} not found. Run submit.py from inside the unzipped kit folder.")
	try:
		with open(CONFIG_FILE, encoding="utf-8") as f:
			config = json.load(f)
	except (OSError, ValueError):
		raise FrappeError(OUT_OF_DATE) from None
	if not isinstance(config, dict) or config.get("version") != CONFIG_VERSION:
		raise FrappeError(OUT_OF_DATE)
	entries = config.get("submission_files")
	if not isinstance(entries, list) or not entries or config.get("instruction_file") not in entries:
		raise FrappeError(OUT_OF_DATE)
	bad = [e for e in entries if not plain_path(e)]
	if bad:
		raise FrappeError(f"{CONFIG_FILE} names files that cannot be packed safely: {bad}. {OUT_OF_DATE}")
	if not pathlib.Path(FINGERPRINT_FILE).is_file():
		raise FrappeError(f"{FINGERPRINT_FILE} is missing. {OUT_OF_DATE}")
	warn_if_config_changed()
	return config


def warn_if_config_changed():
	"""Like fingerprint.py's check: a warning only, since the server never trusts this
	copy. Kits built before config.sum have none and are not checked."""
	try:
		with open(CONFIG_SUM_FILE, encoding="utf-8") as f:
			expected = f.read().strip()
	except OSError:
		return
	if get_file_hash(CONFIG_FILE) != expected:
		print(
			f"⚠️  {CONFIG_FILE} was modified since the kit was downloaded. "
			"Download the kit again if the upload is refused."
		)


def packable(path):
	"""A regular file inside the kit folder: not a link, and not reached through one."""
	if path.is_symlink() or not path.is_file():
		return False
	if not path.resolve().is_relative_to(pathlib.Path.cwd().resolve()):
		return False
	return True


def load_fingerprint(config):
	"""The kit's fingerprint module, .assets/fingerprint.py: the server's own
	copy (lms.lms.kit_fingerprint), so both sides fingerprint the same way."""
	path = pathlib.Path(FINGERPRINT_FILE)
	if get_file_hash(path) != config.get("fingerprint_py"):
		print(
			f"⚠️  {FINGERPRINT_FILE} was modified since the kit was downloaded. "
			"Download the kit again if the upload is refused."
		)
	spec = importlib.util.spec_from_file_location("kit_fingerprint", path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def is_submitted(config, path):
	"""Whether `path` is a submission file, or inside a submission folder."""
	return any(path == e or (e.endswith("/") and path.startswith(e)) for e in config["submission_files"])


def packed_files(config, warn=False):
	"""{path inside the archive: path on disk} for everything submit.py packs
	(apart from the manifest itself): the submission files that exist, everything
	in the submission folders, and the config."""
	files = {}
	for entry in config["submission_files"]:
		root = pathlib.Path(entry)
		if entry.endswith("/"):
			found = sorted(root.rglob("*")) if root.is_dir() and not root.is_symlink() else []
			# Hidden files and caches (.ipynb_checkpoints, __pycache__) aren't work.
			found = [p for p in found if not any(x.startswith(".") or x == "__pycache__" for x in p.parts)]
		else:
			found = [root]
		for disk in found:
			if packable(disk):
				files[disk.as_posix()] = disk
			elif warn and disk.is_symlink():
				print(f"⚠️  {disk} is a link, not a file inside the kit — left out.")
	files[CONFIG_FILE] = pathlib.Path(CONFIG_FILE)
	return files


def add_member(tar, arcname, fileobj, size, mtime=None):
	"""A plain file entry with neutral metadata: no links, devices, owners or odd modes
	reach the server, whatever the file was on this machine."""
	info = tarfile.TarInfo(arcname)
	info.size = size
	info.mode = 0o644
	info.mtime = int(mtime if mtime is not None else time.time())
	tar.addfile(info, fileobj=fileobj)


def work_snapshot(config, files=None):
	"""What decides whether the last archive is still current: every packed
	file's exact contents (its SHA-256). `files`: packed_files, already scanned."""
	return {arc: get_file_hash(disk) for arc, disk in (files or packed_files(config)).items()}


def reusable_archive(config, user):
	"""The last packed archive, if nothing has changed since it was made and
	it's still there untouched — so a rerun (e.g. to retry an upload) sends
	the very same archive instead of re-running the notebook and repacking,
	which would change its checksum. None otherwise."""
	try:
		with open(STATE_FILE) as f:
			state = json.load(f)
		archive = state["archive"]
		if (
			state["user"] == user
			and os.path.isfile(archive)
			and get_file_hash(archive) == state["archive_sha256"]
			and state["snapshot"] == work_snapshot(config)
		):
			return archive
	except (OSError, ValueError, KeyError, TypeError):
		pass
	return None


def commit_archive(site, assignment, batch, digest):
	"""Tell the site, before sending anything, the SHA-256 of the archive about to
	be sent: (ticket, unchanged). While the assignment is open the site answers
	with a ticket that lets this very archive arrive up to 30 minutes later, so
	a slow line doesn't make finished work late. The ticket is kept here, so a
	rerun after the close can still send the same archive within those minutes."""
	try:
		answer = site.call(
			"lms.lms.submission_grace.commit_archive",
			post=True,
			assignment=assignment,
			batch=batch,
			digest=digest,
		)
	except LoginError:
		raise
	except FrappeError:
		try:
			with open(TICKET_FILE) as f:
				saved = json.load(f)
		except (OSError, ValueError):
			saved = {}
		if saved.get("assignment") == assignment and saved.get("sha256") == digest:
			print(
				"⏳ The assignment has closed. Sending the archive you committed before "
				"the close; the site accepts it for 30 minutes after that "
				"through this script."
			)
			return saved.get("ticket"), False
		raise
	if not answer["unchanged"]:
		with open(TICKET_FILE, "w") as f:
			json.dump({"assignment": assignment, "sha256": digest, "ticket": answer["ticket"]}, f)
	return answer["ticket"], answer["unchanged"]


def upload_submission(site, config, archive_name):
	"""Attach the archive to the student's own LMS Assignment Submission, creating
	it if there is none yet. The archive's SHA-256 is committed first
	(commit_archive). The site reports the SHA-256 of what it stored, so a
	transfer that corrupted the file is caught and sent again; any other failure
	keeps the archive here, and rerunning submit.py sends the very same archive."""
	assignment = config["lms_assignment"]
	# The batch the kit was downloaded for: the site takes the archive only for that one.
	batch = config.get("batch") or ""
	digest = get_file_hash(archive_name)
	print(f"🧮 {archive_name}: {os.path.getsize(archive_name):,} bytes, sha256 {digest[:12]}...")
	ticket, unchanged = commit_archive(site, assignment, batch, digest)
	if unchanged:
		print("⏭️  Unchanged since your last upload. Skipping upload.")
		return

	for attempt in range(1, MAX_UPLOAD_ATTEMPTS + 1):
		if attempt > 1:
			print(f"🔁 Retrying (attempt {attempt} of {MAX_UPLOAD_ATTEMPTS})...")
			time.sleep(RETRY_DELAY_SECONDS)
		print(f"📤 Uploading {archive_name}...")
		with open(archive_name, "rb") as f:
			# LMS's own upload: Frappe's upload_file refuses archives from students.
			stored = site.call(
				"lms.lms.assignment_attachment.upload_compressed_file",
				assignment=assignment,
				batch=batch,
				ticket=ticket,
				files={"file": (archive_name, f, "application/zstd")},
			)
		if stored.get("sha256") == digest:
			break
		print("⚠️  The file arrived damaged.")
	else:
		raise FrappeError(
			f"The upload arrived damaged {MAX_UPLOAD_ATTEMPTS} times. "
			f"{archive_name} is kept here; run submit.py again to retry."
		)

	site.call(
		"lms.lms.submission_grace.attach_archive",
		post=True,
		assignment=assignment,
		batch=batch,
		file_url=stored["file_url"],
		ticket=ticket,
	)
	print("✅ Submission received.")
	try:
		method = (
			site.call(
				"frappe.client.get_value",
				doctype="LMS Assignment",
				filters=assignment,
				fieldname="grading_method",
			)
			or {}
		)
	except FrappeError:
		method = {}
	if method.get("grading_method") in ("Automatic", "Manual + Automatic"):
		print("🧪 Your submission will be tested automatically after the deadline.")


def ensure_chromium() -> bool:
	"""Whether Playwright's headless Chromium starts, installing its headless shell
	(what nbconvert's webpdf launches) when it doesn't. True if it should work."""
	try:
		from playwright.sync_api import sync_playwright
	except ImportError:  # no nbconvert[webpdf]: the LaTeX PDF is tried instead
		return False
	try:
		with sync_playwright() as p:
			p.chromium.launch().close()  # headless: the headless shell from Playwright 1.49
		return True
	except Exception:  # not installed, or Playwright itself failed to start
		pass
	try:
		print("🌐 Installing Chromium's headless shell, to make the notebook's PDF...")
		subprocess.run(
			[sys.executable, "-m", "playwright", "install", "--only-shell", "chromium"],
			check=True,
			stdout=subprocess.DEVNULL,
		)
		return True
	except (OSError, subprocess.SubprocessError):
		return False


def nbconvert():
	# This Python, not a `jupyter` on PATH: it is the one install_missing set up.
	return [sys.executable, "-m", "nbconvert"]


def missing_imports(nb_path):
	"""The modules the notebook's last run couldn't import, from its error outputs."""
	try:
		with open(nb_path, encoding="utf-8") as f:
			cells = json.load(f).get("cells") or []
	except (OSError, ValueError, AttributeError):
		return []
	names = []
	for cell in cells:
		for out in (cell.get("outputs") or []) if isinstance(cell, dict) else []:
			if isinstance(out, dict) and out.get("ename") == "ModuleNotFoundError":
				found = re.search(r"'([^']+)'", str(out.get("evalue", "")))
				if found and found.group(1) not in names:
					names.append(found.group(1))
	return names


def execute_notebook(nb_path):
	"""Run every cell of the student's notebook in place with nbconvert, top
	to bottom, so the notebook (and anything it writes to output/) reflects
	the code as it stands when submitted. Errors are recorded in the notebook
	and execution continues (--allow-errors); a cell that hangs past
	EXEC_CELL_TIMEOUT is interrupted and execution continues. A failure of the
	run itself is only a warning: the notebook is submitted as it is."""
	cmd = nbconvert() + [
		"--to",
		"notebook",
		"--execute",
		"--allow-errors",
		"--inplace",
		f"--ExecutePreprocessor.timeout={EXEC_CELL_TIMEOUT}",
		"--ExecutePreprocessor.interrupt_on_timeout=True",
		str(nb_path),
	]
	print(f"▶️  Running all cells of {nb_path} with {sys.executable} (errors are kept, not fatal)...")
	try:
		result = subprocess.run(cmd, capture_output=True, text=True, timeout=EXEC_TOTAL_TIMEOUT)
	except (OSError, subprocess.SubprocessError) as e:
		print(f"⚠️  Could not run the notebook ({e}); submitting it as it is.")
		return
	if result.returncode != 0:
		last = (result.stderr or "").strip().splitlines()[-1:] or ["unknown error"]
		print(f"⚠️  Running the notebook failed ({last[0]}); submitting it as it is.")
		return
	missing = missing_imports(nb_path)
	if missing:
		print(
			f"⚠️  Your notebook couldn't import {', '.join(missing)} with {sys.executable}. Run "
			"submit.py with the Python you use for the notebook (path/to/that/python submit.py), "
			f"or install the packages that provide them with {sys.executable} -m pip install ..."
		)


def make_notebook_pdf(nb_path, pdf):
	"""The notebook's PDF, as it just ran: nbconvert's webpdf (Chromium), else its
	LaTeX pdf. Stops when neither works."""
	pdf.unlink(missing_ok=True)
	targets = ("webpdf", "pdf") if ensure_chromium() else ("pdf",)
	for target in targets:
		print(f"🖨️  Making {pdf} ({target})...")
		cmd = nbconvert() + [
			"--to",
			target,
			"--output",
			pdf.stem,
			"--output-dir",
			str(pdf.parent),
			str(nb_path),
		]
		try:
			done = (
				subprocess.run(cmd, capture_output=True, text=True, timeout=EXEC_TOTAL_TIMEOUT).returncode
				== 0
			)
		except (OSError, subprocess.SubprocessError):
			done = False
		if done and pdf.is_file():
			return
	raise FrappeError(
		f"Couldn't make {pdf} from your notebook: nbconvert's PDF export isn't set up.\n"
		'Run: pip install "nbconvert[webpdf]" and then playwright install --only-shell chromium, '
		"then run submit.py again."
	)


def check_document_pdf(doc_path, pdf):
	"""The student's own export of their document: present, a PDF, not older."""
	how = (
		f"Make a PDF of {doc_path} before submitting: in Word, File > Save As > PDF; "
		f"in LibreOffice, File > Export as PDF. Save it as {pdf} in this folder, "
		f"next to {doc_path}, then run submit.py again."
	)
	if not packable(pdf):
		raise FrappeError(how)
	with open(pdf, "rb") as f:
		if b"%PDF-" not in f.read(1024):
			raise FrappeError(f"{pdf} isn't a PDF; export it again. {how}")
	if not doc_path.is_file():
		print(f"⚠️  {doc_path} wasn't found; submitting {pdf} without it.")
	elif doc_path.stat().st_mtime > pdf.stat().st_mtime:
		raise FrappeError(f"You changed {doc_path} after making {pdf}; export the PDF again so they match.")


def prepare_instruction_file(config):
	"""Steps 3 and 4: run the notebook and make its PDF, or check the document's."""
	instruction = pathlib.Path(config["instruction_file"])
	pdf = instruction.with_suffix(".pdf")
	if instruction.suffix.lower() == ".ipynb":
		if not packable(instruction):
			raise FrappeError(
				f"{instruction} wasn't found, so there is no notebook to submit. "
				"Put it back in this folder (download the kit again for a fresh copy)."
			)
		execute_notebook(instruction)
		make_notebook_pdf(instruction, pdf)
	else:
		check_document_pdf(instruction, pdf)


def report_problems(config, fingerprint):
	"""Step 5: what's wrong, reported; the work is submitted anyway."""
	base = config.get("base_files") or {}
	instruction = config["instruction_file"]
	if packable(pathlib.Path(instruction)) and base.get(instruction) == fingerprint.fingerprint(instruction):
		print(
			f"⚠️  {instruction} looks unchanged since you downloaded the kit; it is being submitted "
			"as it is. If you meant to write answers in it, save them and run submit.py again."
		)
	packed = packed_files(config)
	missing = []
	for entry in config["submission_files"]:
		if entry.endswith("/"):
			if not any(p.startswith(entry) for p in packed):
				missing.append(f"{entry} is empty")
		elif entry not in packed:
			missing.append(f"{entry} wasn't found")
	if missing:
		print(
			f"⚠️  {' and '.join(missing)}; submitting without them. Check the names the "
			"instructions ask for, and run submit.py again before the deadline to replace this submission."
		)
	changed = [
		p
		for p, value in base.items()
		if not is_submitted(config, p) and packable(pathlib.Path(p)) and fingerprint.fingerprint(p) != value
	]
	if changed:
		print(
			f"⚠️  You changed {', '.join(changed)}, which isn't submitted, so the change won't reach "
			"the grader."
		)
	if get_file_hash(__file__) != config.get("submit_py"):
		print(
			"⚠️  submit.py was modified since the kit was downloaded. Download the kit again "
			"if the upload is refused."
		)


def pack_submission_archive(config, user, fingerprint):
	"""Steps 6: the listed files, the config and a manifest of their fingerprints."""
	archive_name = re.sub(r"[^A-Za-z0-9._-]", "_", f"{user}_{config['assignment_id']}") + ".tar.zst"
	# The server recomputes these from the files it extracts and records any
	# difference. The archive's own checksum travels with the upload instead.
	files = packed_files(config, warn=True)
	prints = {arc: fingerprint.fingerprint(disk) for arc, disk in files.items()}
	for arc, value in prints.items():
		if value.startswith("sha256:"):  # a plain file's fingerprint is its SHA-256
			_hashes[_hash_key(files[arc])] = value.removeprefix("sha256:")
	manifest = json.dumps({"version": MANIFEST_VERSION, "files": prints}, indent=2).encode("utf-8")
	print(f"📦 Packaging into {archive_name}...")
	# level 9: ten times faster than 16, for an archive about 5% bigger
	with tarfile.open(archive_name, mode="w:zst", level=9) as tar:
		for arc, disk in files.items():
			with open(disk, "rb") as f:
				st = os.fstat(f.fileno())
				add_member(tar, arc, f, st.st_size, st.st_mtime)
		add_member(tar, MANIFEST_FILE, io.BytesIO(manifest), len(manifest))
	# Remember what this archive was built from, so an unchanged rerun reuses it.
	with open(STATE_FILE, "w") as f:
		json.dump(
			{
				"user": user,
				"archive": archive_name,
				"archive_sha256": get_file_hash(archive_name),
				"snapshot": work_snapshot(config, files),
			},
			f,
			indent=2,
		)
	return archive_name


def read_contribution_rows(path):
	"""contribution.csv's rows after its header, as [roll_number, name, contribution]."""
	import csv

	with open(path, newline="", encoding="utf-8-sig") as f:
		rows = [row for row in csv.reader(f) if any(cell.strip() for cell in row)]
	if not rows or [c.strip() for c in rows[0]] != ["roll_number", "name", "contribution"]:
		raise FrappeError(f"{path} is missing or damaged: download the kit again.")
	return [[c.strip() for c in (row + ["", "", ""])[:3]] for row in rows[1:]]


def check_contributions(site, config):
	"""Group work: contribution.csv says what each member did. Stop, uploading nothing,
	when it is missing, its members were changed, or a contribution is empty; say so
	when it hasn't changed since the group's last submission."""
	path = config.get("contribution_file")
	if not path:
		return
	if not os.path.isfile(path):
		raise FrappeError(f"{path} is missing: download the kit again.")
	rows = read_contribution_rows(path)
	state = site.call(
		"lms.lms.group_work.get_contribution_state",
		post=True,
		assignment=config["lms_assignment"],
		batch=config.get("batch") or "",
	)
	fill = f"Fill in {path}: one line for each member, saying what they did, then run submit.py again."
	names = config.get("group_member_names") or {}  # absent in kits downloaded before it was added

	def who(roll, name=""):
		return f"{names.get(roll) or name or roll} ({roll})"

	missing = [
		who(roll) for roll in config.get("group_members") or [] if roll not in {row[0] for row in rows}
	]
	if missing:
		raise FrappeError(
			f"{fill}\n   {path} has no line for: {', '.join(missing)}. Put their lines back, "
			"as they were in the kit, saying what they did."
		)
	if [row[0] for row in rows] != config.get("group_members"):
		raise FrappeError(
			f"Don't add, remove or change members in {path}. If your group changed, download the kit again."
		)
	if get_file_hash(path) == config.get("contribution_digest") and not state.get("rows"):
		raise FrappeError(fill)
	empty = [who(row[0], row[1]) for row in rows if not row[2]]
	if empty:
		raise FrappeError(f"{fill}\n   No contribution yet in {path} for: {', '.join(empty)}.")
	if state.get("rows") and [r[2] for r in rows] == [r[2] for r in state["rows"]]:
		print(f"📝 {path} hasn't changed since your group's last submission.")
	elif state.get("rows"):
		print(
			f"📝 Your {path} replaces the one {state.get('submitted_by')} submitted on {state.get('submitted_on')}."
		)
	else:
		print(f"📝 {path}: contributions for {len(rows)} members.")


def run_submission():
	config = load_config()
	fingerprint = load_fingerprint(config)
	print("🆔 Logging in to Frappe LMS...")
	with Frappe.connect(url=config.get("lms_base_url")) as site:
		user = site.call("frappe.auth.get_logged_user")
		print(f"\t Logged in as {user}")
		check_contributions(site, config)  # group work only
		# Nothing changed since the last archive: send it again as it is, without
		# re-running the notebook, which would change its checksum.
		archive_name = reusable_archive(config, user)
		if archive_name is not None:
			print(f"♻️  No changes since {archive_name} was built — reusing it.")
		else:
			prepare_instruction_file(config)
			report_problems(config, fingerprint)
			archive_name = pack_submission_archive(config, user, fingerprint)
		upload_submission(site, config, archive_name)


if __name__ == "__main__":
	try:
		run_submission()
	except LoginError as e:
		sys.exit(f"❌ Login failed: {e}")
	except FrappeError as e:
		sys.exit(f"❌ {e}")
	except (KeyboardInterrupt, EOFError):
		sys.exit("\nCancelled.")
