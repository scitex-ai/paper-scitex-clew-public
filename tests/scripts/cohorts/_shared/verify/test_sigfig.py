#!/opt/venv-agent/bin/python
"""Tests for the sig-fig-aware float comparator.

Covers:

- :func:`sigfigs` against the boundary inputs the lead's directive
  named explicitly (``0.9996``, ``0.59375``, ``0.999``,
  ``0.0059375``, scientific notation, zero, negatives,
  float-noise-tail values).
- :func:`is_close_sigfig` against the four cohort-A 2026-06-07
  HARNESS-vs-rounding fixtures (capsule-0396930-Q1/Q2,
  capsule-1900704, capsule-9660931) so a regression in the
  comparator surfaces immediately in CI.

stdlib + unittest only.

Run:

    /opt/venv-agent/bin/python -m unittest \\
        tests.scripts.cohorts._shared.verify.test_sigfig
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

# Load _sigfig.py by path so the test is hermetic (no install needed).
# parents[0]=verify, [1]=_shared, [2]=cohorts, [3]=scripts, [4]=tests,
# [5]=repo root.
_VERIFY_DIR = (
    Path(__file__).resolve().parents[5] / "scripts" / "cohorts" / "_shared" / "verify"
)
_SIGFIG_PATH = _VERIFY_DIR / "_sigfig.py"

_spec = importlib.util.spec_from_file_location("_sigfig_under_test", _SIGFIG_PATH)
_sigfig_mod = importlib.util.module_from_spec(_spec)
sys.modules["_sigfig_under_test"] = _sigfig_mod
_spec.loader.exec_module(_sigfig_mod)

sigfigs = _sigfig_mod.sigfigs
is_close_sigfig = _sigfig_mod.is_close_sigfig


class TestSigfigs(unittest.TestCase):
    def test_basic_decimals(self) -> None:
        self.assertEqual(sigfigs("0.9996"), 4)
        self.assertEqual(sigfigs("0.59375"), 5)
        self.assertEqual(sigfigs("0.999"), 3)
        self.assertEqual(sigfigs("0.6733021077"), 10)

    def test_leading_zeros_stripped(self) -> None:
        self.assertEqual(sigfigs("0.0059375"), 5)
        self.assertEqual(sigfigs("0.00001"), 1)

    def test_float_inputs_match_python_repr(self) -> None:
        # 0.9996 is exactly representable enough that str() gives '0.9996'.
        self.assertEqual(sigfigs(0.9996), 4)
        # Float-noise tail: 0.999 is NOT exactly representable, so
        # str(0.999) → '0.999' (Python's shortest unique repr). Use
        # an explicit noise-tail value to test that branch.
        self.assertEqual(sigfigs(0.9990000128746033), 16)

    def test_scientific_notation(self) -> None:
        self.assertEqual(sigfigs("1.00e3"), 3)
        self.assertEqual(sigfigs("9.0996e-01"), 5)
        self.assertEqual(sigfigs("1e-5"), 1)

    def test_integer_trailing_zeros_ambiguous(self) -> None:
        # Conservative: trailing zeros without a decimal point are
        # ambiguous, count as 1 SF.
        self.assertEqual(sigfigs("100"), 1)
        # With explicit decimal, trailing zeros after the point count.
        self.assertEqual(sigfigs("100.0"), 4)

    def test_negative_values(self) -> None:
        self.assertEqual(sigfigs("-0.9996"), 4)
        self.assertEqual(sigfigs(-0.59375), 5)

    def test_zero_is_one_sigfig(self) -> None:
        self.assertEqual(sigfigs(0), 1)
        self.assertEqual(sigfigs(0.0), 1)
        self.assertEqual(sigfigs("0"), 1)
        self.assertEqual(sigfigs("-0"), 1)

    def test_empty_or_invalid(self) -> None:
        self.assertEqual(sigfigs(""), 0)


class TestIsCloseSigfig(unittest.TestCase):
    """Cohort-A 2026-06-07 HARNESS-vs-rounding fixtures.

    These four cases are the exact failures the operator's directive
    targeted (lead msg 5f101aad). The test pins the comparator's
    behaviour: the two "agent reported more precise / oracle has
    float-noise tail" cases must PASS; the two "agent rounded to
    too-few SF" cases must FAIL.
    """

    def test_cap_1900704_passes(self) -> None:
        # Oracle expected 0.9996 (4 SF), agent answered 0.9995640973722102.
        # rel_diff = 3.6e-5, rel_tol at 4 SF = 5e-4 → PASS.
        self.assertTrue(is_close_sigfig(0.9995640973722102, 0.9996))

    def test_cap_9660931_oracle_float_noise(self) -> None:
        # Oracle expected 0.9990000128746033 (float-noise tail, 16 SF
        # by sigfigs() count → rel_tol ≈ 5e-16, effectively bit-exact).
        # Agent 0.9993333 → real disagreement at 4 SF → FAIL.
        self.assertFalse(is_close_sigfig(0.9993333333333333, 0.9990000128746033))

    def test_cap_0396930_q1_fails(self) -> None:
        # Oracle 0.59375 (5 SF), agent "0.59" (2 SF). rel_diff 6.3e-3.
        # rel_tol at 5 SF = 5e-5 → real precision loss, FAIL.
        self.assertFalse(is_close_sigfig(0.59, 0.59375))

    def test_cap_0396930_q2_fails(self) -> None:
        # Oracle 0.6733021077 (10 SF), agent "0.67" (2 SF). rel_diff 4.9e-3.
        # rel_tol at 10 SF = 5e-10 → real precision loss, FAIL.
        self.assertFalse(is_close_sigfig(0.67, 0.6733021077))

    def test_self_equality(self) -> None:
        # x compared to itself is always close.
        for v in [0.0, 0.5, 0.9996, -0.59375, 1e-10, 1e10]:
            self.assertTrue(is_close_sigfig(v, v), f"self-eq failed for {v}")

    def test_zero_uses_abs_tol(self) -> None:
        # Oracle is exactly 0 — relative tolerance is undefined, fall
        # back to abs_tol=1e-9.
        self.assertTrue(is_close_sigfig(1e-12, 0))
        self.assertFalse(is_close_sigfig(1e-6, 0))

    def test_factor_knob(self) -> None:
        # Default factor=5 gives ~half-ULP. factor=10 is "round to
        # same SF and exact"; factor=1 is the strictest case.
        # 0.99956 vs 0.9996 at 4 SF: rel_diff 3.6e-5.
        #   factor=5 → tol=5e-4 → PASS.
        #   factor=1 → tol=1e-4 → PASS (3.6e-5 < 1e-4).
        #   factor=0.1 → tol=1e-5 → FAIL (3.6e-5 > 1e-5).
        self.assertTrue(is_close_sigfig(0.9995640, 0.9996, factor=5))
        self.assertTrue(is_close_sigfig(0.9995640, 0.9996, factor=1))
        self.assertFalse(is_close_sigfig(0.9995640, 0.9996, factor=0.1))


if __name__ == "__main__":
    unittest.main()
