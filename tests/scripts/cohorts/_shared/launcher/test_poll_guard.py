#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/_poll_guard.sh.

stdlib unittest; subprocess-driven hand-rolled bash stubs (no mocks
per STX-NM001). Each test sets up a tmp runtime + workdir + a stub
``apptainer`` binary on PATH, then sources _poll_guard.sh in a child
bash and asserts the exit code matches the documented contract:

    0  submission.json arrived
    3  capsule died (no instance + stale heartbeat) without submission
    4  poll timeout reached without submission

The tests run with very short polling intervals (1-2 s) so the suite
completes in seconds — the production defaults are 30 s interval /
30 min timeout / 90 s heartbeat-stale.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env


REPO_ROOT = Path(__file__).resolve().parents[5]
POLL_GUARD = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher" / "_poll_guard.sh"


def _write_heartbeat(runtime_dir: Path, ts: float, state: str = "idle"):
    """Write a heartbeat.json shaped like SAC's runtime heartbeat."""
    hb = {
        "ts": ts,
        "pid": 17,
        "state": state,
        "started_at": ts - 1,
        "elapsed_s": 1.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
    }
    (runtime_dir / "heartbeat.json").write_text(json.dumps(hb))


def _make_apptainer_stub(bin_dir: Path, instances_alive: bool, name: str):
    """Hand-rolled apptainer stub that prints a fake instance list.

    ``instances_alive=True``  → outputs a line ``<name> 12345 ...`` so
                                 the poll-guard's grep matches.
    ``instances_alive=False`` → outputs the header only (instance dead).
    """
    if instances_alive:
        body = f'echo "{name} 12345 fake fake.sif"\n'
    else:
        body = ""  # empty instance list
    script = (
        "#!/bin/bash\n"
        'if [ "$1" = "instance" ] && [ "$2" = "list" ]; then\n'
        f"  {body}"
        "fi\n"
        "exit 0\n"
    )
    p = bin_dir / "apptainer"
    p.write_text(script)
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


def _run_poll_guard(
    *,
    runtime_dir: Path,
    claims_path: Path,
    apptainer_bin: Path,
    poll_interval_s: int = 1,
    poll_timeout_s: int = 10,
    heartbeat_stale_s: int = 3,
    timeout: int = 30,
    name: str = "clew-cohort-a-capsule-test01",
    min_submission_mtime: int | None = None,
) -> subprocess.CompletedProcess:
    """Drive the poll-guard helper directly via `bash -c source + call`.

    No mocks; runs in a real child bash that just sources the script
    and invokes the function. Tunables are passed via env so tests
    don't have to wait the production 30 s/30 min defaults.

    ``min_submission_mtime``: if provided, exported as
    ``CLEW_MIN_SUBMISSION_MTIME`` so the success branch rejects a
    leftover-stale submission.json (mtime below this epoch) and keeps
    polling instead of false-positiving SUCCESS.
    """
    env = child_env()
    env.update({
        "CLEW_POLL_INTERVAL_S": str(poll_interval_s),
        "CLEW_POLL_TIMEOUT_S": str(poll_timeout_s),
        "CLEW_HEARTBEAT_STALE_S": str(heartbeat_stale_s),
        "CLEW_APPTAINER_BIN": str(apptainer_bin),
    })
    if min_submission_mtime is not None:
        env["CLEW_MIN_SUBMISSION_MTIME"] = str(min_submission_mtime)
    cmd = [
        "bash", "-c",
        f'source "{POLL_GUARD}" && clew_poll_guard "{name}" "{runtime_dir}" "{claims_path}"',
    ]
    return subprocess.run(
        cmd, env=env, capture_output=True, text=True, timeout=timeout,
    )


