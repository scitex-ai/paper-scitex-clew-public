#!/opt/venv-agent/bin/python
"""Tests for scripts/clew_real_runner.py (vendored real-experiment runner).

stdlib + unittest only. No external fixtures.  No /work or /data is touched.

Run:
    /opt/venv-agent/bin/python -m unittest tests.scripts.test_clew_real_runner
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path


THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parents[2]
RUNNER_PY = REPO_ROOT / "scripts" / "clew_real_runner.py"


def _load_module(name: str, path: Path):
    """Import a .py path as a module without polluting sys.modules permanently."""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Make import deterministic across hosts. clew_real_runner reads $USER and
# (optionally) $CLEW_RUNS_SCRATCH at import time to compute SCR. Pin a tmpdir
# so the test process never touches real /data/scratch.
# ---------------------------------------------------------------------------
_PIN_SCRATCH = tempfile.mkdtemp(prefix="clew_runner_test_scratch_")
os.environ.setdefault("CLEW_RUNS_SCRATCH", _PIN_SCRATCH)
os.environ.setdefault("USER", "unittest")

CRR = _load_module("clew_real_runner_under_test", RUNNER_PY)


# ---------------------------------------------------------------------------
# TestArgparse — CLI surface
# ---------------------------------------------------------------------------

class TestArgparse(unittest.TestCase):
    def setUp(self):
        self.ap = CRR.build_argparser()

    def test_cohort_required(self):
        # SystemExit on missing required args; capture stderr to keep output clean.
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.ap.parse_args([])

    def test_cohort_choices(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.ap.parse_args(["--cohort", "Z", "--arm", "scitex"])

    def test_arm_required(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.ap.parse_args(["--cohort", "B"])

    def test_arm_choices(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.ap.parse_args(["--cohort", "B", "--arm", "bogus"])

    def test_minimal_valid(self):
        a = self.ap.parse_args(["--cohort", "A", "--arm", "scitex"])
        self.assertEqual(a.cohort, "A")
        self.assertEqual(a.arm, "scitex")
        # Defaults preserved verbatim from scratch original.
        self.assertEqual(a.capsules, "")
        self.assertEqual(a.limit, 0)
        self.assertEqual(a.parallel, 8)
        # 14400 s since operator 2026-05-31 (900 s starved multi-turn
        # reasoning); see the --timeout default in clew_real_runner.py.
        self.assertEqual(a.timeout, 14400)
        self.assertIsNone(a.engine)

    def test_all_flags_parse(self):
        a = self.ap.parse_args([
            "--cohort", "C",
            "--arm", "plain",
            "--capsules", "problem-01,problem-02",
            "--limit", "2",
            "--parallel", "4",
            "--timeout", "1800",
            "--engine", "http://example:4000",
        ])
        self.assertEqual(a.cohort, "C")
        self.assertEqual(a.arm, "plain")
        self.assertEqual(a.capsules, "problem-01,problem-02")
        self.assertEqual(a.limit, 2)
        self.assertEqual(a.parallel, 4)
        self.assertEqual(a.timeout, 1800)
        self.assertEqual(a.engine, "http://example:4000")


# ---------------------------------------------------------------------------
# TestResolveClaudeBin — claude CLI discovery
# ---------------------------------------------------------------------------

class TestResolveClaudeBin(unittest.TestCase):
    def setUp(self):
        # Snapshot env so we don't leak overrides into other tests.
        self._saved = {
            k: os.environ.get(k) for k in ("CLAUDE_BIN", "PATH", "HOME")
        }

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_env_override_wins(self):
        os.environ["CLAUDE_BIN"] = "/tmp/fake/claude-binary"
        self.assertEqual(CRR._resolve_claude_bin(), "/tmp/fake/claude-binary")

    def test_no_candidates_raises_clear_error(self):
        # Point HOME and PATH at empty dirs so no $HOME/.npm-global etc. exists.
        # Then monkey-patch the module-level Path("/usr/local/bin/claude")
        # candidate by temporarily replacing the candidate list inside the
        # function. Easiest: mock shutil.which AND override HOME/PATH; if
        # /usr/local/bin/claude exists on this host, swap it via Path.exists.
        from unittest import mock
        with tempfile.TemporaryDirectory() as empty:
            os.environ.pop("CLAUDE_BIN", None)
            os.environ["HOME"] = empty
            os.environ["PATH"] = empty  # shutil.which("claude") -> None

            real_exists = Path.exists

            def _exists_blocking_global_claude(self):
                # Hide a real /usr/local/bin/claude if the test host has one.
                if str(self) == "/usr/local/bin/claude":
                    return False
                return real_exists(self)

            with mock.patch.object(Path, "exists", _exists_blocking_global_claude):
                with self.assertRaises(RuntimeError) as ctx:
                    CRR._resolve_claude_bin()
            self.assertIn("CLAUDE_BIN", str(ctx.exception))


# ---------------------------------------------------------------------------
# TestShortIdForB — bix id normalization for cohort B
# ---------------------------------------------------------------------------

class TestShortIdForB(unittest.TestCase):
    def test_zero_padded_single_digit(self):
        self.assertEqual(CRR.short_id_for("B", "bix-01"), "bix-1")

    def test_zero_padded_nine(self):
        self.assertEqual(CRR.short_id_for("B", "bix-09"), "bix-9")

    def test_two_digit_unchanged(self):
        self.assertEqual(CRR.short_id_for("B", "bix-10"), "bix-10")

    def test_other_cohort_passthrough(self):
        self.assertEqual(CRR.short_id_for("A", "capsule-0123"), "capsule-0123")
        self.assertEqual(CRR.short_id_for("C", "problem-01"), "problem-01")


# ---------------------------------------------------------------------------
# TestQuestionsLoader — questions_for() with a tmpdir-backed repo
# ---------------------------------------------------------------------------

class TestQuestionsLoader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        # Cohort B layout.
        qdir = self.repo / "data" / "cohort_b_bixbench" / "src" / "benchmark"
        qdir.mkdir(parents=True)
        self.qpath = qdir / "questions.jsonl"
        records = [
            {"short_id": "bix-1", "question_id": "bix-1-q1",
             "question": "What is X?", "eval_mode": "str_verifier"},
            {"short_id": "bix-1", "question_id": "bix-1-q2",
             "question": "What is Y?", "eval_mode": "range_verifier"},
            {"short_id": "bix-10", "question_id": "bix-10-q1",
             "question": "What is Z?", "eval_mode": "str_verifier"},
        ]
        with self.qpath.open("w") as f:
            for r in records:
                f.write(json.dumps(r) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_questions_for_bix1_returns_two(self):
        qs = CRR.questions_for("B", "bix-01", repo=self.repo)
        self.assertEqual(len(qs), 2)
        qids = [q[0] for q in qs]
        self.assertIn("bix-1-q1", qids)
        self.assertIn("bix-1-q2", qids)
        # Each entry is (question_id, question_text, eval_mode).
        modes = [q[2] for q in qs]
        self.assertIn("str_verifier", modes)
        self.assertIn("range_verifier", modes)

    def test_questions_for_bix10_returns_one(self):
        qs = CRR.questions_for("B", "bix-10", repo=self.repo)
        self.assertEqual(len(qs), 1)
        self.assertEqual(qs[0][0], "bix-10-q1")

    def test_questions_for_missing_capsule_returns_empty(self):
        qs = CRR.questions_for("B", "bix-99", repo=self.repo)
        self.assertEqual(qs, [])

    def test_questions_for_missing_file_returns_empty(self):
        # Repo without the questions.jsonl file at all.
        with tempfile.TemporaryDirectory() as empty:
            qs = CRR.questions_for("B", "bix-01", repo=Path(empty))
            self.assertEqual(qs, [])


# ---------------------------------------------------------------------------
# TestCohortAQuestionsLoader — regression for the questions_{train,test}.json
# schema used by cohort A (PR #45). Without this case, the runner returned
# `no-questions` for every cohort-A capsule and the sampled-A run produced
# zero claims in <1 s (surfaced 2026-05-31 by the first cohort-A kick).
# ---------------------------------------------------------------------------

class TestCohortAQuestionsLoader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        qdir = self.repo / "data" / "cohort_a_corebench" / "src" / "benchmark"
        qdir.mkdir(parents=True)
        # Cohort A: LIST of records, each record has results = list of
        # single-key dicts where the key IS the question text (value masked).
        train = [
            {"capsule_id": "capsule-1111111", "task_prompt": "Run main.py",
             "results": [{"What is the AUC?": None}, {"What is the F1?": None}]},
            {"capsule_id": "capsule-2222222", "task_prompt": "Run other.py",
             "results": [{"What is the loss?": None}]},
        ]
        test = [
            {"capsule_id": "capsule-3333333", "task_prompt": "...",
             "results": [{"What is the accuracy?": None}]},
        ]
        (qdir / "questions_train.json").write_text(json.dumps(train))
        (qdir / "questions_test.json").write_text(json.dumps(test))

    def tearDown(self):
        self.tmp.cleanup()

    def test_cohort_a_capsule_train_record_two_questions(self):
        qs = CRR.questions_for("A", "capsule-1111111", repo=self.repo)
        self.assertEqual(len(qs), 2)
        # qid == qtext for cohort A (verifier uses verbatim string as key).
        for qid, qtext, mode in qs:
            self.assertEqual(qid, qtext)
            self.assertEqual(mode, "string_equality")
        qids = {q[0] for q in qs}
        self.assertEqual(qids, {"What is the AUC?", "What is the F1?"})

    def test_cohort_a_capsule_test_record_one_question(self):
        qs = CRR.questions_for("A", "capsule-3333333", repo=self.repo)
        self.assertEqual(len(qs), 1)
        self.assertEqual(qs[0][0], "What is the accuracy?")

    def test_cohort_a_missing_capsule_returns_empty(self):
        qs = CRR.questions_for("A", "capsule-9999999", repo=self.repo)
        self.assertEqual(qs, [])

    def test_cohort_a_missing_files_returns_empty(self):
        with tempfile.TemporaryDirectory() as empty:
            qs = CRR.questions_for("A", "capsule-1111111", repo=Path(empty))
            self.assertEqual(qs, [])


# ---------------------------------------------------------------------------
# TestModuleSurface — sanity / non-regression on constants the wrapper relies on
# ---------------------------------------------------------------------------

class TestMaxOutputTokens(unittest.TestCase):
    """Regression for the 2026-05-31 token-cap directive: the runner ENV
    must inject CLAUDE_CODE_MAX_OUTPUT_TOKENS into the claude-CLI subprocess
    environment so per-response output isn't capped at the CLI default 32k.
    Default is 8192 (was 65536 until operator 2026-05-31: 65536 output plus
    the input blew the 131072-token context cap); override via
    $CLEW_MAX_OUTPUT_TOKENS at module-import time (read at module load).
    """

    def test_env_carries_max_output_tokens(self):
        self.assertIn("CLAUDE_CODE_MAX_OUTPUT_TOKENS", CRR.ENV)

    def test_default_max_output_tokens_is_8192(self):
        # The default applies only when $CLEW_MAX_OUTPUT_TOKENS is unset at
        # module import; compare against whatever the env forced otherwise.
        expected = os.environ.get("CLEW_MAX_OUTPUT_TOKENS", "8192")
        self.assertEqual(CRR.ENV["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], expected)

    def test_max_output_tokens_overridable_via_env(self):
        # Re-load the module with a forced override to confirm the env var
        # path works. Use a unique value so we can detect it.
        unique = "73729"
        old = os.environ.get("CLEW_MAX_OUTPUT_TOKENS")
        os.environ["CLEW_MAX_OUTPUT_TOKENS"] = unique
        try:
            import importlib
            mod = _load_module("crr_override", RUNNER_PY)
            self.assertEqual(mod.ENV["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], unique)
            self.assertEqual(mod.CLEW_MAX_OUTPUT_TOKENS, unique)
        finally:
            if old is None:
                os.environ.pop("CLEW_MAX_OUTPUT_TOKENS", None)
            else:
                os.environ["CLEW_MAX_OUTPUT_TOKENS"] = old


class TestModuleSurface(unittest.TestCase):
    def test_cohort_dirs_complete(self):
        self.assertEqual(
            set(CRR.COHORT_DIRS), {"A", "B", "C"},
            "vendored runner must support all three cohorts",
        )

    def test_capsule_list_dirs_complete(self):
        self.assertEqual(
            set(CRR.COHORT_CAPSULE_LIST_DIRS), {"A", "B", "C"},
            "capsule-list dir mapping must cover all three cohorts",
        )

    def test_arm_text_distinct(self):
        # Guard against accidental drift / typo collapse between the two arms.
        self.assertNotEqual(CRR.ARM_SCITEX, CRR.ARM_PLAIN)
        self.assertIn("SciTeX", CRR.ARM_SCITEX)
        self.assertIn("plain Python", CRR.ARM_PLAIN)

    def test_done_line_format_in_prompt(self):
        # The downstream log parser keys off this literal token.
        self.assertIn("DONE {task_id} n_claims=N", CRR.PROMPT_TMPL)

    def test_scratch_root_honours_env(self):
        # The module-level SCR should already be inside our pinned tmpdir
        # (set in the module-level os.environ.setdefault above).
        self.assertTrue(
            str(CRR.SCR).startswith(_PIN_SCRATCH),
            f"SCR={CRR.SCR!r} did not honour CLEW_RUNS_SCRATCH={_PIN_SCRATCH!r}",
        )


if __name__ == "__main__":
    unittest.main()
