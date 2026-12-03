#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/spartan_litellm_tunnel.sh.

stdlib unittest only (no pytest); mirrors `test_spartan_aggregate.py`.

The tunnel script is bash; we test it via subprocess + a tempdir-scoped
fake `ssh` (and friends) on $PATH so no real network traffic happens.
The fake binaries:
  - log every invocation to a file under the tempdir, for assertions
  - synthesise success/failure exit codes per the test scenario
"""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[5]
TUNNEL_SH = (
    REPO_ROOT
    / "scripts"
    / "cohorts"
    / "_shared"
    / "launcher"
    / "spartan_litellm_tunnel.sh"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_fake(bin_dir: Path, name: str, body: str) -> Path:
    """Drop an executable bash stub into bin_dir under `name`."""
    path = bin_dir / name
    path.write_text("#!/bin/bash\n" + textwrap.dedent(body), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _run(
    cmd: list[str],
    env: dict | None = None,
    cwd: Path | None = None,
    timeout: int = 30,
) -> subprocess.CompletedProcess:
    """Run a command, capture stdout/stderr, never raise on non-zero."""
    return subprocess.run(
        cmd,
        env=env,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _base_env(bin_dir: Path, pidfile: Path) -> dict:
    """Construct a minimal env: $PATH=bin_dir:/usr/bin:/bin, plus the
    knobs the tunnel script reads."""
    return {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(bin_dir.parent),  # any writable dir works
        "USER": "tester",
        "TMPDIR": "/tmp",
        "CLEW_LITELLM_HOST": "fake-gpu-host",
        "CLEW_LITELLM_PORT": "4000",
        "CLEW_LITELLM_LOCAL_PORT": "4000",
        "CLEW_LITELLM_JUMP": "",
        "CLEW_LITELLM_TUNNEL_PIDFILE": str(pidfile),
        "CLEW_LITELLM_TUNNEL_READY_TIMEOUT": "3",
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSyntax(unittest.TestCase):
    """`bash -n` must accept the script."""

    def test_bash_lint_clean(self):
        cp = _run(["bash", "-n", str(TUNNEL_SH)])
        self.assertEqual(
            cp.returncode,
            0,
            f"bash -n failed:\nstdout={cp.stdout}\nstderr={cp.stderr}",
        )

    def test_preamble_still_syntax_clean(self):
        preamble = TUNNEL_SH.parent / "spartan_preamble.sh"
        cp = _run(["bash", "-n", str(preamble)])
        self.assertEqual(cp.returncode, 0, cp.stderr)

    def test_one_capsule_still_syntax_clean(self):
        one_capsule = TUNNEL_SH.parent / "spartan_one_capsule.sh"
        cp = _run(["bash", "-n", str(one_capsule)])
        self.assertEqual(cp.returncode, 0, cp.stderr)


class TestIdempotentHealthyPath(unittest.TestCase):
    """If /health responds with ANY HTTP code locally, NO ssh should be
    spawned (the tunnel is already up; auth is LiteLLM's concern)."""

    def _fake_curl_emits(self, http_code: str) -> str:
        """Body of a fake curl that prints `http_code` when invoked with
        `-w '%{http_code}'`, succeeds (exit 0) when there's a real
        responder, otherwise prints nothing.

        We honour the `-w '%{http_code}'` contract of the F1a probe so
        the test stays meaningful even if the probe is refactored to
        use a different flag combo.
        """
        if http_code:
            return (
                'for arg in "$@"; do\n'
                '  case "$arg" in\n'
                '    "%{http_code}") printf "' + http_code + '"; exit 0;;\n'
                "  esac\n"
                "done\n"
                "exit 0\n"
            )
        # No response (connection refused): empty stdout, curl exit 7.
        return "exit 7\n"

    def test_no_ssh_when_health_ok(self):
        """Happy path: /health returns 200, tunnel deemed up."""
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            ssh_log = tmp / "ssh-calls.log"
            pidfile = tmp / "tunnel.pid"

            # Fake curl: prints "200" to honour -w '%{http_code}'.
            _write_fake(bin_dir, "curl", self._fake_curl_emits("200"))
            # Fake ssh: SHOULD NOT be called. If it is, log + fail.
            _write_fake(
                bin_dir,
                "ssh",
                f'echo "called: $*" >> "{ssh_log}"\nexit 0\n',
            )
            # Fake ss: report port not bound (irrelevant on the healthy path).
            _write_fake(bin_dir, "ss", "exit 0\n")
            # Fake pgrep / flock so bash doesn't fall back oddly.
            _write_fake(bin_dir, "pgrep", "exit 1\n")  # nothing matches

            env = _base_env(bin_dir, pidfile)
            cp = _run(["bash", str(TUNNEL_SH)], env=env)

            self.assertEqual(cp.returncode, 0, cp.stderr)
            self.assertFalse(
                ssh_log.exists(),
                f"ssh was spawned on the healthy path:\n{ssh_log.read_text() if ssh_log.exists() else ''}",
            )

    def test_no_ssh_when_health_returns_401(self):
        """F1a: LiteLLM 1.52.16 /health returns 401 without the
        master_key header. Before F1a, `curl -sf` rejected this as a
        failure and the ready-check timed out. After F1a, any HTTP code
        proves the tunnel forwards to a live HTTP responder → success.
        """
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            ssh_log = tmp / "ssh-calls.log"
            pidfile = tmp / "tunnel.pid"

            _write_fake(bin_dir, "curl", self._fake_curl_emits("401"))
            _write_fake(
                bin_dir,
                "ssh",
                f'echo "called: $*" >> "{ssh_log}"\nexit 0\n',
            )
            _write_fake(bin_dir, "ss", "exit 0\n")
            _write_fake(bin_dir, "pgrep", "exit 1\n")

            env = _base_env(bin_dir, pidfile)
            cp = _run(["bash", str(TUNNEL_SH)], env=env)

            self.assertEqual(
                cp.returncode,
                0,
                f"401-responder should be treated as healthy (F1a):\n"
                f"stdout={cp.stdout}\nstderr={cp.stderr}",
            )
            self.assertFalse(
                ssh_log.exists(),
                "ssh was spawned even though /health returned 401 "
                "(tunnel was already up, F1a regressed)",
            )

    def test_health_fails_when_no_response(self):
        """If curl returns no HTTP code (connection refused), the
        tunnel is NOT up — the probe must report failure so the spawn
        path runs. Verifies F1a didn't accidentally make the check
        always-pass.
        """
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            pidfile = tmp / "tunnel.pid"
            ssh_log = tmp / "ssh-calls.log"

            # curl always fails to connect — emits nothing, exits non-zero.
            _write_fake(bin_dir, "curl", self._fake_curl_emits(""))
            # ssh: spawn succeeds but post-spawn health poll keeps
            # failing (curl always-empty above), so the ready-timeout
            # fires and the run fails loud. That proves "no response =
            # check fails" without needing a separate harness.
            _write_fake(
                bin_dir,
                "ssh",
                f'echo "$@" >> "{ssh_log}"\nexit 0\n',
            )
            _write_fake(bin_dir, "ss", "exit 1\n")
            _write_fake(bin_dir, "pgrep", "echo 99999 fake-ssh-cmdline\nexit 0\n")

            env = _base_env(bin_dir, pidfile)
            cp = _run(["bash", str(TUNNEL_SH)], env=env, timeout=20)

            self.assertNotEqual(
                cp.returncode,
                0,
                f"no-response should fail the health check, got rc=0:\n"
                f"stdout={cp.stdout}\nstderr={cp.stderr}",
            )
            # ssh WAS called (because the initial probe failed and the
            # spawn path engaged), but the post-spawn poll also failed
            # → fail-loud diagnostic.
            self.assertTrue(
                ssh_log.exists(),
                "spawn path should engage when initial /health probe fails",
            )


class TestPortCollisionFailLoud(unittest.TestCase):
    """If local port is bound but /health doesn't 200, fail loud."""

    def test_port_bound_by_other_process_fails_loud(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            pidfile = tmp / "tunnel.pid"

            # curl /health always fails (no healthy tunnel).
            _write_fake(bin_dir, "curl", "exit 22\n")
            # ss says: port is LISTEN.
            _write_fake(
                bin_dir,
                "ss",
                'echo "LISTEN 0 0 127.0.0.1:4000"\nexit 0\n',
            )
            # ssh: if called, log and succeed — we want to assert it
            # is NOT called.
            ssh_log = tmp / "ssh-calls.log"
            _write_fake(
                bin_dir,
                "ssh",
                f'echo "called: $*" >> "{ssh_log}"\nexit 0\n',
            )
            _write_fake(bin_dir, "pgrep", "exit 1\n")

            env = _base_env(bin_dir, pidfile)
            cp = _run(["bash", str(TUNNEL_SH)], env=env)

            self.assertNotEqual(
                cp.returncode,
                0,
                f"port-collision should fail loud, got rc=0:\n{cp.stdout}\n{cp.stderr}",
            )
            self.assertIn("bound", cp.stderr.lower() + cp.stdout.lower())
            self.assertFalse(
                ssh_log.exists(),
                "ssh was spawned despite port collision",
            )


class TestSshSpawnPath(unittest.TestCase):
    """When the tunnel is NOT up, ssh -fN -L ... must be invoked with
    the expected forward spec."""

    def test_ssh_called_with_local_forward(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            pidfile = tmp / "tunnel.pid"
            ssh_log = tmp / "ssh-calls.log"

            # curl: F1a probe uses `-w '%{http_code}'` and treats any
            # 3-digit body as healthy. Before ssh runs, emit nothing
            # (connection refused). After ssh runs, emit "200" so the
            # post-spawn poll succeeds.
            _write_fake(
                bin_dir,
                "curl",
                f"""
                if [ -f "{ssh_log}" ]; then
                    for arg in "$@"; do
                        case "$arg" in
                            "%{{http_code}}") printf "200"; exit 0;;
                        esac
                    done
                    exit 0
                fi
                exit 7
                """,
            )
            # ssh: log args, touch ssh_log, succeed.
            _write_fake(
                bin_dir,
                "ssh",
                f"""
                echo "$@" >> "{ssh_log}"
                exit 0
                """,
            )
            # ss: port NOT bound (so we don't trip the collision path).
            _write_fake(bin_dir, "ss", "exit 1\n")
            # pgrep: return a fake PID so the spawn function thinks
            # it found our ssh.
            _write_fake(bin_dir, "pgrep", "echo 99999 fake-ssh-cmdline\nexit 0\n")

            env = _base_env(bin_dir, pidfile)
            cp = _run(["bash", str(TUNNEL_SH)], env=env, timeout=20)

            self.assertEqual(cp.returncode, 0, f"stdout={cp.stdout}\nstderr={cp.stderr}")
            self.assertTrue(ssh_log.exists(), "ssh was not spawned")
            log_content = ssh_log.read_text()
            # Expect "-L 4000:127.0.0.1:4000" in the args.
            self.assertIn("-L", log_content)
            self.assertIn("4000:127.0.0.1:4000", log_content)
            self.assertIn("fake-gpu-host", log_content)
            # Pidfile should be written.
            self.assertTrue(pidfile.exists(), "pidfile not written after spawn")


class TestTeardownRemovesPidfile(unittest.TestCase):
    """`spartan_litellm_tunnel_teardown` should remove the pidfile and
    return 0 even when no live ssh process exists."""

    def test_teardown_removes_stale_pidfile(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            pidfile = tmp / "tunnel.pid"
            # Stale PID that almost certainly doesn't exist.
            pidfile.write_text("999999\n")

            # No ssh / curl / etc needed for teardown.
            env = _base_env(bin_dir, pidfile)
            # Source the script with NO_AUTO=1 to skip the auto-ensure,
            # then call teardown.
            env["CLEW_LITELLM_TUNNEL_NO_AUTO"] = "1"

            script = textwrap.dedent(
                f"""
                source "{TUNNEL_SH}"
                spartan_litellm_tunnel_teardown
                """
            )
            cp = _run(["bash", "-c", script], env=env)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            self.assertFalse(
                pidfile.exists(),
                "pidfile should be removed by teardown",
            )

    def test_teardown_noop_when_no_pidfile(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            pidfile = tmp / "no-such-pidfile"

            env = _base_env(bin_dir, pidfile)
            env["CLEW_LITELLM_TUNNEL_NO_AUTO"] = "1"

            script = textwrap.dedent(
                f"""
                source "{TUNNEL_SH}"
                spartan_litellm_tunnel_teardown
                """
            )
            cp = _run(["bash", "-c", script], env=env)
            self.assertEqual(cp.returncode, 0, cp.stderr)


class TestNoAutoSkipsSpawn(unittest.TestCase):
    """CLEW_LITELLM_TUNNEL_NO_AUTO=1 must skip the auto-ensure entirely
    even when sourced (used by these tests + interactive debugging)."""

    def test_no_auto_does_not_call_curl_or_ssh(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            pidfile = tmp / "tunnel.pid"
            ssh_log = tmp / "ssh-calls.log"
            curl_log = tmp / "curl-calls.log"

            _write_fake(
                bin_dir,
                "ssh",
                f'echo "$@" >> "{ssh_log}"\nexit 0\n',
            )
            _write_fake(
                bin_dir,
                "curl",
                f'echo "$@" >> "{curl_log}"\nexit 0\n',
            )

            env = _base_env(bin_dir, pidfile)
            env["CLEW_LITELLM_TUNNEL_NO_AUTO"] = "1"

            cp = _run(["bash", str(TUNNEL_SH)], env=env)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            self.assertFalse(
                ssh_log.exists(), "ssh called despite CLEW_LITELLM_TUNNEL_NO_AUTO=1"
            )
            self.assertFalse(
                curl_log.exists(), "curl called despite CLEW_LITELLM_TUNNEL_NO_AUTO=1"
            )


if __name__ == "__main__":
    unittest.main()
