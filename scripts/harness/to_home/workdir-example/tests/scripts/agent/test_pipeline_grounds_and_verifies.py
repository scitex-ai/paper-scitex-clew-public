#!/usr/bin/env python3
"""End-to-end test for the workdir-example pipeline.

Copies the example project to a tmp dir and runs ``make solve`` ONCE
(setUpClass), then asserts the load-bearing outcomes one per test: make
exits 0, the answer file lands, and ``clew verify --strict`` exits 0
(every claim source-verified WITH @stx.session lineage). This is the real
proof the example teaches a correct idiom — if a future scitex bump breaks
the lineage flow, this goes red.

No mocks (STX-NM001): a real subprocess runs the real pipeline.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import scitex as stx

# tests/scripts/agent/<this> → project root is 3 parents up.
PROJECT = Path(__file__).resolve().parents[3]


class WorkdirExamplePipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.mkdtemp()
        cls.dst = Path(cls._tmp) / "wdex"
        shutil.copytree(
            PROJECT, cls.dst, ignore=shutil.ignore_patterns(".git", "*_out", ".scitex")
        )
        cls.solve = subprocess.run(
            ["make", "solve"], cwd=cls.dst, capture_output=True, text=True, timeout=600
        )
        cls.answers_path = (
            cls.dst / "scripts" / "agent" / "01_compute_and_claim_out" / "answers.json"
        )
        cls.gate = subprocess.run(
            ["clew", "verify", "--strict"],
            cwd=cls.dst,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "SCITEX_CLEW_DB_PATH": str(cls.dst / ".scitex/clew/runtime/db.sqlite"),
            },
        )

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def test_make_solve_exits_zero(self):
        # Arrange
        result = self.solve
        # Act
        code = result.returncode
        # Assert
        assert code == 0, result.stderr

    def test_answer_is_grounded_and_correct(self):
        # Arrange
        answers = stx.io.load(str(self.answers_path))
        # Act
        answer = answers[0]["answer"] if answers else None
        # Assert
        assert answer == "0.8"

    def test_strict_gate_passes(self):
        # Arrange
        gate = self.gate
        # Act
        code = gate.returncode
        # Assert
        assert code == 0, f"{gate.stdout}\n{gate.stderr}"


if __name__ == "__main__":
    unittest.main()
