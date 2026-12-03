"""Suite-wide guard: the test process never holds secrets in its environment.

pytest's long tracebacks print the arguments of every frame, so a test that
fails inside ``subprocess.run(..., env=os.environ)`` prints the whole
environment (2026-11-18: a bot token reached a /scratch log that way). The
suite needs no real credentials — live-key tests read the secrets file
explicitly — so every secret-shaped variable (scripts/_shared/_redact.py) is
removed from ``os.environ`` before any test module is imported.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._shared._redact import drop_dangling_git_config, scrub_env

#: Names (never values) of the variables removed for this session.
SCRUBBED_ENV_NAMES = scrub_env(os.environ)

#: Harness `git -c` leftovers dropped after the scrub (same never-values rule).
DANGLING_GIT_CONFIG_NAMES = drop_dangling_git_config(os.environ)


def pytest_report_header(config):
    bits = []
    if SCRUBBED_ENV_NAMES:
        bits.append(f"secret-shaped env vars removed for the test session: {len(SCRUBBED_ENV_NAMES)}")
    if DANGLING_GIT_CONFIG_NAMES:
        bits.append(f"dangling GIT_CONFIG_* group dropped: {len(DANGLING_GIT_CONFIG_NAMES)}")
    return "; ".join(bits) or None
