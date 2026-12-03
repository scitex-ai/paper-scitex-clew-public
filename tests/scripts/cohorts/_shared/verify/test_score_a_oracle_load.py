#!/opt/venv-agent/bin/python
"""Tests for _score_a._load_cohort_a_oracle filename/dir variants.

Operator regression 2026-06-08: the verifier needed two symlinks to
match the shipped oracle layout (questions_01.json → core_train.json
and corebench/ → cohort_a_corebench/). The fix makes the loader
robust to both filename variants and to the cohort_a_corebench vs
corebench dir-slug split.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

# parents: [0]=verify, [1]=_shared, [2]=cohorts, [3]=scripts, [4]=tests,
# [5]=repo root.
_VERIFY_DIR = (
    Path(__file__).resolve().parents[5] / "scripts" / "cohorts" / "_shared" / "verify"
)
_SCORE_A_PATH = _VERIFY_DIR / "_score_a.py"

# _score_a imports its sibling modules by bare name (`from _constants
# import ...`), so the verify dir must be on sys.path BEFORE the
# module is exec'd.
if str(_VERIFY_DIR) not in sys.path:
    sys.path.insert(0, str(_VERIFY_DIR))

_spec = importlib.util.spec_from_file_location("_score_a_under_test", _SCORE_A_PATH)
_score_a_mod = importlib.util.module_from_spec(_spec)
sys.modules["_score_a_under_test"] = _score_a_mod
_spec.loader.exec_module(_score_a_mod)

_load_cohort_a_oracle = _score_a_mod._load_cohort_a_oracle


def _write_oracle(p: Path, capsule_id: str, value: float) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    blob = [{
        "capsule_id": capsule_id,
        "field": "Computer Science",
        "language": "Python",
        "results": [{"Q?": value}, {"Q?": value}, {"Q?": value}],
    }]
    p.write_text(json.dumps(blob))


class TestLoadCohortAOracle(unittest.TestCase):
    def test_canonical_core_train_test_layout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "cohort_a_corebench"
            _write_oracle(d / "core_train.json", "capsule-aaaa", 0.5)
            _write_oracle(d / "core_test.json", "capsule-bbbb", 0.6)
            oracle = _load_cohort_a_oracle(d)
            self.assertIn("capsule-aaaa", oracle)
            self.assertIn("capsule-bbbb", oracle)

    def test_dataset_subdir_layout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "cohort_a_corebench"
            _write_oracle(d / "dataset" / "core_train.json", "capsule-cccc", 0.7)
            oracle = _load_cohort_a_oracle(d)
            self.assertIn("capsule-cccc", oracle)

    def test_questions_01_02_filename_variant(self) -> None:
        """The shipped ~/.scitex/oracles/corebench/ layout uses
        questions_01.json / questions_02.json instead of core_train /
        core_test. Operator hit this on 2026-06-08 and needed manual
        symlinks; the loader should resolve it."""
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "cohort_a_corebench"
            _write_oracle(d / "questions_01.json", "capsule-dddd", 0.8)
            _write_oracle(d / "questions_02.json", "capsule-eeee", 0.9)
            oracle = _load_cohort_a_oracle(d)
            self.assertIn("capsule-dddd", oracle)
            self.assertIn("capsule-eeee", oracle)

    def test_sibling_corebench_dir_fallback(self) -> None:
        """The runner constructs oracle_dir = oracle_root /
        cohort_a_corebench. If that dir doesn't exist but a sibling
        corebench/ does, the loader should fall back to it. Operator
        regression on 2026-06-08."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "corebench").mkdir()
            _write_oracle(
                root / "corebench" / "questions_01.json", "capsule-ffff", 1.0,
            )
            # Caller's oracle_dir DOES NOT exist:
            oracle_dir = root / "cohort_a_corebench"
            oracle = _load_cohort_a_oracle(oracle_dir)
            self.assertIn("capsule-ffff", oracle)

    def test_questions_train_test_variant(self) -> None:
        """Intermediate naming we've seen in transit."""
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "cohort_a_corebench"
            _write_oracle(d / "questions_train.json", "capsule-gggg", 0.1)
            oracle = _load_cohort_a_oracle(d)
            self.assertIn("capsule-gggg", oracle)

    def test_empty_oracle_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "cohort_a_corebench"
            d.mkdir()
            oracle = _load_cohort_a_oracle(d)
            self.assertEqual(oracle, {})

    def test_first_definition_wins(self) -> None:
        """If the same capsule_id appears in core_train and
        questions_01, the first one wins (deterministic ordering)."""
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "cohort_a_corebench"
            _write_oracle(d / "core_train.json", "capsule-hhhh", 0.1)
            _write_oracle(d / "questions_01.json", "capsule-hhhh", 0.999)
            oracle = _load_cohort_a_oracle(d)
            # core_train is tried first → its value wins.
            self.assertEqual(oracle["capsule-hhhh"]["results"][0]["Q?"], 0.1)


if __name__ == "__main__":
    unittest.main()
