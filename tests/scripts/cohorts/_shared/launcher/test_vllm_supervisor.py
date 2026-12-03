#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/_vllm_supervisor_loop.sh
and spartan_vllm_supervisor.sh — the durable vLLM-stack launcher
chain (lead item 1, msg ff6b6953).

stdlib unittest; subprocess-driven hand-rolled bash stubs (no mocks
per STX-NM001). The inner loop is exercised against stub
"supervisor" scripts that exit in known patterns; the outer launcher
is exercised against stub ssh/scp binaries on PATH so the test
suite can verify arg-handling + idempotency without touching
network or spartan.

Inner loop exit-code contract (from _vllm_supervisor_loop.sh
docstring):
    0   stop sentinel detected; clean exit
    2   max restarts reached without successful long-running run
    3   SUPERVISOR_PATH missing / not executable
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
LAUNCHER_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher"
LOOP_SCRIPT = LAUNCHER_DIR / "_vllm_supervisor_loop.sh"
OUTER_SCRIPT = LAUNCHER_DIR / "spartan_vllm_supervisor.sh"


def _write_stub_supervisor(
    path: Path,
    *,
    exit_code: int = 0,
    sleep_s: float = 0.0,
    side_effect_cmd: str = "",
) -> Path:
    """Hand-rolled stub supervisor script.

    Mimics supervisor_prod.sh's surface (just a script that runs +
    exits). ``side_effect_cmd`` is bash injected before the sleep —
    e.g. `touch $STOP_SENTINEL` to make the next loop iteration
    detect the stop sentinel.
    """
    body = "#!/bin/bash\n"
    if side_effect_cmd:
        body += side_effect_cmd + "\n"
    if sleep_s > 0:
        body += f"sleep {sleep_s}\n"
    body += f"exit {exit_code}\n"
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _run_loop(
    *,
    supervisor_path: str = "",
    max_restarts: int = 3,
    respawn_delay_s: float = 0.1,
    stop_sentinel: str = "",
    loop_log: str = "",
    timeout: int = 30,
) -> subprocess.CompletedProcess:
    """Run _vllm_supervisor_loop.sh in a child bash with tunables
    passed via env so tests don't wait the production 10 s respawn
    delay / 100 restart cap.
    """
    env = child_env()
    env.update({
        "CLEW_VLLM_RESPAWN_DELAY_S": str(respawn_delay_s),
        "CLEW_VLLM_MAX_RESTARTS": str(max_restarts),
    })
    if stop_sentinel:
        env["CLEW_VLLM_STOP_SENTINEL"] = stop_sentinel
    if loop_log:
        env["CLEW_VLLM_LOOP_LOG"] = loop_log
    cmd = ["bash", str(LOOP_SCRIPT), supervisor_path] if supervisor_path else ["bash", str(LOOP_SCRIPT)]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)


