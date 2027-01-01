"""Assignment Kit (ASSIGNMENT_KIT_SPEC.md): an assignment that students download as a
folder and submit only by running its submit.py.

- kit.py: the base kit's checks, the kit build and the kit/test-kit endpoints;
- review.py: what the server works out when it unpacks a submission (missing
  files, the checked manifest) and the Same files report;
- grading.py: automatic grading on the grading runner;
- submit.py: the student's script, copied into every kit (never imported here).
"""

from datetime import timedelta

# How long after the close an archive committed before it may still arrive (submission_grace.py).
GRACE = timedelta(minutes=30)
