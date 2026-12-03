#!/opt/venv-agent/bin/python
"""Tests for scripts/calc_score.py (Cohort-B arm scorer).

stdlib + unittest only. No external fixtures.

Run:
    /opt/venv-agent/bin/python -m unittest tests.scripts.test_calc_score
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path


THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parents[2]
CALC_SCORE_PY = REPO_ROOT / "scripts" / "calc_score.py"
SHARED_SCORE_B_PY = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "verify" / "_score_b.py"


def _load_module(name: str, path: Path, extra_syspath: Path | None = None):
    if extra_syspath is not None and str(extra_syspath) not in sys.path:
        sys.path.insert(0, str(extra_syspath))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


CS = _load_module("calc_score_under_test", CALC_SCORE_PY)


# ---------------------------------------------------------------------------
# _normalize_bix_id
# ---------------------------------------------------------------------------

class TestNormalizeBixId(unittest.TestCase):
    def test_padded_to_unpadded(self):
        self.assertEqual(CS._normalize_bix_id("bix-01"), "bix-1")
        self.assertEqual(CS._normalize_bix_id("bix-09"), "bix-9")
        self.assertEqual(CS._normalize_bix_id("bix-007"), "bix-7")

    def test_unpadded_unchanged(self):
        self.assertEqual(CS._normalize_bix_id("bix-1"), "bix-1")
        self.assertEqual(CS._normalize_bix_id("bix-10"), "bix-10")
        self.assertEqual(CS._normalize_bix_id("bix-205"), "bix-205")

    def test_case_insensitive(self):
        self.assertEqual(CS._normalize_bix_id("BIX-03"), "bix-3")
        self.assertEqual(CS._normalize_bix_id("Bix-10"), "bix-10")

    def test_edge_cases(self):
        # Non-bix strings pass through stripped.
        self.assertEqual(CS._normalize_bix_id("foo-1"), "foo-1")
        self.assertEqual(CS._normalize_bix_id("  bix-01  "), "bix-1")
        self.assertEqual(CS._normalize_bix_id(""), "")


# ---------------------------------------------------------------------------
# Cohort A + C id normalizers (new in feat/calc-score-cohorts-a-c)
# ---------------------------------------------------------------------------

class TestNormalizeIds(unittest.TestCase):
    def test_capsule_a_identity(self):
        # CORE-Bench upstream uses fixed-width 7-digit ids; on-disk dirs
        # match exactly. There is no leading-zero trap to undo.
        self.assertEqual(CS._normalize_capsule_a_id("capsule-7038571"),
                         "capsule-7038571")
        self.assertEqual(CS._normalize_capsule_a_id("  capsule-7038571  "),
                         "capsule-7038571")
        # Case is normalised lower so set-intersection with on-disk
        # dirnames is robust.
        self.assertEqual(CS._normalize_capsule_a_id("Capsule-7038571"),
                         "capsule-7038571")
        # Non-capsule strings pass through stripped (no surprise mangling).
        self.assertEqual(CS._normalize_capsule_a_id("foo-bar"), "foo-bar")

    def test_problem_id_strips_leading_zero(self):
        # Analogous to bix-NN -> bix-N.
        self.assertEqual(CS._normalize_problem_id("problem-01"), "problem-1")
        self.assertEqual(CS._normalize_problem_id("problem-1"), "problem-1")
        self.assertEqual(CS._normalize_problem_id("problem-10"), "problem-10")
        self.assertEqual(CS._normalize_problem_id("problem-09"), "problem-9")

    def test_problem_id_case_insensitive(self):
        self.assertEqual(CS._normalize_problem_id("PROBLEM-03"), "problem-3")
        self.assertEqual(CS._normalize_problem_id("Problem-10"), "problem-10")

    def test_problem_id_edge_cases(self):
        # Non-problem strings pass through stripped.
        self.assertEqual(CS._normalize_problem_id("bix-1"), "bix-1")
        self.assertEqual(CS._normalize_problem_id("  problem-01  "), "problem-1")
        self.assertEqual(CS._normalize_problem_id(""), "")


# ---------------------------------------------------------------------------
# _score_b_str
# ---------------------------------------------------------------------------

class TestScoreBStr(unittest.TestCase):
    def test_exact_match(self):
        self.assertTrue(CS._score_b_str("ResNet-50", "ResNet-50"))

    def test_case_insensitive(self):
        self.assertTrue(CS._score_b_str("ResNet-50", "resnet-50"))
        self.assertTrue(CS._score_b_str("YES", "yes"))

    def test_strip_whitespace(self):
        self.assertTrue(CS._score_b_str(" 19159 ", "19159"))

    def test_thousands_separator(self):
        self.assertTrue(CS._score_b_str("19,159", "19159"))
        self.assertTrue(CS._score_b_str("19159", "19,159"))

    def test_trailing_zero_float(self):
        self.assertTrue(CS._score_b_str("0.05", "0.0500"))
        self.assertTrue(CS._score_b_str("0.0500", "0.05"))

    def test_mismatch(self):
        self.assertFalse(CS._score_b_str("19159", "19160"))
        self.assertFalse(CS._score_b_str("foo", "bar"))

    def test_none_expected(self):
        self.assertFalse(CS._score_b_str(None, "anything"))

    def test_none_reported(self):
        # None reported is allowed to fall through string comparison; it'll
        # become "None" string and fail to match (unless expected == "None").
        self.assertFalse(CS._score_b_str("19159", None))


# ---------------------------------------------------------------------------
# Parity with shared _score_b.py
# ---------------------------------------------------------------------------

class TestParity(unittest.TestCase):
    """Confirm _score_b_str matches the shared verifier on diverse inputs."""

    @classmethod
    def setUpClass(cls):
        # The shared module imports siblings (_claims, _constants, ...) by
        # bare name, so insert its dir on sys.path first.
        cls.shared_dir = SHARED_SCORE_B_PY.parent
        cls.shared = _load_module(
            "shared_score_b_under_test",
            SHARED_SCORE_B_PY,
            extra_syspath=cls.shared_dir,
        )

    def test_identical_on_corpus(self):
        cases = [
            ("ResNet-50", "ResNet-50"),
            ("ResNet-50", "resnet-50"),
            ("19159", "19,159"),
            ("19,159", "19159"),
            ("0.05", "0.0500"),
            ("0.0002", "2E-4"),
            ("1.9E-05", "0.000019"),
            ("yes", "YES"),
            ("foo", "bar"),
            (None, "x"),
            ("1.5242", "1.5242"),
        ]
        for ex, rep in cases:
            with self.subTest(expected=ex, reported=rep):
                self.assertEqual(
                    CS._score_b_str(ex, rep),
                    self.shared._score_b_str(ex, rep),
                    f"parity drift on ({ex!r}, {rep!r})",
                )


# ---------------------------------------------------------------------------
# _find_claim_answer
# ---------------------------------------------------------------------------

class TestFindClaimAnswer(unittest.TestCase):
    def test_match_question_id(self):
        claims = [{"question_id": "bix-3-q1", "answer": "42"}]
        self.assertEqual(CS._find_claim_answer(claims, "bix-3-q1"), "42")

    def test_match_question_alias(self):
        claims = [{"question": "bix-3-q1", "answer": "42"}]
        self.assertEqual(CS._find_claim_answer(claims, "bix-3-q1"), "42")

    def test_case_insensitive(self):
        claims = [{"question_id": "BIX-3-Q1", "answer": "42"}]
        self.assertEqual(CS._find_claim_answer(claims, "bix-3-q1"), "42")

    def test_missing_returns_none(self):
        claims = [{"question_id": "bix-3-q1", "answer": "42"}]
        self.assertIsNone(CS._find_claim_answer(claims, "bix-3-q2"))

    def test_empty_inputs(self):
        self.assertIsNone(CS._find_claim_answer([], "bix-3-q1"))
        self.assertIsNone(CS._find_claim_answer([{"question_id": "x", "answer": "y"}], ""))


# ---------------------------------------------------------------------------
# End-to-end on tmpdir fixture
# ---------------------------------------------------------------------------

class TestEndToEnd(unittest.TestCase):
    """Two fake capsules, two arms, hand-crafted oracle + claims.json."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs_root = self.root / "runs"
        self.oracle_dir = self.root / "oracles" / "cohort_b_bixbench"
        self.oracle_dir.mkdir(parents=True)
        self.oracle_path = self.oracle_dir / "BixBench.jsonl"

        # Oracle: bix-3 has 2 str_verifier questions; bix-10 has 1 str + 1 range.
        records = [
            {"short_id": "bix-3", "question_id": "bix-3-q1",
             "ideal": "19159", "eval_mode": "str_verifier"},
            {"short_id": "bix-3", "question_id": "bix-3-q2",
             "ideal": "ResNet-50", "eval_mode": "str_verifier"},
            {"short_id": "bix-10", "question_id": "bix-10-q1",
             "ideal": "0.05", "eval_mode": "str_verifier"},
            {"short_id": "bix-10", "question_id": "bix-10-q2",
             "ideal": "(0,1)", "eval_mode": "range_verifier"},
        ]
        with self.oracle_path.open("w") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")

        # Arm "scitex": dirs are zero-padded; scitex gets 3/3 str_verifier right.
        self._write_claims("scitex", "bix-03", [
            {"question_id": "bix-3-q1", "answer": "19,159"},
            {"question_id": "bix-3-q2", "answer": "resnet-50"},
        ])
        self._write_claims("scitex", "bix-10", [
            {"question_id": "bix-10-q1", "answer": "0.0500"},
            {"question_id": "bix-10-q2", "answer": "0.5"},
        ])

        # Arm "plain": gets 1/3 right (bix-3-q1 only).
        self._write_claims("plain", "bix-03", [
            {"question_id": "bix-3-q1", "answer": "19159"},
            {"question_id": "bix-3-q2", "answer": "VGG-16"},
        ])
        self._write_claims("plain", "bix-10", [
            {"question_id": "bix-10-q1", "answer": "0.10"},
        ])

    def tearDown(self):
        self.tmp.cleanup()

    def _write_claims(self, arm: str, dirname: str, claims: list[dict]) -> None:
        p = self.runs_root / arm / dirname / "submission" / "submission.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w") as f:
            json.dump({"task_id": dirname, "claims": claims}, f)

    def test_resolve_capsules_auto_discover(self):
        oracle = CS._load_oracle(self.oracle_path)
        by_sid = CS._oracle_questions_by_short_id(oracle, ["str_verifier"])
        caps = CS.resolve_capsules(self.runs_root, ["scitex", "plain"], None, by_sid)
        self.assertEqual(caps, ["bix-3", "bix-10"])

    def test_score_arm_scitex(self):
        oracle = CS._load_oracle(self.oracle_path)
        by_sid = CS._oracle_questions_by_short_id(oracle, ["str_verifier"])
        report = CS.score_arm(self.runs_root, "scitex", ["bix-3", "bix-10"], by_sid)
        # 3 str_verifier questions total: bix-3 (2) + bix-10 (1). All pass.
        self.assertEqual(report["n_questions"], 3)
        self.assertEqual(report["n_pass"], 3)
        self.assertEqual(report["n_fail"], 0)
        self.assertAlmostEqual(report["accuracy"], 1.0)

    def test_score_arm_plain(self):
        oracle = CS._load_oracle(self.oracle_path)
        by_sid = CS._oracle_questions_by_short_id(oracle, ["str_verifier"])
        report = CS.score_arm(self.runs_root, "plain", ["bix-3", "bix-10"], by_sid)
        # 3 str_verifier questions; plain gets bix-3-q1 only.
        self.assertEqual(report["n_questions"], 3)
        self.assertEqual(report["n_pass"], 1)
        self.assertEqual(report["n_fail"], 2)
        self.assertAlmostEqual(report["accuracy"], 1 / 3, places=4)

    def test_arm_claims_path_resolution(self):
        # On-disk dir is "bix-03"; resolver must find it from canonical "bix-3".
        p = CS._arm_claims_path(self.runs_root, "scitex", "bix-3")
        self.assertIsNotNone(p)
        self.assertTrue(p.is_file())
        # Canonical "bix-10" resolves to directory "bix-10" directly.
        p2 = CS._arm_claims_path(self.runs_root, "scitex", "bix-10")
        self.assertIsNotNone(p2)

    def test_cli_end_to_end_writes_report(self):
        out_path = self.root / "_arm_compare.json"
        rc = CS.run([
            "--cohort", "B",
            "--runs-root", str(self.runs_root),
            "--arms", "scitex", "plain",
            "--oracle", str(self.oracle_path),
            "--eval-modes", "str_verifier",
            "--out", str(out_path),
        ])
        self.assertEqual(rc, 0)
        self.assertTrue(out_path.is_file())
        with out_path.open() as f:
            payload = json.load(f)
        self.assertEqual(payload["cohort"], "B")
        self.assertEqual(payload["arms"], ["scitex", "plain"])
        self.assertEqual(payload["eval_modes"], ["str_verifier"])
        self.assertEqual(sorted(payload["capsules"]), sorted(["bix-3", "bix-10"]))
        self.assertEqual(payload["per_arm"]["scitex"]["n_pass"], 3)
        self.assertEqual(payload["per_arm"]["plain"]["n_pass"], 1)

    def test_question_text_fallback_matches_claims_keyed_by_text(self):
        """Regression: bix-8-shaped claims store full question text in the
        ``question`` field rather than the canonical ``bix-N-qK`` id. Without
        the qtext fallback in score_arm, all such matches return None and the
        capsule under-counts as 0/N. Mirrors _shared/verify/_score_b.py.
        """
        oracle_dir = self.root / "qtext_oracle" / "cohort_b_bixbench"
        oracle_dir.mkdir(parents=True)
        oracle_path = oracle_dir / "BixBench.jsonl"
        records = [
            {"short_id": "bix-8", "question_id": "bix-8-q3",
             "question": "What is the ratio of hypermethylated to hypomethylated genes among all differentially methylated genes in the dataset?",
             "ideal": "1.33", "eval_mode": "str_verifier"},
            {"short_id": "bix-8", "question_id": "bix-8-q6",
             "question": "How many genes show significant hypermethylation in bladder cancer samples?",
             "ideal": "680", "eval_mode": "str_verifier"},
        ]
        with oracle_path.open("w") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")

        # Claims file with the bix-8 shape: `question` field is the FULL TEXT,
        # no `question_id` / `id` / `key` alias.
        runs = self.root / "qtext_runs"
        cj = runs / "scitex" / "bix-08" / "submission" / "submission.json"
        cj.parent.mkdir(parents=True, exist_ok=True)
        with cj.open("w") as f:
            json.dump({"task_id": "bix-08", "claims": [
                {"question": "What is the ratio of hypermethylated to hypomethylated genes among all differentially methylated genes in the dataset?",
                 "answer": "1.33"},
                {"question": "How many genes show significant hypermethylation in bladder cancer samples?",
                 "answer": "680"},
            ]}, f)

        oracle = CS._load_oracle(oracle_path)
        by_sid = CS._oracle_questions_by_short_id(oracle, ["str_verifier"])
        report = CS.score_arm(runs, "scitex", ["bix-8"], by_sid)
        # WITHOUT the fallback, n_pass would be 0; WITH the fallback, 2.
        self.assertEqual(report["n_questions"], 2)
        self.assertEqual(report["n_pass"], 2)
        self.assertEqual(report["n_fail"], 0)
        # Per-question slot must carry the resolved `got` so the lead can
        # eyeball PASS provenance.
        gots = [pq["got"] for pq in report["per_capsule"][0]["per_question"]]
        self.assertEqual(sorted(gots), ["1.33", "680"])

    def test_question_text_fallback_does_not_mask_genuine_misses(self):
        """Regression: the qtext fallback must NOT turn genuine misses into
        passes. If oracle has a qtext-only claim whose answer disagrees with
        ideal, score_arm still reports n_fail=1 (not n_pass=1).
        """
        oracle_dir = self.root / "qtext_miss_oracle" / "cohort_b_bixbench"
        oracle_dir.mkdir(parents=True)
        oracle_path = oracle_dir / "BixBench.jsonl"
        rec = {"short_id": "bix-99", "question_id": "bix-99-q1",
               "question": "What is the answer to life, the universe, and everything?",
               "ideal": "42", "eval_mode": "str_verifier"}
        with oracle_path.open("w") as f:
            f.write(json.dumps(rec) + "\n")

        runs = self.root / "qtext_miss_runs"
        cj = runs / "scitex" / "bix-99" / "submission" / "submission.json"
        cj.parent.mkdir(parents=True, exist_ok=True)
        with cj.open("w") as f:
            json.dump({"task_id": "bix-99", "claims": [
                {"question": "What is the answer to life, the universe, and everything?",
                 "answer": "43"},  # wrong
            ]}, f)

        oracle = CS._load_oracle(oracle_path)
        by_sid = CS._oracle_questions_by_short_id(oracle, ["str_verifier"])
        report = CS.score_arm(runs, "scitex", ["bix-99"], by_sid)
        self.assertEqual(report["n_questions"], 1)
        self.assertEqual(report["n_pass"], 0)
        self.assertEqual(report["n_fail"], 1)
        # `got` must reflect what we actually retrieved (so the lead sees the
        # diff is real, not a lookup miss).
        self.assertEqual(report["per_capsule"][0]["per_question"][0]["got"], "43")

    def test_render_console_report_smoke(self):
        oracle = CS._load_oracle(self.oracle_path)
        by_sid = CS._oracle_questions_by_short_id(oracle, ["str_verifier"])
        caps = CS.resolve_capsules(self.runs_root, ["scitex", "plain"], None, by_sid)
        per_arm = {a: CS.score_arm(self.runs_root, a, caps, by_sid) for a in ("scitex", "plain")}
        text = CS.render_console_report("B", ["str_verifier"], ["scitex", "plain"], caps, per_arm)
        self.assertIn("COHORT B", text)
        self.assertIn("SCITEX", text)
        self.assertIn("PLAIN", text)
        self.assertIn("TOTAL", text)
        self.assertIn("bix-3", text)
        self.assertIn("bix-10", text)


