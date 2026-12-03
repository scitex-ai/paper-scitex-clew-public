"""Tests for scoring an strace log recorded elsewhere (``--strace-log``).

The containerised runner records ``strace.log`` and the Clew store inside a
container, where the project is mounted at another path than its host
snapshot. Here that is reproduced for real: the 2-step SciTeX toy runs under
``strace -f -y`` in one directory (the "container" path), the project is then
moved to another directory (the "host" snapshot), and the CLI scores the
existing log with ``--path-map``. Real strace, real files, a private
PostgreSQL store; nothing is mocked.

Run as tests/scripts/test_capture_recall.py (same E1_TOY_PYTHON / E1_TEST_DSN).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from scripts._shared._subenv import child_env

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._capture_recall import map_path, parse_path_map, trace_run
from tests.scripts.test_capture_recall import (
    CLEAN,
    DSN,
    RESULT,
    S1,
    S2,
    STEP1,
    STEP2,
    TOY_PY,
    _load_json,
    _row,
    skip_unless_store_reachable,
)

pytestmark = pytest.mark.skipif(
    shutil.which("strace") is None, reason="strace not installed"
)


# ---------------------------------------------------------------------------
# Path map
# ---------------------------------------------------------------------------


def test_map_path_rewrites_prefix_per_component(tmp_path):
    # Arrange
    pm = parse_path_map([f"/work/project={tmp_path}"])
    # Act
    got = (
        map_path("/work/project/data/a.csv", pm),
        map_path("/work/project", pm),
        map_path("/work/projectX/a.csv", pm),
        map_path("/usr/lib/x.so", pm),
    )
    # Assert
    assert got == (
        f"{tmp_path}/data/a.csv",
        str(tmp_path),
        "/work/projectX/a.csv",
        "/usr/lib/x.so",
    )


def test_map_path_prefers_longest_prefix(tmp_path):
    # Arrange
    pm = parse_path_map([f"/work={tmp_path / 'w'}", f"/work/project={tmp_path / 'p'}"])
    # Act
    got = map_path("/work/project/a", pm)
    # Assert
    assert got == f"{tmp_path / 'p'}/a"


@pytest.mark.parametrize("spec", ["no-equals", "relative=/x", "/x="])
def test_parse_path_map_rejects_malformed_specs(spec):
    # Arrange
    specs = [spec]
    # Act
    try:
        parse_path_map(specs)
        message = None
    except ValueError as exc:
        message = str(exc)
    # Assert
    assert message is not None and "ABS_PREFIX=HOST_PREFIX" in message


# ---------------------------------------------------------------------------
# End to end: one merged log recorded at a "container" path, scored on "host"
# ---------------------------------------------------------------------------


def _cli(args, env):
    return subprocess.run(
        [sys.executable, "-m", "scripts._capture_recall", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


@pytest.fixture(scope="module")
def moved_toy(tmp_path_factory):
    assert "55432" not in DSN and "fleet-store-host" not in DSN, "fleet store refused"
    skip_unless_store_reachable()
    base = tmp_path_factory.mktemp("e1log")
    rec = base / "container" / "project"  # where the run happened
    for d in ("config", "data", "scripts"):
        (rec / d).mkdir(parents=True)
    (rec / "config" / "PARAMS.yaml").write_text("THRESHOLD: 0.5\n")
    (rec / "data" / "raw.csv").write_text(
        "id,score\n" + "".join(f"{i},{(i * 37 % 100) / 100}\n" for i in range(20))
    )
    (rec / "data" / "notes.txt").write_text("cleaning notes\n")
    (rec / S1).write_text(textwrap.dedent(STEP1))
    (rec / S2).write_text(textwrap.dedent(STEP2))

    env = child_env("XDG_CACHE_HOME", "MPLCONFIGDIR", extra={"SCITEX_STORE_DSN": DSN})
    log = base / "strace.log"  # one log for the whole run, like the runner's
    # explicit cd: a BASH_ENV startup file may change the shell's directory
    trace_run(
        ["bash", "-c", f"cd '{rec}' && {TOY_PY} {S1} && {TOY_PY} {S2}"],
        rec,
        log,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    host = base / "host" / "snapshot"
    host.parent.mkdir()
    shutil.move(str(rec), str(host))  # the recorded path no longer exists
    return rec, host.resolve(), log, env


@pytest.fixture(scope="module")
def log_report(moved_toy):
    rec, host, log, env = moved_toy
    out = host.parent / "report.json"
    res = _cli(
        [
            "--project", str(host),
            "--strace-log", str(log),
            "--path-map", f"{rec}={host}",
            "--out", str(out),
            "--dsn", DSN,
        ],
        env,
    )  # fmt: skip
    assert res.returncode == 0, res.stderr[-4_000:]
    return _load_json(out)


def test_strace_log_scores_both_sessions_in_scope(log_report):
    # Arrange
    meta = log_report["meta"]
    # Act
    got = (len(meta["clew_sessions"]), meta["strace_log_source"], meta["commands"])
    # Assert
    assert got == (2, "external", None)


@pytest.mark.parametrize(
    "unit,path,role,status",
    [
        (S1, "data/raw.csv", "input", "RECORDED"),
        (S1, CLEAN, "output", "RECORDED"),
        (S1, S1, "script", "RECORDED"),
        (S2, CLEAN, "input", "RECORDED"),
        (S2, RESULT, "output", "RECORDED"),
        (S2, S2, "script", "RECORDED"),
        (S1, "config/PARAMS.yaml", "input", "RECORDED"),  # audit capture
        # raw open(): recorded once the non-VCS toy's root is the project
        # (scitex-session >= 0.3.7, session#71)
        (S1, "data/notes.txt", "input", "RECORDED"),
        (S2, "config/PARAMS.yaml", "input", "RECORDED"),
    ],
)
def test_strace_log_matches_the_traced_measurement(
    log_report, unit, path, role, status
):
    # Arrange
    report = log_report
    # Act
    row = _row(report, unit, path, role)
    # Assert
    assert row is not None and row["status"] == status, row


def test_strace_log_has_no_unmapped_paths(log_report):
    # Arrange
    rows = log_report["items"]
    # Act
    absolute = [r for r in rows if r["path"].startswith("/")]
    # Assert
    assert absolute == [] and len(rows) == 9


def test_strace_log_without_path_map_finds_no_project_truth(moved_toy):
    # Arrange
    rec, host, log, env = moved_toy
    out = host.parent / "unmapped.json"
    # Act
    res = _cli(
        ["--project", str(host), "--strace-log", str(log), "--out", str(out),
         "--dsn", DSN],
        env,
    )  # fmt: skip
    # Assert
    assert res.returncode == 0 and _load_json(out)["n_truth"] == 0, res.stderr


def test_session_requires_strace_log(moved_toy):
    # Arrange
    _, host, _, env = moved_toy
    # Act
    res = _cli(
        ["--project", str(host), "--cmd", "true", "--session", "x",
         "--out", str(host.parent / "x.json")],
        env,
    )  # fmt: skip
    # Assert
    assert res.returncode == 2 and "--session" in res.stderr