class _PollGuardHarness(unittest.TestCase):
    """Real fixtures: tmp runtime dir + tmp workdir + stub apptainer."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)
        self.runtime_dir = self.tmp / "runtime"
        self.runtime_dir.mkdir(parents=True)
        self.workdir = self.tmp / "workdir"
        (self.workdir / "data" / "submission").mkdir(parents=True)
        self.claims_path = self.workdir / "data" / "submission" / "submission.json"
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()


class TestPollGuardSuccess(_PollGuardHarness):
    """Submission file appears mid-poll → exit 0."""

    def test_submission_arrives_returns_zero(self):
        apptainer = _make_apptainer_stub(
            self.bin_dir, instances_alive=True,
            name="clew-cohort-a-capsule-test01",
        )
        _write_heartbeat(self.runtime_dir, time.time())
        # Background thread that writes submission.json after 2 s.
        # Poll-guard polls every 1 s → should detect by t+3.
        def _drop_submission():
            time.sleep(2)
            self.claims_path.write_text('{"claims": []}')
        t = threading.Thread(target=_drop_submission, daemon=True)
        t.start()
        r = _run_poll_guard(
            runtime_dir=self.runtime_dir,
            claims_path=self.claims_path,
            apptainer_bin=apptainer,
            poll_interval_s=1,
            poll_timeout_s=15,
        )
        self.assertEqual(r.returncode, 0,
                         f"expected exit 0 (success); got rc={r.returncode}, "
                         f"stdout={r.stdout!r} stderr={r.stderr!r}")
        self.assertIn("SUCCESS", r.stdout)


class TestPollGuardDeath(_PollGuardHarness):
    """Apptainer instance gone + stale heartbeat → exit 3."""

    def test_dead_instance_and_stale_heartbeat_returns_3(self):
        # Apptainer instance "dead" — empty instance list.
        apptainer = _make_apptainer_stub(
            self.bin_dir, instances_alive=False,
            name="clew-cohort-a-capsule-test01",
        )
        # Heartbeat very stale (2 hours ago).
        _write_heartbeat(self.runtime_dir, time.time() - 7200)
        # No submission file ever written.
        r = _run_poll_guard(
            runtime_dir=self.runtime_dir,
            claims_path=self.claims_path,
            apptainer_bin=apptainer,
            poll_interval_s=1,
            poll_timeout_s=120,   # high so timeout doesn't preempt
            heartbeat_stale_s=3,  # short so death triggers fast
            timeout=120,
        )
        # The poll-guard has a 60 s grace before believing death (so
        # the first-heartbeat write doesn't false-positive). To
        # exercise that branch quickly, the test waits past it — we
        # still want the loop to terminate before the test timeout, so
        # use a high subprocess timeout. The function returns 3 once
        # elapsed > 60 s.
        self.assertEqual(r.returncode, 3,
                         f"expected exit 3 (death); got rc={r.returncode}, "
                         f"stdout={r.stdout!r} stderr={r.stderr!r}")
        self.assertIn("FAILED capsule died", r.stderr)


class TestPollGuardTimeout(_PollGuardHarness):
    """No submission, no death → exit 4 on timeout."""

    def test_timeout_without_submission_returns_4(self):
        # Apptainer instance ALIVE the whole time (so death branch
        # never fires) but no submission ever written.
        apptainer = _make_apptainer_stub(
            self.bin_dir, instances_alive=True,
            name="clew-cohort-a-capsule-test01",
        )
        _write_heartbeat(self.runtime_dir, time.time())
        r = _run_poll_guard(
            runtime_dir=self.runtime_dir,
            claims_path=self.claims_path,
            apptainer_bin=apptainer,
            poll_interval_s=1,
            poll_timeout_s=3,    # short so test is fast
            timeout=15,
        )
        self.assertEqual(r.returncode, 4,
                         f"expected exit 4 (timeout); got rc={r.returncode}, "
                         f"stdout={r.stdout!r} stderr={r.stderr!r}")
        self.assertIn("poll timeout", r.stderr)


class TestPollGuardMissingHeartbeat(_PollGuardHarness):
    """Heartbeat file never written + instance gone → death after grace."""

    def test_no_heartbeat_file_treated_as_max_stale(self):
        apptainer = _make_apptainer_stub(
            self.bin_dir, instances_alive=False,
            name="clew-cohort-a-capsule-test01",
        )
        # Deliberately DON'T write heartbeat.json — the helper treats
        # a missing heartbeat as effectively infinitely stale so the
        # death-detection branch trips once the 60 s grace passes.
        r = _run_poll_guard(
            runtime_dir=self.runtime_dir,
            claims_path=self.claims_path,
            apptainer_bin=apptainer,
            poll_interval_s=1,
            poll_timeout_s=120,
            heartbeat_stale_s=3,
            timeout=120,
        )
        self.assertEqual(r.returncode, 3,
                         f"expected exit 3 on missing heartbeat after grace; "
                         f"got rc={r.returncode}, stdout={r.stdout!r} "
                         f"stderr={r.stderr!r}")


class TestPollGuardStaleSubmissionMtimeGate(_PollGuardHarness):
    """CLEW_MIN_SUBMISSION_MTIME — wrong-green fix (2026-06-06).

    Background: a leftover submission.json from a prior run on the
    same path caused poll_guard to fire SUCCESS at t+30s on a 9 h-old
    file, and spartan_one_capsule.sh returned rc=0 with no fresh
    work. These tests verify the mtime gate.
    """

    def test_stale_submission_ignored_then_fresh_write_succeeds(self):
        """Old submission ignored; new write (mtime >= min) passes."""
        apptainer = _make_apptainer_stub(
            self.bin_dir, instances_alive=True,
            name="clew-cohort-a-capsule-test01",
        )
        _write_heartbeat(self.runtime_dir, time.time())

        # Stale leftover: written NOW but min_mtime is set far in the
        # future (we use "now + 5" so the live file's mtime is below
        # the gate). Then 6 s later a fresh write happens with mtime
        # equal to now-after-the-bump, which should clear the gate.
        self.claims_path.write_text('{"claims": ["STALE"]}')
        gate_epoch = int(time.time()) + 5

        def _drop_fresh_submission():
            # Wait past the gate epoch then re-write the file.
            time.sleep(6)
            self.claims_path.write_text('{"claims": ["FRESH"]}')

        t = threading.Thread(target=_drop_fresh_submission, daemon=True)
        t.start()

        r = _run_poll_guard(
            runtime_dir=self.runtime_dir,
            claims_path=self.claims_path,
            apptainer_bin=apptainer,
            poll_interval_s=1,
            poll_timeout_s=15,
            min_submission_mtime=gate_epoch,
            timeout=30,
        )
        self.assertEqual(r.returncode, 0,
                         f"expected exit 0 once fresh write clears mtime gate; "
                         f"got rc={r.returncode}, stdout={r.stdout!r} "
                         f"stderr={r.stderr!r}")
        self.assertIn("SUCCESS", r.stdout)
        # The first poll cycle should have logged the stale-ignore.
        self.assertIn("WARN stale submission ignored", r.stdout)
        # Final file content is the FRESH payload, not STALE.
        self.assertIn("FRESH", self.claims_path.read_text())

    def test_only_stale_submission_hits_timeout(self):
        """If submission stays stale and no fresh write → timeout (4)."""
        apptainer = _make_apptainer_stub(
            self.bin_dir, instances_alive=True,
            name="clew-cohort-a-capsule-test01",
        )
        _write_heartbeat(self.runtime_dir, time.time())

        # Leftover submission is in place; the gate is far above its
        # mtime so it stays "stale" the whole run.
        self.claims_path.write_text('{"claims": ["STALE"]}')
        gate_epoch = int(time.time()) + 3600  # 1 h in future

        r = _run_poll_guard(
            runtime_dir=self.runtime_dir,
            claims_path=self.claims_path,
            apptainer_bin=apptainer,
            poll_interval_s=1,
            poll_timeout_s=4,
            min_submission_mtime=gate_epoch,
            timeout=15,
        )
        self.assertEqual(r.returncode, 4,
                         f"expected exit 4 (timeout) — stale submission "
                         f"must NOT trip SUCCESS; got rc={r.returncode}, "
                         f"stdout={r.stdout!r} stderr={r.stderr!r}")
        self.assertIn("poll timeout", r.stderr)
        self.assertIn("WARN stale submission ignored", r.stdout)

    def test_min_mtime_unset_preserves_old_behaviour(self):
        """No CLEW_MIN_SUBMISSION_MTIME → any existing file = SUCCESS."""
        apptainer = _make_apptainer_stub(
            self.bin_dir, instances_alive=True,
            name="clew-cohort-a-capsule-test01",
        )
        _write_heartbeat(self.runtime_dir, time.time())
        # Old-style invocation — leftover file should still trip
        # SUCCESS so the new gating doesn't break callers that haven't
        # opted in yet.
        self.claims_path.write_text('{"claims": ["LEGACY"]}')
        r = _run_poll_guard(
            runtime_dir=self.runtime_dir,
            claims_path=self.claims_path,
            apptainer_bin=apptainer,
            poll_interval_s=1,
            poll_timeout_s=8,
            # No min_submission_mtime kwarg → env not set.
        )
        self.assertEqual(r.returncode, 0,
                         f"backwards-compat: with no CLEW_MIN_SUBMISSION_MTIME, "
                         f"an existing file must still trip SUCCESS; got "
                         f"rc={r.returncode}")
        self.assertIn("SUCCESS", r.stdout)
        self.assertNotIn("WARN stale submission ignored", r.stdout)


class TestPollGuardArgValidation(unittest.TestCase):
    """Missing args should fail loud — basic shell-arg discipline."""

    def test_missing_name_fails_loud(self):
        cmd = ["bash", "-c", f'source "{POLL_GUARD}" && clew_poll_guard']
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10, env=child_env())
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("agent name required", r.stderr)

    def test_missing_runtime_dir_fails_loud(self):
        cmd = [
            "bash", "-c",
            f'source "{POLL_GUARD}" && clew_poll_guard agent-x',
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10, env=child_env())
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("runtime_dir required", r.stderr)


if __name__ == "__main__":
    unittest.main()

# EOF
