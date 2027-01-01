#!/bin/sh
# Builds the runner's base images: lms-grader always, and lms-grader-gpu when this
# host has an NVIDIA GPU, set to the CUDA version its driver supports.
#   images/build.sh            (from grading_runner/; DOCKER=podman works too)
set -eu
DOCKER=${DOCKER:-docker}
cd "$(dirname "$0")/.."
"$DOCKER" build -t lms-grader -f images/Dockerfile .

if ! command -v nvidia-ctk >/dev/null 2>&1 || ! nvidia-smi >/dev/null 2>&1; then
	echo "No NVIDIA GPU, or no NVIDIA Container Toolkit, here: lms-grader-gpu not built."
	exit 0
fi
# The newest CUDA the driver supports, e.g. "12.4", from nvidia-smi's header.
cuda=$(nvidia-smi | sed -n 's/.*CUDA Version: *\([0-9]*\.[0-9]*\).*/\1/p' | head -n 1)
echo "GPU driver supports CUDA $cuda"
"$DOCKER" build -t lms-grader-gpu --build-arg "CUDA=$cuda" -f images/Dockerfile.gpu .
