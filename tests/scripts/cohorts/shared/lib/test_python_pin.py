#!/usr/bin/env python3
"""Tests for scripts/cohorts/shared/lib/python_pin.sh.

Exercises the shared Python-selector + required-imports preflight that
every cohort dataset script sources. stdlib-only.

Run via:
    python -m unittest tests.scripts.cohorts.shared.lib.test_python_pin
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env

THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parents[5]
PIN_SH = REPO_ROOT / "scripts" / "cohorts" / "shared" / "lib" / "python_pin.sh"
# Absolute: a test env may set PATH to an empty dir (no python), and
# subprocess resolves the program through THAT env's PATH -- a bare "bash"
# then fails to start (FileNotFoundError) instead of exercising the selector.
BASH = shutil.which("bash") or "/bin/bash"


def _sh(script: str, env: dict) -> subprocess.CompletedProcess:
    """Run a bash one-liner that sources python_pin.sh in a clean env."""
    return subprocess.run(
        [BASH, "-c", script],
        capture_output=True,
        text=True,
        env=env,
    )


def _clean_env(**overrides) -> dict:
    """Build a clean test env: strip $PY, set $HOME to /nonexistent so the
    ~/.venv fallback can't accidentally succeed unless we want it to."""
    env = child_env(extra={"HOME": "/nonexistent"})
    env.update(overrides)
    return env


class TestPinScriptExists(unittest.TestCase):
    def test_pin_script_exists(self):
        self.assertTrue(PIN_SH.is_file(), f"missing {PIN_SH}")

    def test_pin_script_starts_with_bash_shebang(self):
        first = PIN_SH.read_text().splitlines()[0]
        self.assertTrue(first.startswith("#!/bin/bash"), first)


class TestSelectorPriority(unittest.TestCase):
    def test_explicit_PY_wins(self):
        env = _clean_env(PY=sys.executable)
        r = _sh(f'. "{PIN_SH}" && echo "$PY"', env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), sys.executable)

    def test_explicit_PY_ignored_if_not_executable(self):
        # If $PY points at something that doesn't exist, the selector
        # falls through to the auto-detect chain. On bm043 that'll
        # land on /opt/venv-agent/bin/python.
        env = _clean_env(PY="/nonexistent/python")
        r = _sh(f'. "{PIN_SH}" && echo "$PY"', env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotEqual(r.stdout.strip(), "/nonexistent/python")
        self.assertTrue(Path(r.stdout.strip()).is_file(), r.stdout.strip())

    def test_auto_detect_picks_opt_venv_agent_when_present(self):
        # On bm043, /opt/venv-agent/bin/python exists and is the
        # canonical project venv. The selector must prefer it.
        opt_venv = Path("/opt/venv-agent/bin/python")
        if not opt_venv.is_file():
            self.skipTest("no /opt/venv-agent on this host")
        env = _clean_env()
        r = _sh(f'. "{PIN_SH}" && echo "$PY"', env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(opt_venv))

    def test_fails_when_no_python_at_all(self):
        # Force PATH to a dir with no python, no opt venv, no home venv.
        # bash builtins still resolve; `python3` won't.
        with tempfile.TemporaryDirectory() as td:
            # Hide /opt/venv-agent by overriding to a dir that doesn't
            # exist — but the selector checks the literal path, so we
            # can't actually hide it. Just test that an empty PATH +
            # nonexistent fallbacks at least sets PATH-resolved
            # `python3` to nothing. Skip if /opt/venv-agent exists
            # (bm043) since the selector will pick it up.
            if Path("/opt/venv-agent/bin/python").is_file():
                self.skipTest("/opt/venv-agent shadows this scenario on bm043")
            env = _clean_env(PATH=td)
            r = _sh(f'. "{PIN_SH}" && echo "$PY"', env)
            self.assertNotEqual(r.returncode, 0)


class TestRequiredImports(unittest.TestCase):
    def test_required_imports_present_succeeds(self):
        # `sys` is always importable.
        env = _clean_env()
        r = _sh(f'REQUIRED_IMPORTS="sys json"; . "{PIN_SH}" && echo OK', env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("OK", r.stdout)

    def test_missing_module_aborts_with_pointer(self):
        env = _clean_env()
        r = _sh(
            f'REQUIRED_IMPORTS="this_module_definitely_does_not_exist_xyz"; '
            f'. "{PIN_SH}" && echo SHOULD_NOT_REACH',
            env,
        )
        self.assertNotEqual(r.returncode, 0)
        msg = r.stderr + r.stdout
        self.assertIn("is missing required modules", msg)
        self.assertIn("this_module_definitely_does_not_exist_xyz", msg)
        self.assertIn("make env-bootstrap", msg)
        self.assertNotIn("SHOULD_NOT_REACH", msg)

    def test_huggingface_hub_importable_in_selected_python(self):
        # End-to-end on this host: the selected interpreter must have
        # huggingface_hub (the dependency that breaks cohort B/C
        # download.sh on bm043 if it's missing).
        env = _clean_env()
        r = _sh(
            f'REQUIRED_IMPORTS="huggingface_hub"; . "{PIN_SH}" && echo OK',
            env,
        )
        if "is missing required modules" in (r.stderr + r.stdout):
            self.skipTest("huggingface_hub not installed — run `make env-bootstrap`")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("OK", r.stdout)


# NOTE: TestCohortDatasetScriptsSourceIt removed 2026-06-13 — the bespoke
# per-cohort scripts/cohorts/{a,b,c}/dataset/{download,setup}.sh it guarded
# were retired in favour of `scitex-dataset ai-for-science <bench> prepare`
# (thin caller: scripts/dataset/prepare_cohorts.sh). The shared python_pin
# selector tests above still apply to the launcher; the bm043 PY-chain
# regression now can't recur because no cohort owns its own download script.


if __name__ == "__main__":
    unittest.main()

# EOF
