#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/_isolation_guard.sh.

The mandatory isolation guard sourced by spartan_one_capsule.sh.
Fails loud (rc=6) if `apptainer` or `sac` is not on PATH. No mocks
— we override PATH to include / exclude a hand-rolled stub binary
for each case (per STX-NM001).

Added 2026-06-10 (fix/capsule-isolation-harness): closes the gap
that let the pilot_haiku host-process runner bypass apptainer entirely.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[5]
GUARD = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher" / "_isolation_guard.sh"
# Resolve bash via the test environment's own PATH so the subprocess
# call doesn't itself need bash on the controlled PATH we hand to the
# guard. The test only constrains the PATH the guard sees inside the
# `command -v` lookup, not the python-subprocess executable resolver.
BASH = shutil.which("bash") or "/bin/bash"


def _write_stub(bin_dir: Path, name: str) -> Path:
    """Hand-rolled stub binary that exits 0 — just needs to be on PATH."""
    p = bin_dir / name
    p.write_text("#!/bin/bash\nexit 0\n")
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


def _run_guard(*, path: str, timeout: float = 10.0) -> subprocess.CompletedProcess:
    """Source the guard helper in a child bash and run the assertion.

    Returns the CompletedProcess; exit code 0 means success, 6 means
    a required tool was missing.
    """
    cmd = [
        BASH, "-c",
        f'source "{GUARD}" && clew_assert_isolation_tools',
    ]
    env = {
        "PATH": path,
        "HOME": os.environ.get("HOME", "/tmp"),
    }
    return subprocess.run(
        cmd, env=env, capture_output=True, text=True, timeout=timeout,
    )


# ---------------------------------------------------------------------
# Pass case
# ---------------------------------------------------------------------


def test_guard_passes_when_both_tools_present(tmp_path):
    # Arrange
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_stub(bin_dir, "apptainer")
    _write_stub(bin_dir, "sac")
    # Act
    r = _run_guard(path=str(bin_dir))
    # Assert
    assert r.returncode == 0, f"expected 0, got {r.returncode}; stderr={r.stderr!r}"


# ---------------------------------------------------------------------
# Fail cases
# ---------------------------------------------------------------------


def test_guard_fails_when_apptainer_missing(tmp_path):
    # Arrange: only sac on PATH, apptainer absent.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_stub(bin_dir, "sac")
    # Act
    r = _run_guard(path=str(bin_dir))
    # Assert
    assert r.returncode == 6, f"expected 6, got {r.returncode}; stderr={r.stderr!r}"


def test_guard_fails_when_sac_missing(tmp_path):
    # Arrange: only apptainer on PATH, sac absent.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_stub(bin_dir, "apptainer")
    # Act
    r = _run_guard(path=str(bin_dir))
    # Assert
    assert r.returncode == 6, f"expected 6, got {r.returncode}; stderr={r.stderr!r}"


def test_guard_fails_when_both_tools_missing(tmp_path):
    # Arrange
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    # Act
    r = _run_guard(path=str(empty_bin))
    # Assert
    assert r.returncode == 6, f"expected 6, got {r.returncode}; stderr={r.stderr!r}"


def test_guard_error_message_mentions_capsule_isolation(tmp_path):
    # Arrange
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    # Act
    r = _run_guard(path=str(empty_bin))
    # Assert
    assert "capsule-isolation" in r.stderr


def test_guard_error_message_names_missing_tool(tmp_path):
    # Arrange: only sac present so apptainer is the missing one.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_stub(bin_dir, "sac")
    # Act
    r = _run_guard(path=str(bin_dir))
    # Assert
    assert "apptainer" in r.stderr


def test_guard_error_message_has_no_escape_hatch_text(tmp_path):
    # Arrange
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    # Act
    r = _run_guard(path=str(empty_bin))
    # Assert
    assert "no host-process escape hatch" in r.stderr


# EOF