# ---------------------------------------------------------------------------
# Cohort A end-to-end (delegates to _shared/verify/_score_a)
# ---------------------------------------------------------------------------

class TestScoreCohortAEndToEnd(unittest.TestCase):
    """One fake CORE-Bench capsule with a numeric + a string question; the
    arm's claims.json hits both → assert n_pass=2.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs_root = self.root / "runs"
        self.oracle_dir = self.root / "oracles" / "cohort_a_corebench"
        (self.oracle_dir / "dataset").mkdir(parents=True)

        # Oracle: 1 capsule, 3 reproduced runs, 1 numeric + 1 string question.
        # Numeric values are clustered tightly so the 95% PI accepts an
        # answer near the mean.
        oracle = [{
            "capsule_id": "capsule-7038571",
            "results": [
                {"What is the AUC?": 0.937, "What model was used?": "CTGCN-C"},
                {"What is the AUC?": 0.938, "What model was used?": "CTGCN-C"},
                {"What is the AUC?": 0.939, "What model was used?": "CTGCN-C"},
            ],
        }]
        with (self.oracle_dir / "core_train.json").open("w") as f:
            json.dump(oracle, f)

        # Arm "scitex": claims include both questions with answers that match.
        cj = self.runs_root / "scitex" / "capsule-7038571" / "submission" / "submission.json"
        cj.parent.mkdir(parents=True, exist_ok=True)
        with cj.open("w") as f:
            json.dump({"capsule_id": "capsule-7038571", "claims": [
                {"question": "What is the AUC?", "answer": 0.938},
                {"question": "What model was used?", "answer": "ctgcn-c"},
            ]}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def test_score_cohort_a_end_to_end(self):
        # Load oracle via the same path the CLI takes.
        from _calc_score._common import load_shared_verify_module
        score_a_mod = load_shared_verify_module("_score_a")
        oracle = score_a_mod._load_cohort_a_oracle(self.oracle_dir)

        caps = CS.resolve_capsules_a(self.runs_root, ["scitex"], None, oracle)
        self.assertEqual(caps, ["capsule-7038571"])

        report = CS.score_arm_a(
            self.runs_root, "scitex", caps, oracle,
            ["numeric", "string_equality"],
        )
        self.assertEqual(report["n_questions"], 2)
        self.assertEqual(report["n_pass"], 2)
        self.assertEqual(report["n_fail"], 0)
        self.assertEqual(report["n_pending"], 0)

    def test_run_cohort_a_via_cli(self):
        # Smoke through the run() entrypoint (with --oracle override pointing
        # at the tmpdir, no auto-discover so we exercise resolve_capsules_a).
        out_path = self.root / "_arm_compare_a.json"
        rc = CS.run([
            "--cohort", "A",
            "--runs-root", str(self.runs_root),
            "--arms", "scitex",
            "--oracle", str(self.oracle_dir),
            "--out", str(out_path),
        ])
        self.assertEqual(rc, 0)
        self.assertTrue(out_path.is_file())
        with out_path.open() as f:
            payload = json.load(f)
        self.assertEqual(payload["cohort"], "A")
        self.assertEqual(payload["per_arm"]["scitex"]["n_pass"], 2)


# ---------------------------------------------------------------------------
# Cohort A modern for_solver layout (capsule-001 dir -> real oracle id)
# ---------------------------------------------------------------------------

class TestScoreCohortAModernForSolver(unittest.TestCase):
    """The 2026 for_solver layout renames capsule dirs to a per-arm running
    index (``capsule-001``) that is unrelated to the real CORE-Bench id the
    oracle is keyed by (``capsule-0201225``). The scorer must resolve the
    real id — from ``for_solver/index.jsonl`` (primary) or the submission
    task_ids (fallback) — and join to the oracle by that real id.
    """

    REAL_ID = "capsule-0201225"
    TASK_ID = "corebench/capsule-0201225__hard__q0"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs_root = self.root / "runs"
        self.oracle_dir = self.root / "oracles" / "cohort_a_corebench"
        (self.oracle_dir / "dataset").mkdir(parents=True)

        # Oracle keyed by the REAL CORE-Bench id; result question key is the
        # full task id the submission carries.
        oracle = [{
            "capsule_id": self.REAL_ID,
            "results": [
                {self.TASK_ID: 0.997},
                {self.TASK_ID: 0.998},
                {self.TASK_ID: 0.999},
            ],
        }]
        with (self.oracle_dir / "core_train.json").open("w") as f:
            json.dump(oracle, f)

        # Arm dir is named capsule-001, NOT the real id. Submission is the
        # modern array shape carrying the real id inside each task_id.
        cj = (self.runs_root / "cohort_a_scitex" / "capsule-001"
              / "submission" / "submission.json")
        cj.parent.mkdir(parents=True, exist_ok=True)
        with cj.open("w") as f:
            json.dump([{"task_id": self.TASK_ID, "answer": 0.998}], f)

    def tearDown(self):
        self.tmp.cleanup()

    def _score(self, capsule_index):
        from _calc_score._common import load_shared_verify_module
        score_a_mod = load_shared_verify_module("_score_a")
        oracle = score_a_mod._load_cohort_a_oracle(self.oracle_dir)
        caps = CS.resolve_capsules_a(
            self.runs_root, ["cohort_a_scitex"], None, oracle,
            capsule_index=capsule_index)
        report = CS.score_arm_a(
            self.runs_root, "cohort_a_scitex", caps, oracle,
            ["numeric"], capsule_index=capsule_index)
        return caps, report

    def test_helper_parses_real_id_from_submission(self):
        from _calc_score._cohort_a import real_capsule_id_from_submission
        sub = (self.runs_root / "cohort_a_scitex" / "capsule-001"
               / "submission" / "submission.json")
        self.assertEqual(real_capsule_id_from_submission(sub), self.REAL_ID)

    def test_submission_is_primary(self):
        # The submission task_id is PRIMARY: even when the CURRENT
        # index.jsonl maps this dir to a DIFFERENT (re-staged) native, the
        # frozen submission native wins. Guards the positional-instability
        # of index.jsonl's capsule-NNN slots.
        index = {"capsule-001": "capsule-9999999"}
        caps, report = self._score(index)
        self.assertEqual(caps, [self.REAL_ID])
        self.assertEqual(report["n_questions"], 1)
        self.assertEqual(report["n_pass"], 1)
        self.assertEqual(report["n_fail"], 0)
        # The report row is keyed by the REAL id (join key), not the dir.
        self.assertEqual(report["per_capsule"][0]["capsule"], self.REAL_ID)

    def test_resolves_via_submission_no_index(self):
        # No index.jsonl -> parse the submission task_id (still primary).
        caps, report = self._score({})
        self.assertEqual(caps, [self.REAL_ID])
        self.assertEqual(report["n_pass"], 1)

    def test_index_is_fallback_when_submission_unparseable(self):
        # Submission present but carries no parseable task_id -> fall back
        # to index.jsonl[dir] for the native id.
        cj = (self.runs_root / "cohort_a_scitex" / "capsule-001"
              / "submission" / "submission.json")
        with cj.open("w") as f:
            json.dump([{"answer": 0.998}], f)  # no task_id
        caps, report = self._score({"capsule-001": self.REAL_ID})
        self.assertEqual(caps, [self.REAL_ID])

    def test_load_capsule_index_reads_jsonl(self):
        from _calc_score._cohort_a import load_capsule_index
        idx_path = self.oracle_dir / "for_solver" / "index.jsonl"
        idx_path.parent.mkdir(parents=True, exist_ok=True)
        with idx_path.open("w") as f:
            f.write(json.dumps({"dir": "capsule-001",
                                "native_id": self.REAL_ID}) + "\n")
            f.write(json.dumps({"dir": "capsule-002",
                                "native_id": "capsule-0220918"}) + "\n")
        idx = load_capsule_index(self.oracle_dir)
        self.assertEqual(idx["capsule-001"], self.REAL_ID)
        self.assertEqual(idx["capsule-002"], "capsule-0220918")


# ---------------------------------------------------------------------------
# Cohort A modern scitex-dataset oracle (answers.jsonl JSONL format)
# ---------------------------------------------------------------------------

class TestScoreCohortAAnswersJsonl(unittest.TestCase):
    """The modern scitex-dataset oracle ships as ``eval/answers.jsonl`` (one
    JSON object per line, keyed by ``meta.capsule_id`` / ``task_id``). The
    loader must parse it into the same internal record shape and score a
    submission whose task_ids match — proving CORRECT / WRONG / ABSTAIN.
    """

    CID = "capsule-7038571"
    NUM_VALUE = 0.9375660604380387
    Q0 = "corebench/capsule-7038571__hard__q0"   # numeric -> CORRECT
    Q1 = "corebench/capsule-7038571__hard__q1"   # string  -> WRONG
    Q2 = "corebench/capsule-7038571__hard__q2"   # numeric -> ABSTAIN

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs_root = self.root / "runs"
        self.oracle_dir = self.root / "oracles" / "cohort_a_corebench"
        (self.oracle_dir / "eval").mkdir(parents=True)

        lines = [
            {"answer": {"value": self.NUM_VALUE},
             "meta": {"capsule_id": self.CID, "difficulty": "hard"},
             "task_id": self.Q0},
            {"answer": {"value": "CTGCN-C"},
             "meta": {"capsule_id": self.CID, "difficulty": "hard"},
             "task_id": self.Q1},
            {"answer": {"value": 0.5},
             "meta": {"capsule_id": self.CID, "difficulty": "hard"},
             "task_id": self.Q2},
        ]
        with (self.oracle_dir / "eval" / "answers.jsonl").open("w") as f:
            for obj in lines:
                f.write(json.dumps(obj) + "\n")

        # Modern for_solver run dir (capsule-001) with matching task_ids.
        cj = (self.runs_root / "cohort_a_scitex" / "capsule-001"
              / "submission" / "submission.json")
        cj.parent.mkdir(parents=True, exist_ok=True)
        with cj.open("w") as f:
            json.dump([
                {"task_id": self.Q0, "answer": self.NUM_VALUE},   # exact -> PASS
                {"task_id": self.Q1, "answer": "not-the-model"},  # -> FAIL
                {"task_id": self.Q2, "answer": None,
                 "reason": "agent abstained: insufficient evidence"},  # PENDING
            ], f)

    def tearDown(self):
        self.tmp.cleanup()

    def test_loader_parses_jsonl_shape(self):
        from _calc_score._common import load_shared_verify_module
        score_a_mod = load_shared_verify_module("_score_a")
        oracle = score_a_mod._load_cohort_a_oracle(self.oracle_dir)
        self.assertIn(self.CID, oracle)
        rec = oracle[self.CID]
        self.assertEqual(rec["capsule_id"], self.CID)
        # One entry per JSONL row (lossless pooling, a19f243): repeated rows
        # sharing one task_id pool downstream instead of last-wins overwrite.
        pooled = {}
        for entry in rec["results"]:
            pooled.update(entry)
        self.assertEqual(len(rec["results"]), 3)
        self.assertEqual(pooled[self.Q0], self.NUM_VALUE)
        self.assertEqual(pooled[self.Q1], "CTGCN-C")

    def test_scores_correct_wrong_abstain(self):
        from _calc_score._common import load_shared_verify_module
        score_a_mod = load_shared_verify_module("_score_a")
        oracle = score_a_mod._load_cohort_a_oracle(self.oracle_dir)
        caps = CS.resolve_capsules_a(
            self.runs_root, ["cohort_a_scitex"], None, oracle)
        self.assertEqual(caps, [self.CID])
        report = CS.score_arm_a(
            self.runs_root, "cohort_a_scitex", caps, oracle,
            ["numeric", "string_equality"])
        self.assertEqual(report["n_pass"], 1)
        self.assertEqual(report["n_fail"], 1)
        self.assertEqual(report["n_pending"], 1)

    def test_run_cli_with_jsonl_oracle_file(self):
        # --oracle may point directly at the answers.jsonl file.
        out_path = self.root / "_arm_compare_a.json"
        rc = CS.run([
            "--cohort", "A",
            "--runs-root", str(self.runs_root),
            "--arms", "cohort_a_scitex",
            "--oracle", str(self.oracle_dir / "eval" / "answers.jsonl"),
            "--out", str(out_path),
        ])
        self.assertEqual(rc, 0)
        with out_path.open() as f:
            payload = json.load(f)
        self.assertEqual(payload["capsules"], [self.CID])
        arm = payload["per_arm"]["cohort_a_scitex"]
        self.assertEqual(arm["n_pass"], 1)
        self.assertEqual(arm["n_fail"], 1)


# ---------------------------------------------------------------------------
# Cohort C end-to-end (delegates to _shared/verify/_score_c)
# ---------------------------------------------------------------------------

class TestScoreCohortCEndToEnd(unittest.TestCase):
    """One fake problem-01 with one rubric row; claim present → n_pending=1.

    Cohort C scoring is rubric-only; the LLM-scorer is not wired yet, so
    a claim that matches the rubric still goes to PENDING. This test
    pins that behaviour.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs_root = self.root / "runs"
        self.oracle_dir = self.root / "oracles" / "cohort_c_biomysterybench"
        self.oracle_dir.mkdir(parents=True)

        # Oracle CSV: one rubric row.
        oracle_csv = self.oracle_dir / "problems.csv"
        with oracle_csv.open("w", newline="") as f:
            f.write("id,question,answer_rubric,allowed_domains,human_solvable\n")
            f.write('hb020,"What organism does this crystal structure belong to?",'
                    '"Score 1.0 if answer is Homo sapiens, else 0.0",,True\n')

        # Arm "scitex": claim file with the agent's answer to problem-01.
        cj = self.runs_root / "scitex" / "problem-01" / "submission" / "submission.json"
        cj.parent.mkdir(parents=True, exist_ok=True)
        with cj.open("w") as f:
            json.dump({"capsule_id": "problem-01", "claims": [
                {"id": "problem-01", "answer": "Homo sapiens"},
            ]}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def test_score_cohort_c_end_to_end(self):
        from _calc_score._cohort_c import load_cohort_c_oracle_map
        oracle = load_cohort_c_oracle_map(self.oracle_dir)

        caps = CS.resolve_capsules_c(self.runs_root, ["scitex"], None, oracle)
        self.assertEqual(caps, ["problem-1"])

        report = CS.score_arm_c(self.runs_root, "scitex", caps, oracle)
        # LLM-scorer isn't wired → all rubric matches go to PENDING.
        self.assertEqual(report["n_questions"], 1)
        self.assertEqual(report["n_pass"], 0)
        self.assertEqual(report["n_fail"], 0)
        self.assertEqual(report["n_pending"], 1)
        # Per-question record carries the rubric + agent answer so the
        # follow-up LLM-scorer can backfill in place.
        pq = report["per_capsule"][0]["per_question"][0]
        self.assertEqual(pq["status"], "PENDING")
        self.assertEqual(pq["got"], "Homo sapiens")
        self.assertIn("Homo sapiens", str(pq["expected"]))

    def test_run_cohort_c_via_cli(self):
        out_path = self.root / "_arm_compare_c.json"
        rc = CS.run([
            "--cohort", "C",
            "--runs-root", str(self.runs_root),
            "--arms", "scitex",
            "--oracle", str(self.oracle_dir),
            "--out", str(out_path),
        ])
        self.assertEqual(rc, 0)
        self.assertTrue(out_path.is_file())
        with out_path.open() as f:
            payload = json.load(f)
        self.assertEqual(payload["cohort"], "C")
        self.assertEqual(payload["per_arm"]["scitex"]["n_pending"], 1)
        self.assertEqual(payload["per_arm"]["scitex"]["n_pass"], 0)


# ---------------------------------------------------------------------------
# Empty-runs-root smoke (every cohort must exit 0 with a clean report)
# ---------------------------------------------------------------------------

class TestEmptyRunsRootSmoke(unittest.TestCase):
    """Each --cohort must exit 0 on an empty runs root without crashing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        # Empty runs root (exists, no subdirs).
        self.runs_root = self.root / "runs"
        self.runs_root.mkdir()
        # B-oracle: empty BixBench.jsonl (so _load_oracle returns []).
        self.b_oracle = self.root / "BixBench.jsonl"
        self.b_oracle.write_text("")
        # A-oracle: an empty dataset/ dir is fine — _load_cohort_a_oracle
        # returns {} when no core_train/test.json is found.
        self.a_dir = self.root / "oracles_a"
        (self.a_dir / "dataset").mkdir(parents=True)
        # C-oracle: empty problems.csv yields zero ordinal-keyed entries.
        self.c_dir = self.root / "oracles_c"
        self.c_dir.mkdir()
        (self.c_dir / "problems.csv").write_text(
            "id,question,answer_rubric,allowed_domains,human_solvable\n"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_cohort_a_empty(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = CS.run([
                "--cohort", "A",
                "--runs-root", str(self.runs_root),
                "--arms", "scitex",
                "--oracle", str(self.a_dir),
                "--auto-discover",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("COHORT A", buf.getvalue())
        self.assertIn("no capsules found", buf.getvalue())

    def test_cohort_b_empty(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = CS.run([
                "--cohort", "B",
                "--runs-root", str(self.runs_root),
                "--arms", "scitex",
                "--oracle", str(self.b_oracle),
                "--auto-discover",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("COHORT B", buf.getvalue())
        self.assertIn("no capsules found", buf.getvalue())

    def test_cohort_c_empty(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = CS.run([
                "--cohort", "C",
                "--runs-root", str(self.runs_root),
                "--arms", "scitex",
                "--oracle", str(self.c_dir),
                "--auto-discover",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("COHORT C", buf.getvalue())
        self.assertIn("no capsules found", buf.getvalue())


# ---------------------------------------------------------------------------
# 3-way breakdown + precision / recall / F1 (new in this PR)
# ---------------------------------------------------------------------------

class TestThreeWayMetrics(unittest.TestCase):
    """3-way breakdown: ANSWERED-CORRECT / ANSWERED-WRONG / NOT-ANSWERED.

    The plain ``correct / total`` accuracy unfairly penalises agents
    that abstain (no evidence → no claim) compared to agents that
    hallucinate a plausible-looking answer. The 3-way metrics separate
    these so the operator sees precision (of the answers the agent
    committed to) and recall (coverage of the oracle) independently.
    """

    def test_all_correct(self):
        per_q = [
            {"passed": True, "got": "x"},
            {"passed": True, "got": "y"},
            {"passed": True, "got": "z"},
        ]
        m = CS.compute_3way(per_q)
        self.assertEqual(m["n_total"], 3)
        self.assertEqual(m["n_correct"], 3)
        self.assertEqual(m["n_wrong"], 0)
        self.assertEqual(m["n_abstain"], 0)
        self.assertAlmostEqual(m["precision"], 1.0)
        self.assertAlmostEqual(m["recall"], 1.0)
        self.assertAlmostEqual(m["f1"], 1.0)

    def test_all_wrong(self):
        per_q = [
            {"passed": False, "got": "a"},
            {"passed": False, "got": "b"},
            {"passed": False, "got": "c"},
        ]
        m = CS.compute_3way(per_q)
        self.assertEqual(m["n_total"], 3)
        self.assertEqual(m["n_correct"], 0)
        self.assertEqual(m["n_wrong"], 3)
        self.assertEqual(m["n_abstain"], 0)
        self.assertEqual(m["precision"], 0.0)
        self.assertEqual(m["recall"], 0.0)
        # P=0, R=0 -> F1 is None (undefined harmonic mean).
        self.assertIsNone(m["f1"])

    def test_all_abstain(self):
        per_q = [
            {"passed": False, "got": None},
            {"passed": False, "got": ""},
            {"passed": False, "got": "   "},
        ]
        m = CS.compute_3way(per_q)
        self.assertEqual(m["n_total"], 3)
        self.assertEqual(m["n_correct"], 0)
        self.assertEqual(m["n_wrong"], 0)
        self.assertEqual(m["n_abstain"], 3)
        # Precision undefined when nothing was answered.
        self.assertIsNone(m["precision"])
        self.assertEqual(m["recall"], 0.0)
        self.assertIsNone(m["f1"])

    def test_mixed_3_correct_1_wrong_2_abstain(self):
        per_q = [
            {"passed": True, "got": "x"},
            {"passed": True, "got": "y"},
            {"passed": True, "got": "z"},
            {"passed": False, "got": "wrong"},
            {"passed": False, "got": None},
            {"passed": False, "got": ""},
        ]
        m = CS.compute_3way(per_q)
        self.assertEqual(m["n_total"], 6)
        self.assertEqual(m["n_correct"], 3)
        self.assertEqual(m["n_wrong"], 1)
        self.assertEqual(m["n_abstain"], 2)
        self.assertAlmostEqual(m["precision"], 0.75)   # 3 / (3+1)
        self.assertAlmostEqual(m["recall"], 0.5)        # 3 / 6
        self.assertAlmostEqual(m["f1"], 0.6)            # 2*0.75*0.5/(0.75+0.5)

    def test_cohort_c_pending_only_treated_as_abstain(self):
        # Cohort-C rubric rows the LLM-verifier hasn't decided yet have
        # status=PENDING. They must count as abstain (neither right nor
        # wrong) so the agent isn't penalised for the unfinished scorer.
        per_q = [
            {"status": "PENDING", "got": "Homo sapiens"},
            {"status": "PENDING", "got": "E. coli"},
            {"status": "PENDING", "got": "Mus musculus"},
        ]
        m = CS.compute_3way(per_q)
        self.assertEqual(m["n_total"], 3)
        self.assertEqual(m["n_correct"], 0)
        self.assertEqual(m["n_wrong"], 0)
        self.assertEqual(m["n_abstain"], 3)
        self.assertIsNone(m["precision"])
        self.assertEqual(m["recall"], 0.0)
        self.assertIsNone(m["f1"])

    def test_cohort_a_status_pass_fail_malformed(self):
        # Cohort-A shape uses `status` rather than `passed`. PASS/FAIL
        # map directly; MALFORMED maps to abstain.
        per_q = [
            {"status": "PASS", "got": 0.95},
            {"status": "PASS", "got": "CTGCN-C"},
            {"status": "FAIL", "got": 0.42},
            {"status": "MALFORMED", "got": None,
             "note": "claims.json missing"},
        ]
        m = CS.compute_3way(per_q)
        self.assertEqual(m["n_total"], 4)
        self.assertEqual(m["n_correct"], 2)
        self.assertEqual(m["n_wrong"], 1)
        self.assertEqual(m["n_abstain"], 1)
        self.assertAlmostEqual(m["precision"], 2 / 3)
        self.assertAlmostEqual(m["recall"], 2 / 4)
        # F1 = 2 * (2/3) * 0.5 / ((2/3) + 0.5) = (2/3) / (7/6) = 4/7
        self.assertAlmostEqual(m["f1"], 4 / 7)

    def test_empty_per_question(self):
        m = CS.compute_3way([])
        self.assertEqual(m["n_total"], 0)
        self.assertEqual(m["n_correct"], 0)
        self.assertEqual(m["n_wrong"], 0)
        self.assertEqual(m["n_abstain"], 0)
        self.assertIsNone(m["precision"])
        self.assertEqual(m["recall"], 0.0)
        self.assertIsNone(m["f1"])

    def test_status_fail_with_blank_got_is_abstain_not_wrong(self):
        # A verifier-FAIL whose `got` is blank means the agent never
        # actually committed an answer. Don't double-count it as a
        # fabrication.
        per_q = [
            {"status": "FAIL", "got": None},
            {"status": "FAIL", "got": ""},
            {"status": "FAIL", "got": "  "},
            {"status": "FAIL", "got": "actual wrong answer"},
        ]
        m = CS.compute_3way(per_q)
        self.assertEqual(m["n_total"], 4)
        self.assertEqual(m["n_correct"], 0)
        self.assertEqual(m["n_wrong"], 1)
        self.assertEqual(m["n_abstain"], 3)

    def test_classify_outcome_edge_cases(self):
        # Non-dict entry classifies as abstain (defensive).
        self.assertEqual(CS.classify_outcome("not a dict"), "abstain")
        self.assertEqual(CS.classify_outcome(None), "abstain")
        # Unknown status string classifies as abstain.
        self.assertEqual(
            CS.classify_outcome({"status": "WEIRD", "got": "x"}),
            "abstain",
        )
        # Numeric / list / dict / bool answers are NOT blank.
        self.assertEqual(
            CS.classify_outcome({"passed": False, "got": 0}),
            "wrong",
        )
        self.assertEqual(
            CS.classify_outcome({"passed": False, "got": []}),
            "wrong",
        )
        self.assertEqual(
            CS.classify_outcome({"passed": False, "got": False}),
            "wrong",
        )

    def test_render_metrics_table_smoke(self):
        per_arm = {
            "scitex": {"metrics": CS.compute_3way([
                {"passed": True, "got": "x"},
                {"passed": True, "got": "y"},
                {"passed": False, "got": None},
            ])},
            "plain": {"metrics": CS.compute_3way([
                {"passed": True, "got": "x"},
                {"passed": False, "got": "wrong"},
                {"passed": False, "got": "alsowrong"},
            ])},
        }
        text = CS.render_metrics_table(per_arm)
        self.assertIn("HEADLINE METRICS", text)
        self.assertIn("scitex", text)
        self.assertIn("plain", text)
        self.assertIn("CORRECT", text)
        self.assertIn("WRONG", text)
        self.assertIn("ABSTAIN", text)
        # scitex's precision = 2/2 = 100.0%; plain's = 1/3 = 33.3%.
        self.assertIn("100.0%", text)
        self.assertIn("33.3%", text)


# ---------------------------------------------------------------------------
# Cohort-B end-to-end regression: metrics block + claims-missing abstain
# ---------------------------------------------------------------------------

class TestMetricsEndToEndCohortB(unittest.TestCase):
    """Re-use the cohort-B fixture shape; assert ``metrics`` block now
    appears in the per-arm dict + claims.json-missing counts as abstain.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs_root = self.root / "runs"
        self.oracle_dir = self.root / "oracles" / "cohort_b_bixbench"
        self.oracle_dir.mkdir(parents=True)
        self.oracle_path = self.oracle_dir / "BixBench.jsonl"

        # Oracle: bix-3 has 2 questions, bix-10 has 1 question (str_verifier).
        records = [
            {"short_id": "bix-3", "question_id": "bix-3-q1",
             "ideal": "19159", "eval_mode": "str_verifier"},
            {"short_id": "bix-3", "question_id": "bix-3-q2",
             "ideal": "ResNet-50", "eval_mode": "str_verifier"},
            {"short_id": "bix-10", "question_id": "bix-10-q1",
             "ideal": "0.05", "eval_mode": "str_verifier"},
        ]
        with self.oracle_path.open("w") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")

        # scitex: 2 correct (bix-3-q1 right, bix-3-q2 right) + 1 abstain
        # (bix-10 claims.json missing → MALFORMED → abstain).
        cj1 = self.runs_root / "scitex" / "bix-03" / "submission" / "submission.json"
        cj1.parent.mkdir(parents=True, exist_ok=True)
        with cj1.open("w") as f:
            json.dump({"task_id": "bix-03", "claims": [
                {"question_id": "bix-3-q1", "answer": "19,159"},
                {"question_id": "bix-3-q2", "answer": "resnet-50"},
            ]}, f)
        # bix-10 has no claims.json under scitex.

        # plain: 1 correct + 1 wrong + 1 wrong (no abstain — committed
        # to every question, just wrong twice).
        cj2 = self.runs_root / "plain" / "bix-03" / "submission" / "submission.json"
        cj2.parent.mkdir(parents=True, exist_ok=True)
        with cj2.open("w") as f:
            json.dump({"task_id": "bix-03", "claims": [
                {"question_id": "bix-3-q1", "answer": "19159"},
                {"question_id": "bix-3-q2", "answer": "VGG-16"},
            ]}, f)
        cj3 = self.runs_root / "plain" / "bix-10" / "submission" / "submission.json"
        cj3.parent.mkdir(parents=True, exist_ok=True)
        with cj3.open("w") as f:
            json.dump({"task_id": "bix-10", "claims": [
                {"question_id": "bix-10-q1", "answer": "0.10"},
            ]}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cli_emits_metrics_block_and_classifies_missing_as_abstain(self):
        out_path = self.root / "_arm_compare.json"
        rc = CS.run([
            "--cohort", "B",
            "--runs-root", str(self.runs_root),
            "--arms", "scitex", "plain",
            "--oracle", str(self.oracle_path),
            "--eval-modes", "str_verifier",
            "--abstain-policy", "union",
            "--out", str(out_path),
        ])
        self.assertEqual(rc, 0)
        with out_path.open() as f:
            payload = json.load(f)

        # Union policy: both arms appear with bix-3 + bix-10 in capsules.
        self.assertEqual(sorted(payload["capsules"]), sorted(["bix-3", "bix-10"]))
        self.assertEqual(payload["abstain_policy"], "union")

        # scitex metrics: 2 correct (both bix-3 qs), 0 wrong, 1 abstain
        # (bix-10-q1, claims.json missing).
        m_s = payload["per_arm"]["scitex"]["metrics"]
        self.assertEqual(m_s["n_total"], 3)
        self.assertEqual(m_s["n_correct"], 2)
        self.assertEqual(m_s["n_wrong"], 0)
        self.assertEqual(m_s["n_abstain"], 1)
        self.assertAlmostEqual(m_s["precision"], 1.0)
        self.assertAlmostEqual(m_s["recall"], 2 / 3)

        # plain metrics: 1 correct (bix-3-q1), 2 wrong (bix-3-q2,
        # bix-10-q1), 0 abstain.
        m_p = payload["per_arm"]["plain"]["metrics"]
        self.assertEqual(m_p["n_total"], 3)
        self.assertEqual(m_p["n_correct"], 1)
        self.assertEqual(m_p["n_wrong"], 2)
        self.assertEqual(m_p["n_abstain"], 0)
        self.assertAlmostEqual(m_p["precision"], 1 / 3)
        self.assertAlmostEqual(m_p["recall"], 1 / 3)

    def test_intersection_policy_excludes_missing_capsules(self):
        # With intersection policy, bix-10 is excluded from scitex (it has
        # no claims.json there) so the capsule set is just {bix-3}.
        out_path = self.root / "_arm_compare_intersection.json"
        rc = CS.run([
            "--cohort", "B",
            "--runs-root", str(self.runs_root),
            "--arms", "scitex", "plain",
            "--oracle", str(self.oracle_path),
            "--eval-modes", "str_verifier",
            "--abstain-policy", "intersection",
            "--out", str(out_path),
        ])
        self.assertEqual(rc, 0)
        with out_path.open() as f:
            payload = json.load(f)
        self.assertEqual(payload["capsules"], ["bix-3"])
        # scitex: 2 correct out of 2; plain: 1 correct + 1 wrong of 2.
        self.assertEqual(payload["per_arm"]["scitex"]["metrics"]["n_total"], 2)
        self.assertEqual(payload["per_arm"]["plain"]["metrics"]["n_total"], 2)


if __name__ == "__main__":
    unittest.main()
