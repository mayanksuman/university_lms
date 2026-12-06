# Grading runner

Runs the automatic tests of Assignment Kits (`ASSIGNMENT_KIT_SPEC.md` §6.3) in
Docker, apart from the Frappe site. Standard library only; Python 3.14+.

## Set up (on the runner's host, ideally its own machine)

1. Rootless Docker or Podman. A service with access to the root Docker daemon
   is effectively root on its host.
2. Build the base images: `images/build.sh`. It always builds `lms-grader`
   (Miniforge with only pytest, nbformat and IPython), and `lms-grader-gpu`
   only when `nvidia-smi` finds a GPU and the NVIDIA Container Toolkit
   (`nvidia-ctk`) is installed: the same image told the driver's CUDA
   version, so conda picks CUDA builds.

   A kit's tests run in an image of its own: the base with the base kit's
   `environment.yml` (packages and python version; `pytorch` for a GPU kit)
   installed as a separate environment, `/opt/kit`, plus pytest, nbformat and
   IPython. The tests run with `/opt/kit/bin/python`; conda's own base
   environment is never changed. The image is built when the kit's tests are
   first due and removed once no assignment needs it. Kits with the same
   environment share one: the match ignores blank lines, comment lines and
   each line's leading and trailing spaces.
3. Start it behind a reverse proxy that ends HTTPS:

   ```sh
   RUNNER_TOKEN=<long random secret> RUNNER_SLOTS=2 python3 runner.py
   ```

   Settings: `RUNNER_PORT` (18800), `RUNNER_DATA` (`./runner-data`),
   `RUNNER_SLOTS` (runs at a time; GPU runs go one at a time, beside them), `RUNNER_GPU` (`1`/`0`; found with
   `nvidia-smi` and `nvidia-ctk` when unset), `RUNNER_DOCKER` (`docker`; `podman` works too),
   and caps `RUNNER_MAX_MINUTES`, `RUNNER_MAX_MEMORY_GB`, `RUNNER_MAX_CPUS`.
4. In the site's LMS Settings, set Grading Runner URL and Token, and the caps
   teachers may choose up to.

The site polls the runner every minute; the runner never calls the site.

## Start on demand

To run the runner only while there is work, let systemd hold its port and
start it on the site's first request. It exits after `RUNNER_IDLE_MINUTES`
(30 in the unit) with no run queued or running, no image building and no
request from the site. The site only calls the runner when a submission is
due, running or building its image, so an idle runner stays stopped.

```sh
mkdir -p ~/lms-grading-runner ~/.config/systemd/user
cp runner.py lms_grader.py ~/lms-grading-runner/
cp systemd/lms-grading-runner.* ~/.config/systemd/user/   # edit the paths if needed
printf 'RUNNER_TOKEN=%s\n' '<long random secret>' > ~/.config/lms-grading-runner.env
chmod 600 ~/.config/lms-grading-runner.env
systemctl --user daemon-reload
systemctl --user enable --now lms-grading-runner.socket
loginctl enable-linger "$USER"   # keep it working when you're logged out
```

Behind a reverse proxy on the same machine, change `ListenStream=18800` to
`ListenStream=127.0.0.1:18800`. `systemctl --user status lms-grading-runner`
shows whether it is running; `journalctl --user -u lms-grading-runner` its log.

## Checking a test kit locally

```sh
cd my-kit   # the kit, with a notebook to grade and tests/ from the test kit
PYTHONPATH=/path/to/grading_runner RESULT=result.json python -m pytest -p lms_grader tests/
```

## Tests

```sh
python3 -m pytest -q test_runner.py                          # plugin and API
RUNNER_DOCKER_TESTS=1 python3 -m pytest -q test_runner.py    # also real Docker runs
```
