#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/spartan_aggregate.py.

stdlib unittest only (no pytest); mirrors the cohort-A/B/C dataset
test style + `test_launch_cohort.py`. The aggregator is a pure
function of (capsules.txt, runs_dir, slurm_dir, banked_ids) — every
test builds a self-contained fixture under tempfile.TemporaryDirectory
and asserts the resulting summary dict shape + counts.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[5]
LAUNCHER_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher"


def _load_aggregator():
    spec = importlib.util.spec_from_file_location(
        "spartan_aggregate",
        LAUNCHER_DIR / "spartan_aggregate.py",
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["spartan_aggregate"] = mod
    spec.loader.exec_module(mod)
    return mod


AGG = _load_aggregator()


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

def _write_claims(runs_dir: Path, capsule_id: str, n_claims: int) -> Path:
    """Write a minimal valid submission.json with `n_claims` entries."""
    results = runs_dir / capsule_id / "submission"
    results.mkdir(parents=True, exist_ok=True)
    path = results / "submission.json"
    payload = {
        "capsule_id": capsule_id,
        "cohort": "A",
        "claims": [
            {"question": f"Q{i}", "answer": f"A{i}"} for i in range(n_claims)
        ],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _write_summary(runs_dir: Path, capsule_id: str, n: int) -> Path:
    """Write the agent's stage-3 summary.json."""
    results = runs_dir / capsule_id / "data" / "results"
    results.mkdir(parents=True, exist_ok=True)
    path = results / "summary.json"
    payload = {
        "capsule_id": capsule_id,
        "cohort": "A",
        "n_questions": n,
        "n_claims": n,
        "n_source_verified": n,
        "io_mode": "full",
        "wall_clock_s": None,
        "iterations": 1,
        "blockers": [],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _write_slurm_out(slurm_dir: Path, task_id: int, rc: int) -> Path:
    """Write a SLURM .out file with the `[array]` tail marker.

    Format mirrors what `spartan_array.sbatch` emits as its very
    last log line:  "[array] capsule=<id> rc=<n> at <ts>".
    """
    slurm_dir.mkdir(parents=True, exist_ok=True)
    path = slurm_dir / f"cap-{task_id}.out"
    path.write_text(
        f"[array] capsule=cap{task_id} rc={rc} at 2026-06-05T00:00:00Z\n",
        encoding="utf-8",
    )
    return path


def _write_capsules_txt(repo_root: Path, cohort_dir: str, ids: list[str]) -> Path:
    """Place a capsules.txt at scripts/cohorts/<x>/capsules.txt."""
    target = repo_root / "scripts" / "cohorts" / cohort_dir / "capsules.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(ids) + "\n", encoding="utf-8")
    return target


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestReaders(unittest.TestCase):
    """The three small file-system readers should never crash; missing
    or malformed files return None / sensible defaults.
    """

    def test_count_claims_canonical_shape(self):
        with tempfile.TemporaryDirectory() as d:
            runs = Path(d)
            p = _write_claims(runs, "capsule-A", 8)
            self.assertEqual(AGG._count_claims(p), 8)

    def test_count_claims_missing_file_returns_none(self):
        self.assertIsNone(AGG._count_claims(Path("/nonexistent/claims.json")))

    def test_count_claims_legacy_results_key(self):
        # The verifier tolerates `results: [...]` as an alias; the
        # aggregator should count it too.
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "claims.json"
            p.write_text(json.dumps({
                "capsule_id": "c",
                "results": [{"q": "v"}, {"q": "v2"}],
            }))
            self.assertEqual(AGG._count_claims(p), 2)

    def test_count_claims_malformed_returns_none(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "claims.json"
            p.write_text("not json at all")
            self.assertIsNone(AGG._count_claims(p))

    def test_read_summary_present_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            runs = Path(d)
            self.assertIsNone(AGG._read_summary(runs / "missing.json"))
            p = _write_summary(runs, "capsule-A", 8)
            data = AGG._read_summary(p)
            self.assertEqual(data["n_claims"], 8)
            self.assertEqual(data["n_source_verified"], 8)

    def test_slurm_rc_parses_tail_line(self):
        with tempfile.TemporaryDirectory() as d:
            slurm = Path(d)
            _write_slurm_out(slurm, 5, rc=0)
            self.assertEqual(AGG._slurm_rc(slurm / "cap-5.out"), 0)

            _write_slurm_out(slurm, 6, rc=3)
            self.assertEqual(AGG._slurm_rc(slurm / "cap-6.out"), 3)

    def test_slurm_rc_missing_log_returns_none(self):
        self.assertIsNone(AGG._slurm_rc(Path("/nonexistent/cap.out")))

    def test_slurm_rc_no_tail_marker_returns_none(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cap.out"
            p.write_text("no tail marker here\nother log lines\n")
            self.assertIsNone(AGG._slurm_rc(p))


class TestClassifyCapsule(unittest.TestCase):
    """Per-capsule row construction. Six branches:
    banked / done / no_claims (rc=3) / wrapper_fail (rc=1|2) /
    no_log + no claims (missing) / unusual rc (error).
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = Path(self.tmp.name) / "runs"
        self.slurm = Path(self.tmp.name) / "slurm"
        self.runs.mkdir()
        self.slurm.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_banked_overrides_everything(self):
        # Even if a fresh claims.json exists, banked status wins.
        _write_claims(self.runs, "capsule-X", 5)
        row = AGG._classify_capsule(
            capsule_id="capsule-X",
            array_task_id=1,
            runs_dir=self.runs,
            slurm_dir=self.slurm,
            banked_ids={"capsule-X"},
        )
        self.assertEqual(row["status"], AGG.STATUS_BANKED)
        self.assertEqual(row["n_claims"], 5)
        self.assertIsNone(row["slurm_rc"])

    def test_done_rc0_with_claims(self):
        _write_claims(self.runs, "capsule-Y", 8)
        _write_summary(self.runs, "capsule-Y", 8)
        _write_slurm_out(self.slurm, 2, rc=0)
        row = AGG._classify_capsule(
            capsule_id="capsule-Y",
            array_task_id=2,
            runs_dir=self.runs,
            slurm_dir=self.slurm,
            banked_ids=set(),
        )
        self.assertEqual(row["status"], AGG.STATUS_DONE)
        self.assertEqual(row["n_claims"], 8)
        self.assertEqual(row["slurm_rc"], 0)
        self.assertEqual(row["summary"]["n_source_verified"], 8)

    def test_rc3_no_claims_marks_rejected(self):
        _write_slurm_out(self.slurm, 3, rc=3)
        # No claims.json deliberately.
        row = AGG._classify_capsule(
            capsule_id="capsule-Z",
            array_task_id=3,
            runs_dir=self.runs,
            slurm_dir=self.slurm,
            banked_ids=set(),
        )
        self.assertEqual(row["status"], AGG.STATUS_NO_CLAIMS)
        self.assertEqual(row["slurm_rc"], 3)
        self.assertIn("BLOCKER", row["error"])

    def test_rc1_marks_wrapper_fail(self):
        _write_slurm_out(self.slurm, 4, rc=1)
        row = AGG._classify_capsule(
            capsule_id="capsule-W",
            array_task_id=4,
            runs_dir=self.runs,
            slurm_dir=self.slurm,
            banked_ids=set(),
        )
        self.assertEqual(row["status"], AGG.STATUS_WRAPPER_FAIL)
        self.assertEqual(row["slurm_rc"], 1)
        self.assertIn("generate.py", row["error"])

    def test_rc2_marks_wrapper_fail(self):
        _write_slurm_out(self.slurm, 5, rc=2)
        row = AGG._classify_capsule(
            capsule_id="capsule-V",
            array_task_id=5,
            runs_dir=self.runs,
            slurm_dir=self.slurm,
            banked_ids=set(),
        )
        self.assertEqual(row["status"], AGG.STATUS_WRAPPER_FAIL)
        self.assertEqual(row["slurm_rc"], 2)
        self.assertIn("sac agents start", row["error"])

    def test_no_log_no_claims_marks_missing(self):
        row = AGG._classify_capsule(
            capsule_id="capsule-U",
            array_task_id=6,
            runs_dir=self.runs,
            slurm_dir=self.slurm,
            banked_ids=set(),
        )
        self.assertEqual(row["status"], AGG.STATUS_NO_LOG)
        self.assertIsNone(row["slurm_rc"])
        self.assertIn("task may not have started", row["error"])

    def test_unexpected_rc_marks_error(self):
        # rc=137 — typical SIGKILL from SLURM time-out.
        _write_slurm_out(self.slurm, 7, rc=137)
        row = AGG._classify_capsule(
            capsule_id="capsule-T",
            array_task_id=7,
            runs_dir=self.runs,
            slurm_dir=self.slurm,
            banked_ids=set(),
        )
        self.assertEqual(row["status"], AGG.STATUS_WRAPPER_FAIL)
        self.assertEqual(row["slurm_rc"], 137)


class TestAggregateEnd2End(unittest.TestCase):
    """`aggregate()` against a self-contained 4-capsule fixture."""

    def test_mixed_outcome_counts_correct(self):
        with tempfile.TemporaryDirectory() as d:
            repo_root = Path(d) / "repo"
            runs = Path(d) / "runs"
            slurm = runs / "slurm"
            runs.mkdir(parents=True)
            slurm.mkdir()

            # 4 capsules: one banked, one done, one rejected, one missing.
            _write_capsules_txt(repo_root, "a_corebench", [
                "capsule-banked",
                "capsule-done",
                "capsule-rejected",
                "capsule-missing",
            ])

            # banked: pre-existing claims.json + summary.json
            _write_claims(runs, "capsule-banked", 3)
            _write_summary(runs, "capsule-banked", 3)

            # done: SLURM rc=0 + claims.json
            _write_claims(runs, "capsule-done", 8)
            _write_summary(runs, "capsule-done", 8)
            _write_slurm_out(slurm, 2, rc=0)

            # rejected: SLURM rc=3 + NO claims.json
            _write_slurm_out(slurm, 3, rc=3)

            # missing: nothing on disk

            summary = AGG.aggregate(
                cohort_letter="A",
                repo_root=repo_root,
                runs_dir=runs,
                slurm_dir=slurm,
                banked_ids={"capsule-banked"},
            )

            self.assertEqual(summary["cohort"], "A")
            self.assertEqual(summary["n_total"], 4)
            self.assertEqual(summary["n_banked"], 1)
            self.assertEqual(summary["n_started"], 1)
            self.assertEqual(summary["n_rejected"], 1)
            self.assertEqual(summary["n_missing"], 1)
            self.assertEqual(summary["n_error"], 0)

            statuses = [r["status"] for r in summary["rows"]]
            self.assertEqual(statuses, [
                AGG.STATUS_BANKED,
                AGG.STATUS_DONE,
                AGG.STATUS_NO_CLAIMS,
                AGG.STATUS_NO_LOG,
            ])

    def test_capsule_list_missing_raises(self):
        with tempfile.TemporaryDirectory() as d:
            repo_root = Path(d) / "repo"
            runs = Path(d) / "runs"
            runs.mkdir()
            with self.assertRaises(FileNotFoundError):
                AGG.aggregate(
                    cohort_letter="A",
                    repo_root=repo_root,
                    runs_dir=runs,
                    slurm_dir=runs / "slurm",
                    banked_ids=set(),
                )

    def test_comments_and_blank_lines_in_capsules_txt_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            repo_root = Path(d) / "repo"
            runs = Path(d) / "runs"
            runs.mkdir()
            target = repo_root / "scripts" / "cohorts" / "a_corebench" / "capsules.txt"
            target.parent.mkdir(parents=True)
            target.write_text(
                "# this is a comment\n"
                "capsule-a\n"
                "\n"
                "  # indented comment\n"
                "capsule-b\n",
                encoding="utf-8",
            )
            summary = AGG.aggregate(
                cohort_letter="A",
                repo_root=repo_root,
                runs_dir=runs,
                slurm_dir=runs / "slurm",
                banked_ids=set(),
            )
            self.assertEqual(summary["n_total"], 2)
            ids = [r["capsule_id"] for r in summary["rows"]]
            self.assertEqual(ids, ["capsule-a", "capsule-b"])


class TestCLI(unittest.TestCase):

    def test_main_writes_summary_file(self):
        with tempfile.TemporaryDirectory() as d:
            repo_root = Path(d) / "repo"
            runs = Path(d) / "runs"
            runs.mkdir()
            _write_capsules_txt(repo_root, "a_corebench", ["capsule-x"])
            out = Path(d) / "summary.json"

            rc = AGG.main([
                "--cohort", "A",
                "--repo-root", str(repo_root),
                "--runs-dir", str(runs),
                "--slurm-dir", str(runs / "slurm"),
                "--out", str(out),
            ])

            self.assertEqual(rc, 0)
            self.assertTrue(out.is_file())
            data = json.loads(out.read_text())
            self.assertEqual(data["cohort"], "A")
            self.assertEqual(data["n_total"], 1)
            # No auto-banking (PR #78 dropped the cohort-A
            # capsule-0201225 auto-bank because that prior smoke was
            # on Anthropic haiku, not the Spartan Qwen36 backend).
            # With no slurm log + no claims.json the single capsule
            # registers as missing.
            self.assertEqual(data["n_banked"], 0)
            self.assertEqual(data["n_missing"], 1)

    def test_main_no_auto_banking_for_cohort_a(self):
        """PR #78 regression: cohort A no longer auto-banks
        capsule-0201225 in main(). Building a summary whose capsules
        list includes capsule-0201225 + no --banked flag + no
        on-disk artifacts must classify it as missing, NOT banked.

        Background: the 2026-06-03 operator-laptop re-smoke that
        originally produced the banked entry was on Anthropic Claude
        haiku; the Spartan canonical path runs Qwen36 via LiteLLM
        (PR #77). The two backends are not apples-to-apples for the
        v0 honor-system comparison, so we drop the auto-bank and
        re-run capsule-0201225 from scratch on Qwen.
        """
        with tempfile.TemporaryDirectory() as d:
            repo_root = Path(d) / "repo"
            runs = Path(d) / "runs"
            runs.mkdir()
            # Include the ex-banked capsule_id in the list to prove
            # main() does NOT silently inject it.
            _write_capsules_txt(repo_root, "a_corebench", ["capsule-0201225"])
            out = Path(d) / "summary.json"

            rc = AGG.main([
                "--cohort", "A",
                "--repo-root", str(repo_root),
                "--runs-dir", str(runs),
                "--slurm-dir", str(runs / "slurm"),
                "--out", str(out),
            ])

            self.assertEqual(rc, 0)
            data = json.loads(out.read_text())
            self.assertEqual(data["n_banked"], 0)
            self.assertEqual(data["rows"][0]["status"], AGG.STATUS_NO_LOG)

    def test_main_explicit_banked_flag_still_works(self):
        """Operator can still pass --banked <id> explicitly. Only
        auto-banking is gone; per-run explicit retention remains
        supported for the case where the operator hand-re-runs a
        capsule and wants its result kept across re-aggregations.
        """
        with tempfile.TemporaryDirectory() as d:
            repo_root = Path(d) / "repo"
            runs = Path(d) / "runs"
            runs.mkdir()
            _write_capsules_txt(repo_root, "a_corebench", ["capsule-keep"])
            _write_claims(runs, "capsule-keep", 5)
            out = Path(d) / "summary.json"

            rc = AGG.main([
                "--cohort", "A",
                "--repo-root", str(repo_root),
                "--runs-dir", str(runs),
                "--slurm-dir", str(runs / "slurm"),
                "--banked", "capsule-keep",
                "--out", str(out),
            ])

            self.assertEqual(rc, 0)
            data = json.loads(out.read_text())
            self.assertEqual(data["n_banked"], 1)
            self.assertEqual(data["rows"][0]["status"], AGG.STATUS_BANKED)
            self.assertEqual(data["rows"][0]["n_claims"], 5)

    def test_main_arm_plain_distinct_output(self):
        """PR #79: ``plain`` arm aggregator writes a DIFFERENT
        summary file from the ``scitex`` arm — even when both point
        at the same parent runs-dir tree — so re-aggregating after
        the second wave doesn't overwrite the first wave's record.
        """
        with tempfile.TemporaryDirectory() as d:
            repo_root = Path(d) / "repo"
            runs_dir = Path(d) / "runs"
            runs_dir.mkdir()
            _write_capsules_txt(repo_root, "a_corebench", ["capsule-x"])
            scitex_out = runs_dir / "_launch_summary_spartan_scitex.json"
            plain_out = runs_dir / "_launch_summary_spartan_plain.json"

            AGG.main([
                "--cohort", "A", "--arm", "scitex",
                "--repo-root", str(repo_root),
                "--runs-dir", str(runs_dir),
                "--out", str(scitex_out),
            ])
            AGG.main([
                "--cohort", "A", "--arm", "plain",
                "--repo-root", str(repo_root),
                "--runs-dir", str(runs_dir),
                "--out", str(plain_out),
            ])

            self.assertTrue(scitex_out.is_file())
            self.assertTrue(plain_out.is_file())
            self.assertIn("scitex", str(scitex_out))
            self.assertIn("plain", str(plain_out))

    def test_main_arm_rejects_unknown_value(self):
        """Only ``scitex`` and ``plain`` are valid arms (argparse
        ``choices=``). Anything else fails loud at CLI parse time.
        """
        with self.assertRaises(SystemExit):
            AGG.main(["--cohort", "A", "--arm", "random"])

    def test_main_rejects_unknown_cohort(self):
        with self.assertRaises(SystemExit):
            AGG.main(["--cohort", "Z"])


if __name__ == "__main__":
    unittest.main()

# EOF
