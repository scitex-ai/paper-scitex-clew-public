#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/clew-srun.

stdlib unittest; subprocess-driven hand-rolled bash stubs (no mocks
per STX-NM001). Each test sets up a stub `srun` on PATH that records
its argv into a tmp file, then drives clew-srun in a child shell and
asserts the recorded invocation matches the contract.

Contract under test:
    - clew-srun calls `srun --jobid=N --overlap [optional --pty]
      bash -lc "<command-joined>"`.
    - --jobid arg takes priority over CLEW_DEFAULT_JOBID env.
    - CLEW_DEFAULT_JOBID provides a default when --jobid not passed.
    - Missing jobid => exit 1 with a clear FATAL.
    - Missing command => exit 1.
    - --pty inserts --pty after --overlap (preserves srun arg order
      so --pty comes before the user's command).
    - --help prints usage and exits 0.
    - -- separates clew-srun options from the wrapped command, so
      `clew-srun --jobid 1 -- bash -c "echo hi"` still treats the
      `-c "echo hi"` as belonging to the wrapped bash, not to
      clew-srun.
"""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env


REPO_ROOT = Path(__file__).resolve().parents[5]
CLEW_SRUN = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher" / "clew-srun"


def _make_srun_stub(bin_dir: Path, record_file: Path) -> Path:
    """Stub `srun` that records its argv into record_file then exits 0.

    Tests that just want to inspect how clew-srun INVOKED srun use this
    stub. Tests that want to assert srun's exit code propagation use
    _make_srun_stub_with_exit instead.
    """
    body = f'''#!/bin/bash
# Record each argv element on its own line so the test can assert
# order + count without splitting on spaces (which break for args
# containing whitespace like the bash -lc command string).
printf '%s\\n' "$@" > "{record_file}"
exit 0
'''
    p = bin_dir / "srun"
    p.write_text(body)
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


def _make_srun_stub_with_exit(bin_dir: Path, exit_code: int) -> Path:
    body = f'''#!/bin/bash
exit {exit_code}
'''
    p = bin_dir / "srun"
    p.write_text(body)
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


def _run_clew_srun(
    *args: str,
    env: dict[str, str] | None = None,
    timeout: int = 15,
) -> subprocess.CompletedProcess:
    """Drive clew-srun in a child shell."""
    full_env = child_env(extra=env)
    return subprocess.run(
        [str(CLEW_SRUN), *args],
        env=full_env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


class _ClewSrunHarness(unittest.TestCase):
    """Real fixtures: tmp bin dir + tmp record file + stub srun on PATH."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.record = self.tmp / "srun-argv.txt"
        # CLEW_SRUN_BIN points at the stub directly — avoids PATH
        # mutation noise across the test suite.
        self.srun = _make_srun_stub(self.bin_dir, self.record)
        self.base_env = {
            "CLEW_SRUN_BIN": str(self.srun),
            # Pristine — tests opt-in to CLEW_DEFAULT_JOBID explicitly.
            "CLEW_DEFAULT_JOBID": "",
        }


class TestClewSrunHappyPath(_ClewSrunHarness):
    """--jobid + -- + command -> srun --jobid=N --overlap bash -lc <cmd>."""

    def test_basic_invocation_records_expected_argv(self):
        r = _run_clew_srun(
            "--jobid", "25666082", "--", "echo", "hi",
            env=self.base_env,
        )
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        argv = self.record.read_text().splitlines()
        self.assertEqual(argv[0], "--jobid=25666082")
        self.assertEqual(argv[1], "--overlap")
        self.assertEqual(argv[2], "bash")
        self.assertEqual(argv[3], "-lc")
        # Last argv is the printf %q-quoted command string.
        self.assertEqual(argv[4], "echo hi")

    def test_jobid_equals_form_accepted(self):
        r = _run_clew_srun(
            "--jobid=25666082", "--", "echo", "hi",
            env=self.base_env,
        )
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        argv = self.record.read_text().splitlines()
        self.assertEqual(argv[0], "--jobid=25666082")

    def test_pty_flag_inserts_pty_before_bash(self):
        r = _run_clew_srun(
            "--jobid", "25666082", "--pty", "--", "echo", "hi",
            env=self.base_env,
        )
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        argv = self.record.read_text().splitlines()
        self.assertEqual(argv[0], "--jobid=25666082")
        self.assertEqual(argv[1], "--overlap")
        self.assertEqual(argv[2], "--pty")
        self.assertEqual(argv[3], "bash")
        self.assertEqual(argv[4], "-lc")
        self.assertEqual(argv[5], "echo hi")


class TestClewSrunJobidResolution(_ClewSrunHarness):
    """--jobid arg vs CLEW_DEFAULT_JOBID env precedence."""

    def test_arg_overrides_env(self):
        env = dict(self.base_env, CLEW_DEFAULT_JOBID="11111111")
        r = _run_clew_srun(
            "--jobid", "25666082", "--", "echo", "hi",
            env=env,
        )
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        argv = self.record.read_text().splitlines()
        self.assertEqual(argv[0], "--jobid=25666082")

    def test_env_used_when_no_arg(self):
        env = dict(self.base_env, CLEW_DEFAULT_JOBID="25666082")
        r = _run_clew_srun("--", "echo", "hi", env=env)
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        argv = self.record.read_text().splitlines()
        self.assertEqual(argv[0], "--jobid=25666082")

    def test_no_jobid_fails_with_clear_message(self):
        # base_env has CLEW_DEFAULT_JOBID="" — empty string is the
        # "unset" signal for the script's bash parameter expansion.
        r = _run_clew_srun("--", "echo", "hi", env=self.base_env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("jobid required", r.stderr)


class TestClewSrunArgValidation(_ClewSrunHarness):
    """Missing/unknown args should fail loud."""

    def test_no_command_fails(self):
        r = _run_clew_srun(
            "--jobid", "25666082", env=self.base_env,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no command provided", r.stderr)

    def test_unknown_option_fails(self):
        r = _run_clew_srun(
            "--jobid", "25666082", "--banana", "echo", "hi",
            env=self.base_env,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown option", r.stderr)

    def test_jobid_without_value_fails(self):
        r = _run_clew_srun(
            "--jobid", env=self.base_env,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("requires an argument", r.stderr)

    def test_help_exits_zero(self):
        r = _run_clew_srun("--help", env=self.base_env)
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        self.assertIn("Usage:", r.stdout)
        self.assertIn("--jobid", r.stdout)


class TestClewSrunExitCodePropagation(unittest.TestCase):
    """Whatever srun exits with, clew-srun exits with (exec ed)."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()

    def test_srun_exit_42_propagates(self):
        srun = _make_srun_stub_with_exit(self.bin_dir, 42)
        env = child_env(extra={"CLEW_SRUN_BIN": str(srun), "CLEW_DEFAULT_JOBID": ""})
        r = subprocess.run(
            [str(CLEW_SRUN), "--jobid", "1", "--", "echo", "hi"],
            env=env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(r.returncode, 42)


class TestClewSrunCommandQuoting(_ClewSrunHarness):
    """Command args with spaces/special chars survive the round trip."""

    def test_arg_with_spaces_preserved(self):
        r = _run_clew_srun(
            "--jobid", "25666082", "--",
            "echo", "hello world",
            env=self.base_env,
        )
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        argv = self.record.read_text().splitlines()
        # The command-string argv element is at index 4 (after
        # --jobid, --overlap, bash, -lc). printf %q escapes the space
        # — bash -lc <string> will then unwrap it correctly inside the
        # SLURM step's shell.
        self.assertIn("hello", argv[4])
        self.assertIn("world", argv[4])

    def test_arg_with_dollar_sign_preserved_literally(self):
        # printf %q must quote $VAR so it doesn't expand on the LOGIN
        # node — the operator wants the expansion to happen on the
        # COMPUTE node inside the SLURM step. This is THE common
        # mistake when constructing srun commands ad-hoc, and the
        # wrapper exists in part to make it impossible to get wrong.
        r = _run_clew_srun(
            "--jobid", "25666082", "--",
            "echo", "$HOME",
            env=self.base_env,
        )
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        argv = self.record.read_text().splitlines()
        # The literal `$HOME` should be in the recorded argv — bash's
        # printf %q quotes it (e.g. as `\$HOME` or `'$HOME'`) so the
        # outer bash -lc receives it unexpanded.
        self.assertIn("$HOME", argv[4])


if __name__ == "__main__":
    unittest.main()

# EOF