class TestVllmSupervisorLoop(unittest.TestCase):
    """Inner respawn-loop script behaviour."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmpdir = Path(self.tmp.name)
        self.log = self.tmpdir / "loop.log"
        self.sentinel = self.tmpdir / "stop"
        self.supervisor = self.tmpdir / "supervisor.sh"

    def _tail_log(self) -> str:
        return self.log.read_text() if self.log.exists() else ""

    def test_missing_supervisor_path_exits_3(self):
        """SUPERVISOR_PATH that doesn't exist on disk → rc=3 immediately."""
        r = _run_loop(
            supervisor_path=str(self.tmpdir / "nonexistent.sh"),
            loop_log=str(self.log),
            stop_sentinel=str(self.sentinel),
            timeout=5,
        )
        self.assertEqual(r.returncode, 3, f"stderr: {r.stderr!r}")

    def test_stub_supervisor_runs_once_under_max_restarts_cap(self):
        """A supervisor that exits quickly + max_restarts=2 should
        complete 2 invocations + exit rc=2 (cap exceeded)."""
        _write_stub_supervisor(self.supervisor, exit_code=0, sleep_s=0)
        r = _run_loop(
            supervisor_path=str(self.supervisor),
            max_restarts=2,
            respawn_delay_s=0.1,
            loop_log=str(self.log),
            stop_sentinel=str(self.sentinel),
            timeout=10,
        )
        self.assertEqual(r.returncode, 2, f"stderr: {r.stderr!r}")
        log = self._tail_log()
        # Should have launched the supervisor exactly 2 times before
        # the cap kicked in.
        self.assertIn("attempt 1,", log)
        self.assertIn("attempt 2,", log)
        self.assertNotIn("attempt 3,", log)
        self.assertIn("max_restarts=2 exceeded", log)

    def test_stop_sentinel_triggers_clean_exit(self):
        """Supervisor that touches the stop sentinel on its first
        invocation → loop's next iteration check exits rc=0."""
        _write_stub_supervisor(
            self.supervisor,
            exit_code=0,
            sleep_s=0,
            side_effect_cmd=f'touch "{self.sentinel}"',
        )
        r = _run_loop(
            supervisor_path=str(self.supervisor),
            max_restarts=10,  # cap shouldn't matter; sentinel triggers first
            respawn_delay_s=0.1,
            loop_log=str(self.log),
            stop_sentinel=str(self.sentinel),
            timeout=10,
        )
        self.assertEqual(r.returncode, 0, f"stderr: {r.stderr!r}")
        log = self._tail_log()
        self.assertIn("stop sentinel", log)
        self.assertIn("clean exit", log)

    def test_pre_clean_removes_stale_sentinel(self):
        """If sentinel exists at startup (stale from prior run), it's
        removed before the loop begins — otherwise a fresh launch
        would exit immediately on the first iteration check.
        Verified by: pre-create sentinel + use a supervisor that
        respawns into the cap; if cleanup didn't fire, loop would
        exit rc=0 on first check; cap exit (rc=2) means cleanup
        worked."""
        self.sentinel.touch()
        _write_stub_supervisor(self.supervisor, exit_code=1, sleep_s=0)
        r = _run_loop(
            supervisor_path=str(self.supervisor),
            max_restarts=2,
            respawn_delay_s=0.1,
            loop_log=str(self.log),
            stop_sentinel=str(self.sentinel),
            timeout=10,
        )
        # Cap-exit, not sentinel-exit — proves the stale sentinel was
        # removed during init.
        self.assertEqual(r.returncode, 2, f"stderr: {r.stderr!r}")
        log = self._tail_log()
        self.assertIn("removing stale stop sentinel", log)

    def test_short_lived_supervisor_warning(self):
        """If a supervisor exits in <30s, the loop logs a WARN about
        config-bug probability. Verified by: stub exits in 0s, log
        contains the warn line."""
        _write_stub_supervisor(self.supervisor, exit_code=1, sleep_s=0)
        r = _run_loop(
            supervisor_path=str(self.supervisor),
            max_restarts=1,
            respawn_delay_s=0.1,
            loop_log=str(self.log),
            stop_sentinel=str(self.sentinel),
            timeout=10,
        )
        # max_restarts=1 → cap on 2nd iteration; rc=2.
        self.assertEqual(r.returncode, 2, f"stderr: {r.stderr!r}")
        log = self._tail_log()
        self.assertIn("short-lived supervisor", log)

    def test_loop_log_contains_essential_telemetry(self):
        """Loop log header must record: supervisor path, respawn
        delay, max restarts, stop sentinel, pid, cgroup. These are
        the load-bearing diagnostics when debugging a 49-array
        failure post-mortem."""
        _write_stub_supervisor(self.supervisor, exit_code=0, sleep_s=0,
                               side_effect_cmd=f'touch "{self.sentinel}"')
        r = _run_loop(
            supervisor_path=str(self.supervisor),
            max_restarts=10,
            respawn_delay_s=0.1,
            loop_log=str(self.log),
            stop_sentinel=str(self.sentinel),
            timeout=10,
        )
        self.assertEqual(r.returncode, 0)
        log = self._tail_log()
        self.assertIn(str(self.supervisor), log)
        self.assertIn("respawn_delay=", log)
        self.assertIn("max_restarts=10", log)
        self.assertIn(str(self.sentinel), log)
        self.assertIn("pid=", log)
        self.assertIn("cgroup:", log)


