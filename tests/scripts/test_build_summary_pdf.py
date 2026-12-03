#!/opt/venv-agent/bin/python
"""Tests for scripts/build_summary_pdf.py (experiment summary PDF generator).

stdlib + unittest only. Does not touch real /data; uses synthetic fixtures
written to a tempdir so the suite runs anywhere.

Run::

    /opt/venv-agent/bin/python -m unittest tests.scripts.test_build_summary_pdf
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import matplotlib
from scripts._shared._subenv import child_env

matplotlib.use("Agg")  # must happen before any pyplot import


THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parents[2]
SCRIPT = REPO_ROOT / "scripts" / "build_summary_pdf.py"
SCRIPTS_DIR = REPO_ROOT / "scripts"


def _load_module():
    """Load scripts/build_summary_pdf.py with scripts/ on sys.path."""
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    spec = importlib.util.spec_from_file_location("bsp_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bsp_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


BSP = _load_module()


# Synthetic fixtures (shape mirrors real _arm_compare.json) -------------------

SYN_B = {
    "cohort": "B",
    "ts": "2026-05-31T00:00:00+00:00",
    "runs_root": "/tmp/syn",
    "oracle": "/tmp/oracle",
    "arms": ["scitex", "plain"],
    "eval_modes": ["str_verifier"],
    "capsules": ["bix-1", "bix-2"],
    "per_arm": {
        "scitex": {
            "n_questions": 3, "n_pass": 2, "n_fail": 1,
            "n_pending": 0, "accuracy": 2 / 3,
            "per_capsule": [
                {"capsule": "bix-1", "n_questions": 2, "n_pass": 2,
                 "n_fail": 0, "n_pending": 0, "accuracy": 1.0,
                 "per_question": []},
                {"capsule": "bix-2", "n_questions": 1, "n_pass": 0,
                 "n_fail": 1, "n_pending": 0, "accuracy": 0.0,
                 "per_question": []},
            ],
        },
        "plain": {
            "n_questions": 3, "n_pass": 3, "n_fail": 0,
            "n_pending": 0, "accuracy": 1.0,
            "per_capsule": [
                {"capsule": "bix-1", "n_questions": 2, "n_pass": 2,
                 "n_fail": 0, "n_pending": 0, "accuracy": 1.0,
                 "per_question": []},
                {"capsule": "bix-2", "n_questions": 1, "n_pass": 1,
                 "n_fail": 0, "n_pending": 0, "accuracy": 1.0,
                 "per_question": []},
            ],
        },
    },
}

SYN_A = {
    "cohort": "A",
    "ts": "2026-05-31T00:00:00+00:00",
    "runs_root": "/tmp/syn",
    "oracle": "/tmp/oracle",
    "arms": ["scitex", "plain"],
    "eval_modes": ["numeric"],
    "capsules": ["capsule-x"],
    "per_arm": {
        "scitex": {
            "n_questions": 2, "n_pass": 2, "n_fail": 0,
            "n_pending": 0, "accuracy": 1.0, "per_capsule": [],
        },
        "plain": {
            "n_questions": 2, "n_pass": 1, "n_fail": 1,
            "n_pending": 0, "accuracy": 0.5, "per_capsule": [],
        },
    },
}


class _Fixture:
    """Tempdir with synthetic _arm_compare.json files."""

    def __init__(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.b = root / "B_arm_compare.json"
        self.a = root / "A_arm_compare.json"
        self.b.write_text(json.dumps(SYN_B))
        self.a.write_text(json.dumps(SYN_A))
        self.out = root / "out.pdf"

    def cleanup(self):
        self.dir.cleanup()


# ---------------------------------------------------------------------------
# Smoke / integration
# ---------------------------------------------------------------------------


class TestSmoke(unittest.TestCase):
    def test_build_pdf_returns_existing_file(self):
        fx = _Fixture()
        try:
            written = BSP.build_pdf(
                fx.out,
                b_compare_path=fx.b,
                a_compare_path=fx.a,
                stable_copy=None,
            )
            self.assertEqual(written, fx.out)
            self.assertTrue(fx.out.exists())
            self.assertGreater(fx.out.stat().st_size, 5000)
            self.assertEqual(fx.out.read_bytes()[:5], b"%PDF-")
        finally:
            fx.cleanup()

    def test_build_pdf_with_no_data_still_writes_pdf(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "empty.pdf"
            written = BSP.build_pdf(
                out, b_compare_path=None, a_compare_path=None, stable_copy=None,
            )
            self.assertTrue(written.exists())
            self.assertGreater(written.stat().st_size, 5000)

    def test_build_pdf_writes_stable_copy(self):
        fx = _Fixture()
        try:
            stable = Path(fx.dir.name) / "stable" / "latest.pdf"
            BSP.build_pdf(
                fx.out, b_compare_path=fx.b, a_compare_path=fx.a,
                stable_copy=stable,
            )
            self.assertTrue(stable.exists())
            self.assertEqual(stable.stat().st_size, fx.out.stat().st_size)
        finally:
            fx.cleanup()


# ---------------------------------------------------------------------------
# Page-count contract
# ---------------------------------------------------------------------------


class TestPdfStructure(unittest.TestCase):
    def test_pdf_has_five_pages(self):
        fx = _Fixture()
        try:
            BSP.build_pdf(
                fx.out, b_compare_path=fx.b, a_compare_path=fx.a, stable_copy=None,
            )
            # PdfPages encodes "/Count <N>" inside the /Pages object
            data = fx.out.read_bytes()
            self.assertIn(b"%PDF-", data)
            # Quick sniff: look for "/Count 5" anywhere in the trailer
            self.assertIn(b"/Count 5", data,
                          msg="PDF should contain exactly 5 pages")
        finally:
            fx.cleanup()


# ---------------------------------------------------------------------------
# CLI / argparse
# ---------------------------------------------------------------------------


class TestCli(unittest.TestCase):
    def test_argparse_out_flag_overrides_default(self):
        ns = BSP._parse_args(["--out", "/tmp/custom.pdf"])
        self.assertEqual(ns.out, Path("/tmp/custom.pdf"))

    def test_argparse_no_stable_copy_flag(self):
        ns = BSP._parse_args(["--no-stable-copy"])
        self.assertTrue(ns.no_stable_copy)

    def test_argparse_failure_modes_json_flag(self):
        ns = BSP._parse_args(["--failure-modes-json", "/tmp/fm.json"])
        self.assertEqual(ns.failure_modes_json, Path("/tmp/fm.json"))

    def test_default_out_is_under_repo(self):
        out = BSP.default_out()
        self.assertTrue(str(out).endswith(".pdf"))
        self.assertIn("runs/summary/experiment_summary_", str(out))

    def test_default_stable_copy_under_docs(self):
        stable = BSP.default_stable_copy()
        self.assertTrue(str(stable).endswith("docs/experiment_summary_latest.pdf"))

    def test_main_with_no_stable_and_custom_out(self):
        fx = _Fixture()
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = BSP.main([
                    "--out", str(fx.out),
                    "--b-compare", str(fx.b),
                    "--a-compare", str(fx.a),
                    "--no-stable-copy",
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(fx.out.exists())
            self.assertIn("wrote", buf.getvalue())
        finally:
            fx.cleanup()


# ---------------------------------------------------------------------------
# Failure-mode override
# ---------------------------------------------------------------------------


class TestFailureModeOverride(unittest.TestCase):
    def test_override_failure_modes_via_json_file(self):
        fx = _Fixture()
        try:
            fm = {
                "scitex": {"Success": 5, "Max-turns timeout": 1},
                "plain":  {"Success": 6, "Max-turns timeout": 0},
            }
            fm_path = Path(fx.dir.name) / "fm.json"
            fm_path.write_text(json.dumps(fm))
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = BSP.main([
                    "--out", str(fx.out),
                    "--b-compare", str(fx.b),
                    "--a-compare", str(fx.a),
                    "--failure-modes-json", str(fm_path),
                    "--no-stable-copy",
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(fx.out.exists())
        finally:
            fx.cleanup()


# ---------------------------------------------------------------------------
# Common helpers
# ---------------------------------------------------------------------------


class TestCommonHelpers(unittest.TestCase):
    def test_safe_load_json_returns_none_on_missing(self):
        self.assertIsNone(BSP._common.safe_load_json(Path("/nonexistent/x.json")))
        self.assertIsNone(BSP._common.safe_load_json(None))

    def test_safe_load_json_roundtrip(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write(json.dumps({"k": 1}))
            p = Path(f.name)
        try:
            self.assertEqual(BSP._common.safe_load_json(p), {"k": 1})
        finally:
            p.unlink()

    def test_git_head_returns_string(self):
        # Don't assert format; just that it's a non-empty string (or "unknown")
        head = BSP._common.git_head(REPO_ROOT)
        self.assertIsInstance(head, str)
        self.assertGreater(len(head), 0)

    def test_utc_now_iso_shape(self):
        s = BSP._common.utc_now_iso()
        # YYYYMMDDTHHMMSSZ -> 16 chars
        self.assertEqual(len(s), 16)
        self.assertTrue(s.endswith("Z"))
        self.assertIn("T", s)


# ---------------------------------------------------------------------------
# Subprocess invocation (catches packaging / import-path regressions)
# ---------------------------------------------------------------------------


class TestSubprocess(unittest.TestCase):
    def test_script_runs_via_subprocess(self):
        fx = _Fixture()
        try:
            r = subprocess.run(
                [sys.executable, str(SCRIPT),
                 "--out", str(fx.out),
                 "--b-compare", str(fx.b),
                 "--a-compare", str(fx.a),
                 "--no-stable-copy"],
                capture_output=True, text=True, timeout=120, env=child_env(),
            )
            self.assertEqual(r.returncode, 0, msg=f"stderr={r.stderr}")
            self.assertTrue(fx.out.exists())
            self.assertGreater(fx.out.stat().st_size, 5000)
        finally:
            fx.cleanup()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
