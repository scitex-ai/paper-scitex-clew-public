#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/prompts/clew_submit.py — the cohort
submit command / pre-submission gate driver.

Drives the command against a STUB ``scitex-dev`` on PATH so every branch
(pass / block / half-enforced / gate-missing / no-draft) is exercised
without the real gate. stdlib unittest only.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
SUBMIT_PY = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "prompts" / "clew_submit.py"


def _load():
    spec = importlib.util.spec_from_file_location("clew_submit", SUBMIT_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["clew_submit"] = mod
    spec.loader.exec_module(mod)
    return mod


SUBMIT = _load()

_PASS = {
    "blocking": False,
    "passed": True,
    "config_source": "/x/config.yaml",
    "checks": [
        {
            "id": "gate-workdir-present",
            "ran": True,
            "passed": True,
            "enforced": False,
            "blocked": False,
            "findings": [],
        },
        {
            "id": "clew-source-reachability",
            "ran": True,
            "passed": True,
            "enforced": True,
            "blocked": False,
            "findings": [],
        },
        {
            "id": "dataset-submission-format",
            "ran": True,
            "passed": True,
            "enforced": True,
            "blocked": False,
            "findings": [],
        },
    ],
}
_BLOCK = {
    "blocking": True,
    "passed": False,
    "config_source": "/x/config.yaml",
    "checks": [
        {
            "id": "gate-workdir-present",
            "ran": True,
            "passed": True,
            "enforced": False,
            "blocked": False,
            "findings": [],
        },
        {
            "id": "clew-source-reachability",
            "ran": True,
            "passed": False,
            "enforced": True,
            "blocked": True,
            "findings": [
                {
                    "check_id": "clew-source-reachability",
                    "kind": "runs_zero",
                    "message": "runs==0",
                    "severity": "error",
                    "fix_hint": "wrap analysis in @stx.session",
                }
            ],
        },
        {
            "id": "dataset-submission-format",
            "ran": True,
            "passed": True,
            "enforced": True,
            "blocked": False,
            "findings": [],
        },
    ],
}
_HALF = {
    "blocking": False,
    "passed": True,
    "config_source": "/x/config.yaml",
    "checks": [
        {
            "id": "gate-workdir-present",
            "ran": True,
            "passed": True,
            "enforced": False,
            "blocked": False,
            "findings": [],
        },
        {
            "id": "dataset-submission-format",
            "ran": True,
            "passed": True,
            "enforced": True,
            "blocked": False,
            "findings": [],
        },
    ],
}


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.wd = self.root / "wd"
        (self.wd / "submission").mkdir(parents=True)
        self.bindir = self.root / "bin"
        self.bindir.mkdir()
        self._orig_path = os.environ.get("PATH", "")
        self._orig_req = os.environ.get("CLEW_GATE_REQUIRED")
        # Pop so every test starts from the DEFAULT (DAG figure REQUIRED)
        # baseline regardless of the ambient env; restored in tearDown.
        self._orig_dag = os.environ.pop("CLEW_REQUIRE_DAG_FIGURE", None)

    def tearDown(self):
        os.environ["PATH"] = self._orig_path
        if self._orig_req is None:
            os.environ.pop("CLEW_GATE_REQUIRED", None)
        else:
            os.environ["CLEW_GATE_REQUIRED"] = self._orig_req
        if self._orig_dag is None:
            os.environ.pop("CLEW_REQUIRE_DAG_FIGURE", None)
        else:
            os.environ["CLEW_REQUIRE_DAG_FIGURE"] = self._orig_dag
        self.tmp.cleanup()

    def _draft(self):
        (self.wd / "submission" / "submission.json").write_text('{"claims":[]}')

    def _dag(self, name: str = "dag.mmd", content: str = "flowchart TD\n  A-->B\n"):
        """Write a NON-EMPTY clew DAG figure into submission/ (default dag.mmd)."""
        (self.wd / "submission" / name).write_text(content)

    def _write_config(self, enforce: list[str]) -> Path:
        """Write a real .scitex/dev/config.yaml the gate report can cite."""
        cfg = self.wd / ".scitex" / "dev" / "config.yaml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        lines = ["project-type: research", "gate:", "  enforce:"]
        lines += [f"    - {e}" for e in enforce]
        cfg.write_text("\n".join(lines) + "\n")
        return cfg

    def _stub_gate(self, report: dict, exit_code: int, enforce=None):
        report = dict(report)
        if enforce is not None:
            report["config_source"] = str(self._write_config(enforce))
        script = self.bindir / "scitex-dev"
        script.write_text(
            "#!/usr/bin/env bash\n"
            f"cat <<'JSON'\n{json.dumps(report)}\nJSON\n"
            f"exit {exit_code}\n"
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        os.environ["PATH"] = f"{self.bindir}:{self._orig_path}"

    def _marker(self):
        return (self.wd / "submission" / ".accepted").is_file()

    def _run(self):
        return SUBMIT.main([str(self.wd)])


class TestSubmit(_Base):
    def test_pass_finalizes(self):
        # A valid passing submission now also ships the clew DAG figure.
        self._draft()
        self._dag()
        self._stub_gate(
            _PASS, 0, enforce=["clew-source-reachability", "dataset-submission-format"]
        )
        self.assertEqual(self._run(), 0)
        self.assertTrue(self._marker())

    def test_block_no_finalize(self):
        self._draft()
        self._stub_gate(
            _BLOCK, 2, enforce=["clew-source-reachability", "dataset-submission-format"]
        )
        self.assertEqual(self._run(), 2)
        self.assertFalse(self._marker())

    def test_scitex_half_enforced_fails_closed(self):
        # scitex config enforces clew + dataset, but the clew check never
        # ran (leaf not registered) -> half-enforced -> fail closed.
        self._draft()
        self._stub_gate(
            _HALF, 0, enforce=["clew-source-reachability", "dataset-submission-format"]
        )
        self.assertEqual(self._run(), 5)
        self.assertFalse(self._marker())

    def test_renders_every_finding_fix_hint(self):
        # A blocked check with TWO findings + an advisory check with a
        # finding — every findings[].fix_hint (schema
        # checks[].findings[].fix_hint) must be rendered, gated on
        # blocking==true (exit 2).
        report = {
            "blocking": True,
            "passed": False,
            "config_source": None,
            "checks": [
                {
                    "id": "clew-source-reachability",
                    "ran": True,
                    "passed": False,
                    "enforced": True,
                    "blocked": True,
                    "findings": [
                        {
                            "check_id": "clew-source-reachability",
                            "kind": "runs_zero",
                            "message": "runs==0",
                            "severity": "error",
                            "fix_hint": "HINT_RUNS wrap in @stx.session",
                        },
                        {
                            "check_id": "clew-source-reachability",
                            "kind": "unsourced",
                            "message": "claim 3 unsourced",
                            "severity": "error",
                            "fix_hint": "HINT_UNSOURCED add source_file to claim 3",
                        },
                    ],
                },
                {
                    "id": "dataset-submission-format",
                    "ran": True,
                    "passed": False,
                    "enforced": False,
                    "blocked": False,
                    "findings": [
                        {
                            "check_id": "dataset-submission-format",
                            "kind": "warn",
                            "message": "note",
                            "severity": "warning",
                            "fix_hint": "HINT_ADVISORY tidy the notes field",
                        },
                    ],
                },
            ],
        }
        self._draft()
        self._stub_gate(report, 2)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self._run()
        out = buf.getvalue()
        self.assertEqual(rc, 2)
        self.assertIn("HINT_RUNS", out)  # first blocked finding
        self.assertIn("HINT_UNSOURCED", out)  # second finding on same check
        self.assertIn("HINT_ADVISORY", out)  # advisory finding also rendered
        self.assertFalse(self._marker())

    def test_plain_only_dataset_enforced_passes(self):
        # plain config enforces ONLY dataset-submission-format; the absent
        # clew check is NOT expected, so the same _HALF report is NOT
        # half-enforced for the plain arm -> finalizes.
        self._draft()
        self._dag()
        self._stub_gate(_HALF, 0, enforce=["dataset-submission-format"])
        self.assertEqual(self._run(), 0)
        self.assertTrue(self._marker())

    def test_no_draft(self):
        self._stub_gate(_PASS, 0)
        self.assertEqual(self._run(), 3)

    def test_gate_missing_required_fails_closed(self):
        self._draft()
        os.environ["PATH"] = "/nonexistent-empty-dir"
        os.environ["CLEW_GATE_REQUIRED"] = "1"
        self.assertEqual(self._run(), 4)
        self.assertFalse(self._marker())

    def test_gate_missing_optional_finalizes(self):
        self._draft()
        os.environ["PATH"] = "/nonexistent-empty-dir"
        os.environ["CLEW_GATE_REQUIRED"] = "0"
        self.assertEqual(self._run(), 0)
        self.assertTrue(self._marker())


class TestDagFigureGate(_Base):
    """The post-gate, pre-finalize DAG-figure requirement.

    The scitex-dev gate is stubbed to PASS in every case here so we isolate
    the CLEW_REQUIRE_DAG_FIGURE behaviour that runs AFTER the gate passes and
    BEFORE the accept marker is written.
    """

    def _stub_pass(self):
        self._stub_gate(
            _PASS, 0, enforce=["clew-source-reachability", "dataset-submission-format"]
        )

    def test_dag_mmd_present_finalizes_and_prints_sentinel(self):
        # gate passes AND a non-empty submission/dag.mmd ships -> finalize.
        self._draft()
        self._dag("dag.mmd")
        self._stub_pass()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self._run()
        self.assertEqual(rc, 0)
        self.assertTrue(self._marker())
        self.assertIn(SUBMIT.COMPLETION_SENTINEL, buf.getvalue())

    def test_dag_svg_present_is_accepted(self):
        # any of the accepted names satisfies the requirement (svg here).
        self._draft()
        self._dag("dag.svg", "<svg></svg>\n")
        self._stub_pass()
        self.assertEqual(self._run(), 0)
        self.assertTrue(self._marker())

    def test_dag_png_present_is_accepted(self):
        # a non-empty png also satisfies the requirement.
        self._draft()
        self._dag("dag.png", "\x89PNG\r\n\x1a\n")
        self._stub_pass()
        self.assertEqual(self._run(), 0)
        self.assertTrue(self._marker())

    def test_missing_dag_figure_rejects_after_gate_pass(self):
        # gate passes but NO figure + default-required -> exit 6, NO marker,
        # NO sentinel.
        self._draft()
        self._stub_pass()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self._run()
        self.assertEqual(rc, 6)
        self.assertFalse(self._marker())
        self.assertNotIn(SUBMIT.COMPLETION_SENTINEL, buf.getvalue())

    def test_empty_dag_figure_rejects_after_gate_pass(self):
        # a 0-byte figure proves nothing and does NOT count -> exit 6.
        self._draft()
        self._dag("dag.mmd", "")
        self._stub_pass()
        self.assertEqual(self._run(), 6)
        self.assertFalse(self._marker())

    def test_dag_figure_optout_finalizes_without_figure(self):
        # CLEW_REQUIRE_DAG_FIGURE=0 opts out -> finalize despite no figure.
        self._draft()
        os.environ["CLEW_REQUIRE_DAG_FIGURE"] = "0"
        self._stub_pass()
        self.assertEqual(self._run(), 0)
        self.assertTrue(self._marker())


if __name__ == "__main__":
    unittest.main()