def _make_ssh_stub(bin_dir: Path, *, stdout: str = "", exit_code: int = 0) -> Path:
    """Hand-rolled ssh stub. Captures invocation args to a log file
    (bin_dir/ssh.calls) for later assertion + prints `stdout` + exits
    with `exit_code`. Same stub for scp."""
    body = (
        "#!/bin/bash\n"
        f'echo "$@" >> "{bin_dir}/ssh.calls"\n'
        f'echo "{stdout}"\n'
        f"exit {exit_code}\n"
    )
    p = bin_dir / "ssh"
    p.write_text(body)
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    # scp uses the same body (the outer script just needs scp to
    # succeed; tests don't inspect scp args separately).
    scp = bin_dir / "scp"
    scp.write_text(body.replace("ssh.calls", "scp.calls"))
    scp.chmod(scp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


def _run_outer(
    *,
    args: list[str],
    ssh_stdout: str = "",
    ssh_exit: int = 0,
    timeout: int = 15,
) -> tuple[subprocess.CompletedProcess, Path]:
    """Run the outer launcher with stubbed ssh/scp on PATH.

    Returns (CompletedProcess, ssh_calls_log_path).
    """
    tmp = tempfile.mkdtemp()
    bin_dir = Path(tmp) / "bin"
    bin_dir.mkdir()
    _make_ssh_stub(bin_dir, stdout=ssh_stdout, exit_code=ssh_exit)
    env = child_env()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    # Pin a writable known_hosts so the script doesn't try to mkdir
    # under a read-only $HOME during the test.
    env["CLEW_SPARTAN_KNOWN_HOSTS"] = f"{tmp}/known_hosts"
    cmd = ["bash", str(OUTER_SCRIPT)] + args
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    return r, bin_dir / "ssh.calls"


class TestSpartanVllmSupervisorOuter(unittest.TestCase):
    """Outer launcher behaviour (with stubbed ssh/scp).

    The 'main' path requires a real GPU node; tests cover the
    arg-handling + idempotency + subcommand surfaces that DON'T
    require actual ssh to a spartan compute node.
    """

    def test_status_subcommand_invokes_ssh(self):
        """--status NODE → ssh to NODE with state-dump command."""
        r, calls = _run_outer(
            args=["--status", "spartan-gpgpu-fake"],
            ssh_stdout="fake-state-output",
            ssh_exit=0,
        )
        self.assertEqual(r.returncode, 0, f"stderr: {r.stderr!r}")
        self.assertIn("status for spartan-gpgpu-fake", r.stdout + r.stderr)
        calls_text = calls.read_text() if calls.exists() else ""
        self.assertIn("spartan-gpgpu-fake", calls_text)
        self.assertIn("state_prod.json", calls_text)

    def test_stop_subcommand_touches_sentinel(self):
        """--stop NODE → ssh to NODE with `touch <sentinel>` command."""
        r, calls = _run_outer(
            args=["--stop", "spartan-gpgpu-fake"],
            ssh_stdout="sentinel-set",
            ssh_exit=0,
        )
        self.assertEqual(r.returncode, 0, f"stderr: {r.stderr!r}")
        self.assertIn("graceful stop for spartan-gpgpu-fake",
                      r.stdout + r.stderr)
        calls_text = calls.read_text() if calls.exists() else ""
        self.assertIn("vllm_supervisor.stop", calls_text)

    def test_main_idempotent_when_loop_already_alive(self):
        """If pgrep finds an existing _vllm_supervisor_loop.sh pid,
        skip the spawn and return rc=0 with a no-op message.

        Stub ssh returns `12345\n` for the pgrep probe (and
        `connectivity-OK\ncgroup: foo` for the earlier connectivity
        probe). The script's idempotency check expects a non-empty
        first line from the pgrep ssh call.
        """
        r, _calls = _run_outer(
            args=["spartan-gpgpu-fake"],
            # ssh stub returns the SAME stdout for every call. The
            # connectivity probe matches the head -3, and the pgrep
            # probe takes head -1 of the output. Both see this string.
            ssh_stdout="12345",
            ssh_exit=0,
        )
        self.assertEqual(r.returncode, 0, f"stderr: {r.stderr!r}")
        self.assertIn("already alive", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
