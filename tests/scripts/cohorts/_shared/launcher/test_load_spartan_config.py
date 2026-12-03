#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/_load_spartan_config.py.

The helper is wrapped with @stx.session(archive_format="tar.gz") (operator
msg 1491, 2026-06-09). When `main()` is called with arguments — as these
tests do — the decorator bypasses session start/close and invokes the
function body directly, so the test path does NOT spam
`_load_spartan_config_out/RUNNING/...` dirs.

These tests:

  - exercise per-cohort dispatch via fixture config dirs;
  - assert scratch-ban firing on any /data/scratch/* path;
  - confirm `eval` safety (shlex-quoted) of emit_shell();
  - end-to-end smoke against the real config/SPARTAN.yaml shipped in
    the repo (via main(..., config_dir=<repo>/config) so the
    decorator's CWD-relative CONFIG injection isn't exercised here —
    that's covered by the CLI smoke run in the PR description).

The override-knob tests from v0 are DROPPED — operator killed the
CLEW_*_OVERRIDE env var machinery ("fallback はダメ"). Single source
of truth is SPARTAN.yaml.

stdlib unittest only. Run via:

    /home/ywatanabe/proj/paper-scitex-clew/.venv/bin/python -m pytest \\
        tests/scripts/cohorts/_shared/launcher/test_load_spartan_config.py

(or /opt/venv-agent/bin/python -m pytest if the project .venv isn't
set up locally).
"""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[5]
LAUNCHER_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher"


def _load_loader():
    spec = importlib.util.spec_from_file_location(
        "_load_spartan_config",
        LAUNCHER_DIR / "_load_spartan_config.py",
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_load_spartan_config"] = mod
    spec.loader.exec_module(mod)
    return mod


LDR = _load_loader()


# Skip gate: if scitex_io isn't importable in the running interpreter
# (e.g. a CI runner that didn't `pip install scitex`), every
# main()-with-config_dir test would FATAL on the load step. Per
# operator's "no fallback" directive the helper itself MUST hard-fail,
# so we don't soften the helper — we skip the tests cleanly instead.
try:
    import scitex_io  # noqa: F401
    HAS_SCITEX_IO = True
except Exception:  # pragma: no cover - env-dep
    HAS_SCITEX_IO = False


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

_FIXTURE_YAML = """\
SPARTAN:
  PUNIM_ROOT:      f"/data/gpfs/projects/punim0264/{user}/paper-scitex-clew"
  RUNS_DIR:        f"/data/gpfs/projects/punim0264/{user}/paper-scitex-clew/runs"
  SCITEX_HOME:     f"/data/gpfs/projects/punim0264/{user}/paper-scitex-clew/.scitex"
  SUPERVISOR_PATH: f"/data/gpfs/projects/punim0264/{user}/paper-scitex-clew/runs/supervisor_prod.sh"
  WORKDIR_EXAMPLE:
    A: "./data/cohort_a_corebench/workdir-example"
    B: "./data/cohort_b_bixbench/workdir-example"
    C: "./data/cohort_c_biomysterybench/workdir-example"
  SLURM_LOG_DIR:
    A: "runs/cohort_a/slurm"
    B: "runs/cohort_b/slurm"
    C: "runs/cohort_c/slurm"
"""


def _write_fixture(tmp: Path, body: str = _FIXTURE_YAML) -> Path:
    """Create <tmp>/SPARTAN.yaml; return the config DIRECTORY (the
    helper accepts a dir, not a file path)."""
    (tmp / "SPARTAN.yaml").write_text(body, encoding="utf-8")
    return tmp


def _run_main(cohort: str, user: str, cdir: Path) -> tuple[int, str]:
    """Invoke main() with explicit args (bypasses @stx.session lifecycle)
    and return (exit_code, captured_stdout)."""
    buf = io.StringIO()
    saved = sys.stdout
    sys.stdout = buf
    try:
        rc = LDR.main(cohort=cohort, user=user, config_dir=str(cdir))
    finally:
        sys.stdout = saved
    return rc, buf.getvalue()


def _parse_exports(stdout: str) -> dict[str, str]:
    """Parse `export NAME='value'` lines into a dict using shlex."""
    import shlex

    out: dict[str, str] = {}
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        if not line.startswith("export "):
            raise AssertionError(f"non-export line in stdout: {line!r}")
        body = line[len("export "):]
        name, _, value = body.partition("=")
        # shlex.split handles single-quoted values with embedded specials.
        parts = shlex.split(value)
        out[name] = parts[0] if parts else ""
    return out


# ---------------------------------------------------------------------------
# main(): per-cohort dispatch
# ---------------------------------------------------------------------------

@unittest.skipUnless(HAS_SCITEX_IO, "scitex_io not installed in this interpreter")
class TestMainCohortPaths(unittest.TestCase):
    def test_cohort_a_resolves_all_keys(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = _write_fixture(Path(td))
            rc, out = _run_main("A", "ywatanabe", cdir)
        self.assertEqual(rc, 0)
        got = _parse_exports(out)
        self.assertEqual(
            got["CLEW_PUNIM_ROOT"],
            "/data/gpfs/projects/punim0264/ywatanabe/paper-scitex-clew",
        )
        self.assertEqual(
            got["CLEW_RUNS_DIR"],
            "/data/gpfs/projects/punim0264/ywatanabe/paper-scitex-clew/runs",
        )
        self.assertEqual(
            got["CLEW_SCITEX_HOME"],
            "/data/gpfs/projects/punim0264/ywatanabe/paper-scitex-clew/.scitex",
        )
        self.assertEqual(
            got["CLEW_SUPERVISOR_PATH"],
            "/data/gpfs/projects/punim0264/ywatanabe/paper-scitex-clew/runs/supervisor_prod.sh",
        )
        self.assertEqual(
            got["CLEW_WORKDIR_EXAMPLE"],
            "./data/cohort_a_corebench/workdir-example",
        )
        self.assertEqual(got["CLEW_SLURM_LOG_DIR"], "runs/cohort_a/slurm")

    def test_cohort_b_picks_bixbench_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = _write_fixture(Path(td))
            rc, out = _run_main("B", "ywatanabe", cdir)
        self.assertEqual(rc, 0)
        got = _parse_exports(out)
        self.assertEqual(
            got["CLEW_WORKDIR_EXAMPLE"],
            "./data/cohort_b_bixbench/workdir-example",
        )
        self.assertEqual(got["CLEW_SLURM_LOG_DIR"], "runs/cohort_b/slurm")
        # Non-cohort-keyed fields are identical across cohorts.
        self.assertEqual(
            got["CLEW_PUNIM_ROOT"],
            "/data/gpfs/projects/punim0264/ywatanabe/paper-scitex-clew",
        )

    def test_cohort_c_picks_biomystery_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = _write_fixture(Path(td))
            rc, out = _run_main("C", "ywatanabe", cdir)
        self.assertEqual(rc, 0)
        got = _parse_exports(out)
        self.assertEqual(
            got["CLEW_WORKDIR_EXAMPLE"],
            "./data/cohort_c_biomysterybench/workdir-example",
        )
        self.assertEqual(got["CLEW_SLURM_LOG_DIR"], "runs/cohort_c/slurm")

    def test_cohort_lowercase_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = _write_fixture(Path(td))
            rc, out = _run_main("a", "ywatanabe", cdir)
        self.assertEqual(rc, 0)
        got = _parse_exports(out)
        self.assertEqual(got["CLEW_SLURM_LOG_DIR"], "runs/cohort_a/slurm")

    def test_unknown_cohort_raises(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = _write_fixture(Path(td))
            with self.assertRaises(ValueError) as ctx:
                LDR.main(cohort="Z", user="ywatanabe", config_dir=str(cdir))
            self.assertIn("cohort='Z'", str(ctx.exception))

    def test_missing_config_dir_raises(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "no-such-config-subdir"
            with self.assertRaises(FileNotFoundError):
                LDR.main(
                    cohort="A",
                    user="ywatanabe",
                    config_dir=str(missing),
                )

    def test_missing_yaml_raises(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # empty dir, no SPARTAN.yaml
            cdir = Path(td)
            with self.assertRaises(FileNotFoundError):
                LDR.main(
                    cohort="A",
                    user="ywatanabe",
                    config_dir=str(cdir),
                )


# ---------------------------------------------------------------------------
# Scratch ban (operator's #1 'no silent loss' guard)
# ---------------------------------------------------------------------------

@unittest.skipUnless(HAS_SCITEX_IO, "scitex_io not installed in this interpreter")
class TestScratchBan(unittest.TestCase):
    def test_yaml_scratch_default_raises(self) -> None:
        bad = _FIXTURE_YAML.replace("/data/gpfs/projects", "/data/scratch/projects")
        with tempfile.TemporaryDirectory() as td:
            cdir = _write_fixture(Path(td), body=bad)
            with self.assertRaises(ValueError) as ctx:
                LDR.main(
                    cohort="A",
                    user="ywatanabe",
                    config_dir=str(cdir),
                )
            self.assertIn("scratch", str(ctx.exception))
            self.assertIn("CLEW_PUNIM_ROOT", str(ctx.exception))

    def test_scratch_anywhere_in_yaml_raises(self) -> None:
        # Single field swap (not the whole YAML) — e.g. someone edits
        # SLURM_LOG_DIR.A to a scratch-rooted absolute path.
        bad = _FIXTURE_YAML.replace(
            'A: "runs/cohort_a/slurm"',
            'A: "/data/scratch/projects/punim0264/x/slurm"',
        )
        with tempfile.TemporaryDirectory() as td:
            cdir = _write_fixture(Path(td), body=bad)
            with self.assertRaises(ValueError) as ctx:
                LDR.main(
                    cohort="A",
                    user="ywatanabe",
                    config_dir=str(cdir),
                )
            self.assertIn("scratch", str(ctx.exception))
            self.assertIn("CLEW_SLURM_LOG_DIR", str(ctx.exception))


# ---------------------------------------------------------------------------
# _interpolate: f-string substitution + placeholder validation
# ---------------------------------------------------------------------------

class TestInterpolate(unittest.TestCase):
    """Pure-function tests; do not require scitex_io."""

    def test_f_string_substitutes_user(self) -> None:
        got = LDR._interpolate('f"/x/{user}/y"', user="alice", key_label="X")
        self.assertEqual(got, "/x/alice/y")

    def test_single_quoted_f_string(self) -> None:
        got = LDR._interpolate("f'/x/{user}/y'", user="alice", key_label="X")
        self.assertEqual(got, "/x/alice/y")

    def test_plain_string_passes_through(self) -> None:
        got = LDR._interpolate(
            "runs/cohort_a/slurm", user="alice", key_label="X"
        )
        self.assertEqual(got, "runs/cohort_a/slurm")

    def test_unknown_placeholder_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            LDR._interpolate('f"/x/{unknown}"', user="alice", key_label="X")
        self.assertIn("unknown", str(ctx.exception))
        self.assertIn("{user}", str(ctx.exception))

    def test_non_string_raises(self) -> None:
        with self.assertRaises(TypeError):
            LDR._interpolate(42, user="alice", key_label="X")


# ---------------------------------------------------------------------------
# emit_shell: bash-eval safety
# ---------------------------------------------------------------------------

class TestEmitShell(unittest.TestCase):
    def test_quoted_for_eval(self) -> None:
        buf = io.StringIO()
        LDR.emit_shell({"CLEW_FOO": "/some path with spaces"}, stream=buf)
        self.assertEqual(
            buf.getvalue().strip(),
            "export CLEW_FOO='/some path with spaces'",
        )

    def test_simple_value_no_quote_overhead(self) -> None:
        buf = io.StringIO()
        LDR.emit_shell({"CLEW_X": "abc"}, stream=buf)
        self.assertEqual(buf.getvalue().strip(), "export CLEW_X=abc")

    def test_dangerous_chars_safely_quoted(self) -> None:
        # Value with single quote + dollar sign must not break eval.
        buf = io.StringIO()
        LDR.emit_shell({"CLEW_X": "weird'$(rm -rf /)"}, stream=buf)
        out = buf.getvalue().strip()
        self.assertTrue(out.startswith("export CLEW_X="))
        # shlex.quote uses single-quote wrap + '\''-escape.
        self.assertIn("'\"'\"'", out + "X")  # sanity: shlex.quote idiom present


# ---------------------------------------------------------------------------
# End-to-end against the real config/SPARTAN.yaml shipped in the repo
# ---------------------------------------------------------------------------

@unittest.skipUnless(HAS_SCITEX_IO, "scitex_io not installed in this interpreter")
class TestRepoConfig(unittest.TestCase):
    """Smoke test: the real SPARTAN.yaml in the repo round-trips cleanly."""

    def test_real_yaml_resolves_all_cohorts(self) -> None:
        config_dir = REPO_ROOT / "config"
        self.assertTrue(
            (config_dir / "SPARTAN.yaml").is_file(),
            f"missing {config_dir / 'SPARTAN.yaml'}",
        )
        for cohort in ("A", "B", "C"):
            rc, out = _run_main(cohort, "ywatanabe", config_dir)
            self.assertEqual(rc, 0)
            got = _parse_exports(out)
            for name, value in got.items():
                self.assertFalse(
                    value.startswith("/data/scratch/"),
                    f"{name}={value!r} on scratch for cohort {cohort}",
                )
            # Per-cohort dispatch sanity check.
            self.assertIn(f"cohort_{cohort.lower()}", got["CLEW_SLURM_LOG_DIR"])


# ---------------------------------------------------------------------------
# main(): stdout shape end-to-end
# ---------------------------------------------------------------------------

@unittest.skipUnless(HAS_SCITEX_IO, "scitex_io not installed in this interpreter")
class TestMainStdoutShape(unittest.TestCase):
    """Invoke main() in-process; assert the export lines look right."""

    def test_emits_six_export_lines(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = _write_fixture(Path(td))
            rc, out = _run_main("A", "ywatanabe", cdir)
        self.assertEqual(rc, 0)
        lines = [ln for ln in out.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 6)
        for ln in lines:
            self.assertTrue(
                ln.startswith("export CLEW_"),
                f"line not an export: {ln!r}",
            )
        # Spot-check one resolved value.
        joined = "\n".join(lines)
        self.assertIn(
            "/data/gpfs/projects/punim0264/ywatanabe/paper-scitex-clew",
            joined,
        )


if __name__ == "__main__":
    unittest.main()

# EOF
