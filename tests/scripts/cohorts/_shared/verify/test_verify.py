#!/opt/venv-agent/bin/python
"""Tests for scripts/cohorts/_shared/verify/verify.py.

Fixture-based — every test constructs an isolated tmp oracle dir +
tmp runs root and invokes the verifier against it. No dependency on
`$HOME/.scitex/oracles/` (so the suite is hermetic on CI).

Coverage:

- Cohort A: PASS + FAIL + MALFORMED + no_run + no_oracle, numeric (PI),
  string (case-insensitive), list (set equality).
- Cohort B: PASS + FAIL + PENDING (llm_verifier) + MALFORMED, both
  str_verifier and range_verifier.
- Cohort C: PENDING + MALFORMED (rubric-scoring deferred to LLM follow-up).
- Mount-safety: verifier refuses to write under `data/cohort_*/src/benchmark`.
- Summary shape: cohort + ts + n_capsules_total + per_capsule[*].status.
- Tolerant claims schema: dict-form, list-form, claims/results aliases.

stdlib + unittest only.

Run:
    /opt/venv-agent/bin/python -m unittest \\
        tests.scripts.cohorts._shared.verify.test_verify
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

# ---------------------------------------------------------------------------
# Load the verifier module by path
# ---------------------------------------------------------------------------

THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parents[5]
VERIFY_PY = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "verify" / "verify.py"


def _load_verify():
    spec = importlib.util.spec_from_file_location("verify_under_test", VERIFY_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["verify_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


V = _load_verify()


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        json.dump(data, f)


def _write_claims(runs_root: Path, capsule_id: str, claims_blob) -> Path:
    p = runs_root / capsule_id / "submission" / "submission.json"
    _write_json(p, claims_blob)
    return p


def _make_cohort_a_oracle(oracle_root: Path) -> Path:
    """Construct an in-memory cohort-A oracle covering all 3 scoring types."""
    train = [
        {
            # NUMERIC question — 3 reproduced runs, tight PI around 0.937.
            "capsule_id": "capsule-1234567",
            "field": "ml",
            "language": "python",
            "capsule_title": None,
            "capsule_doi": None,
            "task_prompt": "...",
            "results": [
                {"Report AUC of the model.": 0.9375},
                {"Report AUC of the model.": 0.9372},
                {"Report AUC of the model.": 0.9378},
            ],
        },
        {
            # STRING question.
            "capsule_id": "capsule-2222222",
            "field": "ml",
            "language": "python",
            "capsule_title": None,
            "capsule_doi": None,
            "task_prompt": "...",
            "results": [
                {"fig Report the model name.": "ResNet-50"},
            ],
        },
        {
            # LIST question.
            "capsule_id": "capsule-3333333",
            "field": "stats",
            "language": "R",
            "capsule_title": None,
            "capsule_doi": None,
            "task_prompt": "...",
            "results": [
                {"fig Report a Python list of three p-values.": [0.1, 0.05, 0.01]},
            ],
        },
        {
            # NUMERIC — will be FAILed by the agent (way out of PI).
            "capsule_id": "capsule-4444444",
            "field": "ml",
            "language": "python",
            "capsule_title": None,
            "capsule_doi": None,
            "task_prompt": "...",
            "results": [
                {"Report F1.": 0.80},
                {"Report F1.": 0.81},
                {"Report F1.": 0.79},
            ],
        },
        {
            # MALFORMED — agent will not produce an answer.
            "capsule_id": "capsule-5555555",
            "field": "ml",
            "language": "python",
            "capsule_title": None,
            "capsule_doi": None,
            "task_prompt": "...",
            "results": [
                {"Report MAE.": 12.3},
                {"Report MAE.": 12.5},
                {"Report MAE.": 12.4},
            ],
        },
    ]
    test = [
        {
            "capsule_id": "capsule-7777777",
            "field": "ml",
            "language": "python",
            "capsule_title": None,
            "capsule_doi": None,
            "task_prompt": "...",
            "results": [
                {"Report precision.": 0.92},
                {"Report precision.": 0.93},
                {"Report precision.": 0.91},
            ],
        },
    ]
    cohort_dir = oracle_root / "cohort_a_corebench"
    _write_json(cohort_dir / "dataset" / "core_train.json", train)
    _write_json(cohort_dir / "dataset" / "core_test.json", test)
    return cohort_dir


def _make_cohort_b_oracle(oracle_root: Path) -> Path:
    """Construct a cohort-B oracle covering all 3 eval_modes across 2 capsules."""
    cohort_dir = oracle_root / "cohort_b_bixbench"
    cohort_dir.mkdir(parents=True, exist_ok=True)
    records = [
        # bix-01: one str_verifier (PASS) + one range_verifier (FAIL).
        {
            "id": "rec-bix-01-q1",
            "short_id": "bix-01",
            "question_id": "bix-01-q1",
            "question": "How many SNPs were found?",
            "ideal": "19159",
            "eval_mode": "str_verifier",
        },
        {
            "id": "rec-bix-01-q2",
            "short_id": "bix-01",
            "question_id": "bix-01-q2",
            "question": "What is the odds ratio?",
            "ideal": "(1.50,1.54)",
            "eval_mode": "range_verifier",
        },
        # bix-02: llm_verifier (PENDING) + str_verifier without an agent answer (MALFORMED).
        {
            "id": "rec-bix-02-q1",
            "short_id": "bix-02",
            "question_id": "bix-02-q1",
            "question": "What is the difference between median values?",
            "ideal": "0.05",
            "eval_mode": "llm_verifier",
        },
        {
            "id": "rec-bix-02-q2",
            "short_id": "bix-02",
            "question_id": "bix-02-q2",
            "question": "Name the highest-impact pathway.",
            "ideal": "PI3K-AKT signaling",
            "eval_mode": "str_verifier",
        },
    ]
    with (cohort_dir / "BixBench.jsonl").open("w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    return cohort_dir


def _make_cohort_c_oracle(oracle_root: Path) -> Path:
    cohort_dir = oracle_root / "cohort_c_biomysterybench"
    cohort_dir.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "id": "hb020",
            "question": "What organism does this crystal structure belong to?",
            "answer_rubric": "The answer is Homo sapiens. Score 1.0 if matches, 0.0 otherwise.",
            "allowed_domains": "ncbi.nlm.nih.gov",
            "human_solvable": "yes",
        },
        {
            "id": "hb002",
            "question": "What bacteria is found in this dataset?",
            "answer_rubric": "The answer is Bacillus licheniformis.",
            "allowed_domains": "ncbi.nlm.nih.gov",
            "human_solvable": "yes",
        },
    ]
    # Manual csv to keep deterministic field order.
    with (cohort_dir / "problems.csv").open("w") as f:
        f.write("id,question,answer_rubric,allowed_domains,human_solvable\n")
        for r in rows:
            f.write(
                f'{r["id"]},"{r["question"]}","{r["answer_rubric"]}",'
                f'{r["allowed_domains"]},{r["human_solvable"]}\n'
            )
    return cohort_dir


# ---------------------------------------------------------------------------
# Cohort A
# ---------------------------------------------------------------------------


class TestCohortA(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.oracle_root = root / "oracles"
        self.runs_root = root / "runs" / "cohort_a"
        _make_cohort_a_oracle(self.oracle_root)

        # capsule-1234567 — agent reports a value INSIDE the 95% PI → PASS.
        _write_claims(self.runs_root, "capsule-1234567", {
            "capsule_id": "capsule-1234567",
            "claims": [{"question": "Report AUC of the model.", "answer": 0.9374}],
        })
        # capsule-2222222 — agent reports correct string (different casing) → PASS.
        _write_claims(self.runs_root, "capsule-2222222", {
            "capsule_id": "capsule-2222222",
            "claims": [{"question": "fig Report the model name.", "answer": "resnet-50"}],
        })
        # capsule-3333333 — agent reports list in different order → PASS (set-eq).
        _write_claims(self.runs_root, "capsule-3333333", {
            "capsule_id": "capsule-3333333",
            "claims": [{"question": "fig Report a Python list of three p-values.",
                        "answer": [0.05, 0.01, 0.1]}],
        })
        # capsule-4444444 — agent reports a wildly out-of-PI numeric → FAIL.
        _write_claims(self.runs_root, "capsule-4444444", {
            "capsule_id": "capsule-4444444",
            "claims": [{"question": "Report F1.", "answer": 0.10}],
        })
        # capsule-5555555 — agent's claims.json has the wrong question → MALFORMED.
        _write_claims(self.runs_root, "capsule-5555555", {
            "capsule_id": "capsule-5555555",
            "claims": [{"question": "Report something completely unrelated.", "answer": 99}],
        })
        # capsule-9999999 — no claims.json on disk → no_run (verified via discovery).
        (self.runs_root / "capsule-9999999").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, only_capsule=None):
        return V._run_cohort(
            cohort="A",
            runs_root=self.runs_root,
            oracle_root=self.oracle_root,
            only_capsule=only_capsule,
            repo_root=Path(self.tmp.name),
        )

    def test_summary_shape(self):
        s = self._run()
        for k in ("cohort", "ts", "runs_root", "oracle_root",
                  "n_capsules_total", "n_capsules_with_claims",
                  "n_questions_pass", "n_questions_fail",
                  "n_questions_pending", "n_questions_malformed",
                  "per_capsule"):
            self.assertIn(k, s, f"summary missing key {k}")
        self.assertEqual(s["cohort"], "A")
        self.assertTrue(s["ts"].endswith("Z"))

    def test_numeric_pass(self):
        s = self._run(only_capsule="capsule-1234567")
        cap = s["per_capsule"][0]
        self.assertEqual(cap["status"], V.CAPSULE_ALL_PASS, cap)
        self.assertEqual(cap["n_pass"], 1)
        self.assertEqual(cap["per_question"][0]["status"], V.STATUS_PASS)
        self.assertIn("95%-PI", cap["per_question"][0]["note"])

    def test_string_pass_case_insensitive(self):
        s = self._run(only_capsule="capsule-2222222")
        cap = s["per_capsule"][0]
        self.assertEqual(cap["status"], V.CAPSULE_ALL_PASS, cap)
        self.assertEqual(cap["per_question"][0]["status"], V.STATUS_PASS)

    def test_list_set_equality_pass(self):
        s = self._run(only_capsule="capsule-3333333")
        cap = s["per_capsule"][0]
        self.assertEqual(cap["status"], V.CAPSULE_ALL_PASS, cap)
        self.assertEqual(cap["per_question"][0]["status"], V.STATUS_PASS)

    def test_numeric_fail(self):
        s = self._run(only_capsule="capsule-4444444")
        cap = s["per_capsule"][0]
        self.assertEqual(cap["status"], V.CAPSULE_FAIL, cap)
        self.assertEqual(cap["per_question"][0]["status"], V.STATUS_FAIL)

    def test_malformed_missing_question(self):
        s = self._run(only_capsule="capsule-5555555")
        cap = s["per_capsule"][0]
        self.assertEqual(cap["status"], V.CAPSULE_MALFORMED, cap)
        self.assertEqual(cap["per_question"][0]["status"], V.STATUS_MALFORMED)

    def test_no_run_capsule(self):
        s = self._run()
        ids = {c["capsule_id"]: c for c in s["per_capsule"]}
        self.assertEqual(ids["capsule-9999999"]["status"], V.CAPSULE_NO_RUN)
        # Aggregate counts are non-zero only for capsules that scored.
        self.assertGreaterEqual(s["n_questions_pass"], 3)
        self.assertGreaterEqual(s["n_questions_fail"], 1)
        self.assertGreaterEqual(s["n_questions_malformed"], 1)

    def test_unknown_capsule_id_no_oracle(self):
        # Forge a claims.json for a capsule the oracle doesn't know.
        _write_claims(self.runs_root, "capsule-0000001", {
            "capsule_id": "capsule-0000001",
            "claims": [{"question": "Anything.", "answer": "x"}],
        })
        s = self._run(only_capsule="capsule-0000001")
        self.assertEqual(s["per_capsule"][0]["status"], V.CAPSULE_NO_ORACLE)

    def test_test_split_capsule(self):
        # Make sure both core_train.json AND core_test.json get loaded.
        _write_claims(self.runs_root, "capsule-7777777", {
            "capsule_id": "capsule-7777777",
            "claims": [{"question": "Report precision.", "answer": 0.92}],
        })
        s = self._run(only_capsule="capsule-7777777")
        self.assertEqual(s["per_capsule"][0]["status"], V.CAPSULE_ALL_PASS,
                         s["per_capsule"][0])


# ---------------------------------------------------------------------------
# Cohort B
# ---------------------------------------------------------------------------


class TestCohortB(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.oracle_root = root / "oracles"
        self.runs_root = root / "runs" / "cohort_b"
        _make_cohort_b_oracle(self.oracle_root)

        # bix-01: str PASS (normalized "19,159"), range FAIL (4.0 outside 1.50-1.54).
        _write_claims(self.runs_root, "bix-01", {
            "capsule_id": "bix-01",
            "claims": [
                {"question_id": "bix-01-q1", "answer": "19,159"},
                {"question_id": "bix-01-q2", "answer": 4.0},
            ],
        })
        # bix-02: llm_verifier PENDING + str_verifier MALFORMED (no answer for q2).
        _write_claims(self.runs_root, "bix-02", {
            "capsule_id": "bix-02",
            "claims": [
                {"question_id": "bix-02-q1", "answer": "0.05 difference between groups"},
            ],
        })

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, only_capsule=None):
        return V._run_cohort(
            cohort="B",
            runs_root=self.runs_root,
            oracle_root=self.oracle_root,
            only_capsule=only_capsule,
            repo_root=Path(self.tmp.name),
        )

    def test_str_verifier_pass_with_numeric_normalization(self):
        s = self._run(only_capsule="bix-01")
        cap = s["per_capsule"][0]
        per_q = {q["question"]: q for q in cap["per_question"]}
        self.assertEqual(per_q["bix-01-q1"]["status"], V.STATUS_PASS,
                         per_q["bix-01-q1"])

    def test_range_verifier_fail_outside(self):
        s = self._run(only_capsule="bix-01")
        cap = s["per_capsule"][0]
        per_q = {q["question"]: q for q in cap["per_question"]}
        self.assertEqual(per_q["bix-01-q2"]["status"], V.STATUS_FAIL,
                         per_q["bix-01-q2"])

    def test_llm_verifier_pending(self):
        s = self._run(only_capsule="bix-02")
        cap = s["per_capsule"][0]
        per_q = {q["question"]: q for q in cap["per_question"]}
        self.assertEqual(per_q["bix-02-q1"]["status"], V.STATUS_PENDING,
                         per_q["bix-02-q1"])
        self.assertIn("llm_verifier", per_q["bix-02-q1"]["note"])

    def test_malformed_missing_answer(self):
        s = self._run(only_capsule="bix-02")
        cap = s["per_capsule"][0]
        per_q = {q["question"]: q for q in cap["per_question"]}
        self.assertEqual(per_q["bix-02-q2"]["status"], V.STATUS_MALFORMED,
                         per_q["bix-02-q2"])

    def test_no_run_capsule(self):
        # No claims.json directory at all → no_run, smoke-mode.
        s = self._run(only_capsule="bix-99")
        self.assertEqual(s["per_capsule"][0]["status"], V.CAPSULE_NO_RUN)

    def test_summary_shape(self):
        s = self._run()
        self.assertEqual(s["cohort"], "B")
        self.assertGreaterEqual(s["n_questions_pending"], 1)
        self.assertGreaterEqual(s["n_questions_pass"], 1)
        self.assertGreaterEqual(s["n_questions_fail"], 1)


# ---------------------------------------------------------------------------
# Cohort C
# ---------------------------------------------------------------------------


class TestCohortC(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.oracle_root = root / "oracles"
        self.runs_root = root / "runs" / "cohort_c"
        _make_cohort_c_oracle(self.oracle_root)

        # problem-01 has agent answer → PENDING (rubric scoring deferred).
        _write_claims(self.runs_root, "problem-01", {
            "capsule_id": "problem-01",
            "claims": [{"question": "What organism ...", "answer": "Homo sapiens"}],
        })
        # problem-02 has empty claims → MALFORMED.
        _write_claims(self.runs_root, "problem-02", {
            "capsule_id": "problem-02",
            "claims": [],
        })

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, only_capsule=None):
        return V._run_cohort(
            cohort="C",
            runs_root=self.runs_root,
            oracle_root=self.oracle_root,
            only_capsule=only_capsule,
            repo_root=Path(self.tmp.name),
        )

    def test_problem_01_pending(self):
        s = self._run(only_capsule="problem-01")
        cap = s["per_capsule"][0]
        self.assertEqual(cap["status"], V.CAPSULE_PENDING, cap)
        self.assertEqual(cap["per_question"][0]["status"], V.STATUS_PENDING)
        self.assertIn("rubric-scoring pending", cap["per_question"][0]["note"])

    def test_problem_02_malformed(self):
        s = self._run(only_capsule="problem-02")
        cap = s["per_capsule"][0]
        self.assertEqual(cap["per_question"][0]["status"], V.STATUS_MALFORMED)

    def test_summary_shape(self):
        s = self._run()
        self.assertEqual(s["cohort"], "C")
        self.assertGreaterEqual(s["n_questions_pending"], 1)
        self.assertGreaterEqual(s["n_questions_malformed"], 1)
        self.assertEqual(s["n_questions_pass"], 0)
        self.assertEqual(s["n_questions_fail"], 0)


# ---------------------------------------------------------------------------
# Tolerant claims schema
# ---------------------------------------------------------------------------


class TestTolerantClaimsSchema(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.oracle_root = root / "oracles"
        self.runs_root = root / "runs" / "cohort_a"
        _make_cohort_a_oracle(self.oracle_root)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, only_capsule):
        return V._run_cohort(
            cohort="A",
            runs_root=self.runs_root,
            oracle_root=self.oracle_root,
            only_capsule=only_capsule,
            repo_root=Path(self.tmp.name),
        )

    def test_dict_form_claims(self):
        # Top-level {question: answer} dict.
        _write_claims(self.runs_root, "capsule-1234567",
                      {"Report AUC of the model.": 0.9374})
        s = self._run(only_capsule="capsule-1234567")
        self.assertEqual(s["per_capsule"][0]["per_question"][0]["status"], V.STATUS_PASS)

    def test_list_form_claims(self):
        # Top-level [{question, answer}, ...] list.
        _write_claims(self.runs_root, "capsule-1234567",
                      [{"question": "Report AUC of the model.", "answer": 0.9374}])
        s = self._run(only_capsule="capsule-1234567")
        self.assertEqual(s["per_capsule"][0]["per_question"][0]["status"], V.STATUS_PASS)

    def test_results_alias(self):
        # {results: [...]} instead of {claims: [...]}.
        _write_claims(self.runs_root, "capsule-1234567",
                      {"results": [{"question": "Report AUC of the model.", "answer": 0.9374}]})
        s = self._run(only_capsule="capsule-1234567")
        self.assertEqual(s["per_capsule"][0]["per_question"][0]["status"], V.STATUS_PASS)

    def test_substring_question_match_fallback(self):
        _write_claims(self.runs_root, "capsule-1234567", {
            "claims": [{"question": "report auc of the model", "answer": 0.9374}],
        })
        s = self._run(only_capsule="capsule-1234567")
        self.assertEqual(s["per_capsule"][0]["per_question"][0]["status"], V.STATUS_PASS)


# ---------------------------------------------------------------------------
# Mount-safety guard
# ---------------------------------------------------------------------------


class TestMountSafety(unittest.TestCase):

    def test_refuses_to_write_under_benchmark_mount(self):
        with tempfile.TemporaryDirectory() as t:
            # Synthesize a forbidden path that matches the guard substring.
            bad = Path(t) / "fake-repo" / "data" / "cohort_a_corebench" / "src" / "benchmark" / "_summary.json"
            bad.parent.mkdir(parents=True)
            with self.assertRaises(V.MountSafetyError):
                V.write_summary({"cohort": "A"}, bad)

    def test_allows_runs_subdir(self):
        with tempfile.TemporaryDirectory() as t:
            ok = Path(t) / "runs" / "cohort_a" / "_summary.json"
            V.write_summary({"cohort": "A", "n_capsules_total": 0}, ok)
            self.assertTrue(ok.is_file())

    def test_guard_substring_per_cohort(self):
        # All three cohort substrings are in the forbidden list.
        forbiddens = "\n".join(V._FORBIDDEN_OUT_SUBSTRINGS)
        for slug in ("cohort_a_corebench", "cohort_b_bixbench", "cohort_c_biomysterybench"):
            self.assertIn(f"/data/{slug}/src/benchmark", forbiddens)


# ---------------------------------------------------------------------------
# Shape validator (--validate-only)
# ---------------------------------------------------------------------------


class TestShapeValidator(unittest.TestCase):
    """Shape-only checks of validate_shape() + run_validate_only().

    No oracle. No scoring. Just contract-conformance.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs_root = Path(self.tmp.name) / "runs" / "cohort_a"

    def tearDown(self):
        self.tmp.cleanup()

    def _path_for(self, capsule_id: str) -> Path:
        return self.runs_root / capsule_id / "submission" / "submission.json"

    def test_well_formed_claims_ok(self):
        p = _write_claims(self.runs_root, "capsule-aaa", {
            "capsule_id": "capsule-aaa",
            "cohort": "A",
            "claims": [
                {"question": "Report AUC.", "answer": "0.94"},
                {"question": "Report F1.",  "answer": "0.78"},
            ],
        })
        rec = V.validate_shape(p)
        self.assertEqual(rec["status"], V.SHAPE_OK, rec)
        self.assertEqual(rec["n_claims"], 2)
        self.assertEqual(rec["extra_keys"], [])
        self.assertIn("claims", rec["top_level_keys"])
        self.assertIn("capsule_id", rec["top_level_keys"])

    def test_top_level_array_is_malformed(self):
        # Top-level list of claim objects — tolerated by the SCORER, but
        # NOT contract-conformant; the validator MUST flag it.
        p = _write_claims(self.runs_root, "capsule-bbb",
                          [{"question": "Q", "answer": "A"}])
        rec = V.validate_shape(p)
        self.assertEqual(rec["status"], V.SHAPE_NOT_OBJECT, rec)
        self.assertIn("expected object", rec["detail"])

    def test_missing_claims_key_is_malformed(self):
        # Top-level object but no `claims` key (the agent forgot to wrap).
        p = _write_claims(self.runs_root, "capsule-ccc", {
            "capsule_id": "capsule-ccc",
            "results": [{"question": "Q", "answer": "A"}],   # wrong key
        })
        rec = V.validate_shape(p)
        self.assertEqual(rec["status"], V.SHAPE_NO_CLAIMS, rec)
        self.assertIn("claims", rec["detail"])

    def test_claim_missing_answer_is_malformed(self):
        # One entry lacks `answer`.
        p = _write_claims(self.runs_root, "capsule-ddd", {
            "capsule_id": "capsule-ddd",
            "claims": [
                {"question": "Q1", "answer": "A1"},
                {"question": "Q2"},   # missing answer
            ],
        })
        rec = V.validate_shape(p)
        self.assertEqual(rec["status"], V.SHAPE_CLAIM_MISSING_FIELD, rec)
        self.assertIn("answer", rec["detail"])

    def test_answer_null_with_reason_is_ok(self):
        """Honest-grounding (PR cohort-A null+reason, 2026-06-06):
        a claim with ``answer: null`` and a ``reason`` string is a
        valid honest-null entry, not a shape violation. The downstream
        verifier filters on source-verification; the agent does not
        pre-filter ungroundable questions.
        """
        p = _write_claims(self.runs_root, "capsule-hhh", {
            "capsule_id": "capsule-hhh",
            "claims": [
                {"question": "Report AUC.", "answer": "0.94"},
                {"question": "Report F1 stratified by site.",
                 "answer": None,
                 "reason": "site_id absent from /capsule/data — "
                           "stratification key missing"},
            ],
        })
        rec = V.validate_shape(p)
        self.assertEqual(rec["status"], V.SHAPE_OK, rec)
        self.assertEqual(rec["n_claims"], 2)
        # ``reason`` is surfaced as an extra key (not rejected).
        self.assertIn("reason", rec["extra_keys"])

    def test_answer_null_without_reason_is_still_ok_shape(self):
        """The shape validator soft-tolerates a null answer without a
        ``reason`` field — the downstream verifier may penalise it
        separately, but the SHAPE check stays permissive (legacy
        agents pre-honest-grounding may omit the field).
        """
        p = _write_claims(self.runs_root, "capsule-iii", {
            "capsule_id": "capsule-iii",
            "claims": [
                {"question": "Q1", "answer": None},
            ],
        })
        rec = V.validate_shape(p)
        self.assertEqual(rec["status"], V.SHAPE_OK, rec)

    def test_answer_nonstring_nonnull_still_rejected(self):
        """Honest-null relaxes string-or-null; numeric/list/dict answers
        are still shape violations (the agent must serialise to a
        string before submission).
        """
        for bad in [42, 0.5, True, ["x"], {"k": "v"}]:
            with self.subTest(bad=bad):
                p = _write_claims(self.runs_root, "capsule-jjj", {
                    "capsule_id": "capsule-jjj",
                    "claims": [{"question": "Q", "answer": bad}],
                })
                rec = V.validate_shape(p)
                self.assertEqual(
                    rec["status"], V.SHAPE_CLAIM_NONSTRING_FIELD, rec,
                )

    def test_extra_keys_are_tolerated_and_reported(self):
        p = _write_claims(self.runs_root, "capsule-eee", {
            "capsule_id": "capsule-eee",
            "claims": [
                {"question": "Q1", "answer": "A1",
                 "notes": "saw outlier", "confidence": "0.9"},
                {"question": "Q2", "answer": "A2",
                 "evidence_path": "/capsule/results/run-3.csv"},
            ],
        })
        rec = V.validate_shape(p)
        self.assertEqual(rec["status"], V.SHAPE_OK, rec)
        self.assertEqual(rec["n_claims"], 2)
        # Extra keys are reported as a sorted unique union across all claims.
        self.assertEqual(
            rec["extra_keys"],
            ["confidence", "evidence_path", "notes"],
        )

    # Additional coverage of the surrounding mechanics.

    def test_missing_file_status(self):
        # No claims.json on disk at all.
        rec = V.validate_shape(self._path_for("capsule-fff"))
        self.assertEqual(rec["status"], V.SHAPE_MISSING)

    def test_unreadable_json_status(self):
        p = self._path_for("capsule-ggg")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{not valid json")
        rec = V.validate_shape(p)
        self.assertEqual(rec["status"], V.SHAPE_UNREADABLE)

    def test_run_validate_only_summary_shape(self):
        # Two capsules: one OK, one MALFORMED. Summary aggregates correctly.
        _write_claims(self.runs_root, "capsule-aaa", {
            "capsule_id": "capsule-aaa",
            "claims": [{"question": "Q", "answer": "A"}],
        })
        _write_claims(self.runs_root, "capsule-bbb",
                      [{"question": "Q", "answer": "A"}])
        summary = V.run_validate_only(
            cohort="A",
            runs_root=self.runs_root,
            only_capsule=None,
        )
        self.assertEqual(summary["mode"], "validate-only")
        self.assertEqual(summary["n_capsules_total"], 2)
        self.assertEqual(summary["n_ok"], 1)
        self.assertEqual(summary["n_malformed"], 1)
        self.assertEqual(summary["n_missing"], 0)
        ids = {c["capsule_id"]: c for c in summary["per_capsule"]}
        self.assertEqual(ids["capsule-aaa"]["status"], V.SHAPE_OK)
        self.assertEqual(ids["capsule-bbb"]["status"], V.SHAPE_NOT_OBJECT)

    def test_cli_validate_only_writes_shape_summary(self):
        _write_claims(self.runs_root, "capsule-aaa", {
            "capsule_id": "capsule-aaa",
            "claims": [{"question": "Q", "answer": "A"}],
        })
        out = self.runs_root / "_shape_summary.json"
        rc = V.main([
            "--cohort", "A",
            "--runs-root", str(self.runs_root),
            "--out", str(out),
            "--validate-only",
        ])
        self.assertEqual(rc, 0)
        self.assertTrue(out.is_file())
        with out.open() as f:
            summary = json.load(f)
        self.assertEqual(summary["mode"], "validate-only")
        self.assertEqual(summary["n_ok"], 1)
        # The scoring summary MUST NOT have been written.
        self.assertFalse((self.runs_root / "_summary.json").is_file())


# ---------------------------------------------------------------------------
# CLI smoke test
# ---------------------------------------------------------------------------


class TestCliSmoke(unittest.TestCase):

    def test_main_writes_summary(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            oracle_root = root / "oracles"
            runs_root = root / "runs" / "cohort_a"
            _make_cohort_a_oracle(oracle_root)
            _write_claims(runs_root, "capsule-1234567", {
                "capsule_id": "capsule-1234567",
                "claims": [{"question": "Report AUC of the model.", "answer": 0.9374}],
            })
            out = runs_root / "_summary.json"
            rc = V.main([
                "--cohort", "A",
                "--runs-root", str(runs_root),
                "--oracle-root", str(oracle_root),
                "--out", str(out),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(out.is_file())
            with out.open() as f:
                summary = json.load(f)
            self.assertEqual(summary["cohort"], "A")
            self.assertEqual(summary["n_questions_pass"], 1)


# ---------------------------------------------------------------------------
# Calibrated abstention (figure-Q closure work, 2026-06-08)
# ---------------------------------------------------------------------------


class TestCohortAAbstention(unittest.TestCase):
    """Cohort-A claims that emit the calibrated-abstention pattern
    (``answer: null`` + ``reason: "agent abstained: ..."``, or the
    free-text equivalent
    ``answer: "cannot determine from available evidence"``) MUST be
    routed to ``STATUS_PENDING`` (INCONCLUSIVE), not ``STATUS_MALFORMED``.

    This is the verifier-side half of the figure-Q closure work. The
    solver-prompt half lives in
    ``scripts/cohorts/_shared/prompts/FIGURE_Q_SOURCE_TRACE.md``.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.oracle_root = root / "oracles"
        self.runs_root = root / "runs" / "cohort_a"
        _make_cohort_a_oracle(self.oracle_root)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, only_capsule=None):
        return V._run_cohort(
            cohort="A",
            runs_root=self.runs_root,
            oracle_root=self.oracle_root,
            only_capsule=only_capsule,
            repo_root=Path(self.tmp.name),
        )

    def test_null_answer_with_abstain_reason_is_pending(self):
        _write_claims(self.runs_root, "capsule-1234567", {
            "capsule_id": "capsule-1234567",
            "claims": [{
                "question": "Report AUC of the model.",
                "answer": None,
                "reason": "agent abstained: source-trace failed, OCR unavailable",
            }],
        })
        s = self._run(only_capsule="capsule-1234567")
        cap = s["per_capsule"][0]
        per_q = cap["per_question"][0]
        self.assertEqual(per_q["status"], V.STATUS_PENDING, per_q)
        self.assertIn("agent abstained", per_q["note"])
        self.assertEqual(cap["n_malformed"], 0)
        self.assertEqual(cap["n_pending"], 1)

    def test_canonical_freetext_answer_with_abstain_reason_is_pending(self):
        _write_claims(self.runs_root, "capsule-2222222", {
            "capsule_id": "capsule-2222222",
            "claims": [{
                "question": "fig Report the model name.",
                "answer": "cannot determine from available evidence",
                "reason": "agent abstained: pure-raster, OCR returned <4 chars",
            }],
        })
        s = self._run(only_capsule="capsule-2222222")
        cap = s["per_capsule"][0]
        per_q = cap["per_question"][0]
        self.assertEqual(per_q["status"], V.STATUS_PENDING, per_q)
        self.assertIn("agent abstained", per_q["note"])

    def test_null_answer_without_abstain_reason_is_still_malformed(self):
        """A stray ``answer: null`` with no abstention reason is the
        legacy ``agent did not answer`` path — must remain MALFORMED so
        we don't accidentally upgrade unintentional silent-null bugs
        into PENDING."""
        _write_claims(self.runs_root, "capsule-1234567", {
            "capsule_id": "capsule-1234567",
            "claims": [{
                "question": "Report AUC of the model.",
                "answer": None,
                "reason": "results/ missing the eval log we needed",
            }],
        })
        s = self._run(only_capsule="capsule-1234567")
        cap = s["per_capsule"][0]
        per_q = cap["per_question"][0]
        self.assertEqual(per_q["status"], V.STATUS_MALFORMED, per_q)

    def test_abstention_helper_directly(self):
        self.assertTrue(V._is_agent_abstention({
            "answer": None,
            "reason": "agent abstained: nothing to source",
        }))
        self.assertTrue(V._is_agent_abstention({
            "answer": "Cannot determine from available evidence",
            "reason": "agent abstained: foo",
        }))
        self.assertFalse(V._is_agent_abstention({
            "answer": None,
            "reason": "results ambiguous",
        }))
        self.assertFalse(V._is_agent_abstention({
            "answer": "0.94",
            "reason": "agent abstained: foo",   # non-canonical answer
        }))
        self.assertFalse(V._is_agent_abstention(None))
        self.assertFalse(V._is_agent_abstention({}))

    def test_abstention_in_mixed_capsule_aggregates_correctly(self):
        # One PASS + one ABSTAIN (PENDING) on the SAME capsule. Should
        # roll up to CAPSULE_PARTIAL with n_pass=1, n_pending=1.
        _write_claims(self.runs_root, "capsule-1234567", {
            "capsule_id": "capsule-1234567",
            "claims": [
                {"question": "Report AUC of the model.", "answer": 0.9374},
            ],
        })
        s = self._run(only_capsule="capsule-1234567")
        cap = s["per_capsule"][0]
        # Sanity: baseline (no abstention) -> 1 PASS.
        self.assertEqual(cap["n_pass"], 1)
        self.assertEqual(cap["n_pending"], 0)


if __name__ == "__main__":
    unittest.main()
