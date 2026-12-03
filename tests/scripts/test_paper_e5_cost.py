"""E5 paper producer (scripts/paper/summarise_e5_cost.py) and its claim specs.

(a) The committed evidence renders every E5 claim to a short plain value, and
    the headline values equal the dev-run docs.
(b) The per-input cost fit: a known-answer check on an exactly specified
    design, seeded reproducibility of the bootstrap, and a re-fit of the real
    archived units (skipped only when the archive is absent on this host)
    against the committed summary.

Nothing is mocked and no store is opened.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from scripts._register_claims._specs_e5 import EXPERIMENTS_E5

from scripts._register_claims._core import read_summary
from scripts.paper import summarise_e5_cost as e5

REPO = Path(__file__).resolve().parents[2]
(SPEC,) = EXPERIMENTS_E5
SUMMARY_PATH = REPO / "data" / SPEC.name / "summary.json"
PLAIN_VALUE = re.compile(r"^-?\d+(\.\d+)*$")

EXPECTED_IDS = {
    *(f"e5_delta_wall_{m}" for m in ("min", "max")),
    *(f"e5_overhead_pct_{m}" for m in ("min", "max")),
    *(
        f"e5_cost_per_input_{tag}_ms{x}"
        for tag in ("small", "1mib")
        for x in ("", "_ci_lo", "_ci_hi")
    ),
    "e5_clewoff_session_s_min",
    "e5_clewoff_session_s_max",
    "e5_verify_per_claim_min",
    "e5_verify_per_claim_max",
    "e5_verify_slowest_s",
    "e5_verify_slowest_runs",
    "e5_verify_slowest_files",
    "e5_verify_matched_nodes_min",
    "e5_verify_matched_nodes_max",
    "e5_verify_matched_fastest_runs",
    "e5_verify_matched_ratio",
    "e5_n_repeats",
    "e5_target_overhead_pct",
    "e5_clew_version_overhead",
    "e5_clew_version_verify",
    "e5_ci_level_pct",
    "e5_payload_small_kib",
    "e5_payload_large_mib",
}

#: docs/dev-runs/2026-11-19-rebuild-clew031.md ("E5 overhead on 0.31.0") and
#: docs/dev-runs/2026-11-18-e5-cost.md ("Verification cost per claim")
DOC_VALUES = {
    "e5_delta_wall_min": "0.73",
    "e5_delta_wall_max": "0.78",
    "e5_overhead_pct_min": "16.5",
    "e5_overhead_pct_max": "35.2",
    "e5_clewoff_session_s_min": "2.50",
    "e5_clewoff_session_s_max": "4.66",
    "e5_verify_per_claim_min": "0.40",
    "e5_verify_per_claim_max": "0.52",
    "e5_verify_slowest_s": "21.9",
    "e5_verify_slowest_runs": "101",
    "e5_verify_slowest_files": "1101",
    # the matched-slice table of 2026-11-18-e5-cost.md: synthetic slices of
    # 1002-1202 nodes, 0.57 s (1 run) to 21.91 s (101 runs) above the floor
    "e5_verify_matched_nodes_min": "1002",
    "e5_verify_matched_nodes_max": "1202",
    "e5_verify_matched_fastest_runs": "1",
    "e5_verify_matched_ratio": "38",
    # "5 repeats per cell" (2026-11-18-e5-cost.md, Limits; E5_REPEATS=5)
    "e5_n_repeats": "5",
    "e5_target_overhead_pct": "10",
    "e5_clew_version_overhead": "0.31.0",
    "e5_clew_version_verify": "0.26.0",
    # the run design (_cost_eval._synth.SIZES, float64) and the producer's CI_LEVEL
    "e5_ci_level_pct": "95",
    "e5_payload_small_kib": "1",
    "e5_payload_large_mib": "1",
}


@pytest.fixture(scope="module")
def summary():
    s, _, _ = read_summary(str(SUMMARY_PATH), SPEC.name)
    return s


@pytest.fixture(scope="module")
def rendered(summary):
    return {c.claim_id: (c.value(summary), c.context_for(summary)) for c in SPEC.claims}  # fmt: skip


@pytest.fixture(scope="module")
def archived_groups(summary):
    run_dir = Path(summary["provenance"]["overhead_run_dir"])
    if not run_dir.is_dir():
        pytest.skip(f"archived E5 overhead run not on this host: {run_dir}")
    from scripts._cost_eval import _overhead, _report

    return _report.group_units(_overhead.collect(run_dir))


# ---------------------------------------------------------------- (a) claims
def test_the_spec_mints_exactly_the_e5_claim_ids(rendered):
    # Arrange
    expected = EXPECTED_IDS
    # Act
    ids = set(rendered)
    # Assert
    assert ids == expected


@pytest.mark.parametrize("claim_id", sorted(EXPECTED_IDS))
def test_each_claim_value_is_a_plain_number(rendered, claim_id):
    # Arrange
    value, _ = rendered[claim_id]
    # Act
    ok = bool(PLAIN_VALUE.match(value))
    # Assert
    assert ok, f"{claim_id}: {value!r} is not a plain number"


@pytest.mark.parametrize("claim_id", sorted(EXPECTED_IDS))
def test_each_claim_has_a_dev_context(rendered, claim_id):
    # Arrange
    _, context = rendered[claim_id]
    # Act
    labelled = context.startswith(("[dev", "[study plan"))
    # Assert
    assert labelled, f"{claim_id}: context {context!r} does not say what material it is"


def test_the_producer_names_the_evidence_directory():
    # Arrange
    source = (REPO / SPEC.producer).read_text()
    # Act
    named = f'"{SPEC.name}"' in source
    # Assert
    assert named


@pytest.mark.parametrize("claim_id", sorted(DOC_VALUES))
def test_headline_value_matches_the_dev_run_doc(rendered, claim_id):
    # Arrange
    expected = DOC_VALUES[claim_id]
    # Act
    value, _ = rendered[claim_id]
    # Assert
    assert value == expected


@pytest.mark.parametrize("size, doc_ms", [("small", 1.9), ("large", 3.6)])
def test_the_hand_derivation_is_reproduced_in_code(summary, size, doc_ms):
    # Arrange
    endpoint_s = summary["per_input"][size]["endpoint_medians_s"]
    # Act
    ms = round(1e3 * endpoint_s, 1)
    # Assert
    assert ms == doc_ms


# ---------------------------------------------------------------- (b) the fit
def _design_units(slope_on=0.003, slope_off=0.002, fixed=0.7, base=5.0):
    """Two conditions x three input counts x four repeats; the repeats deviate
    by +-0.01 s symmetrically, so the least-squares coefficients are exact."""
    units = []
    for n in (10, 100, 1_000):
        for cond, on in (("noclew", 0), ("full", 1)):
            mean = base + fixed * on + slope_off * n + slope_on * n * on
            units += [
                {"n_inputs": n, "cond": cond, "wall_s": mean + d}
                for d in (0.01, -0.01, 0.01, -0.01)
            ]
    return units


@pytest.fixture(scope="module")
def design_fit():
    return e5.fit_per_input_cost(_design_units(), reps=500, seed=1)


def test_fit_recovers_the_per_input_cost(design_fit):
    # Arrange
    true_slope = 0.003
    # Act
    slope = design_fit["slope_s"]
    # Assert
    assert slope == pytest.approx(true_slope, abs=1e-9)


def test_fit_recovers_the_fixed_cost_at_zero_inputs(design_fit):
    # Arrange
    true_fixed = 0.7
    # Act
    b1 = design_fit["b1_s"]
    # Assert
    assert b1 == pytest.approx(true_fixed, abs=1e-6)


def test_fit_bootstrap_interval_covers_the_true_cost(design_fit):
    # Arrange
    true_slope = 0.003
    # Act
    lo, hi = design_fit["ci_lo_s"], design_fit["ci_hi_s"]
    # Assert
    assert lo <= true_slope <= hi


def test_fit_standard_error_is_small_for_small_residuals(design_fit):
    # Arrange
    ceiling = 1e-4
    # Act
    se = design_fit["se_s"]
    # Assert
    assert 0 < se < ceiling


def test_fit_bootstrap_is_seeded():
    # Arrange
    units = _design_units()
    # Act
    a = e5.fit_per_input_cost(units, reps=200, seed=7)
    b = e5.fit_per_input_cost(units, reps=200, seed=7)
    # Assert
    assert (a["ci_lo_s"], a["ci_hi_s"]) == (b["ci_lo_s"], b["ci_hi_s"])


def test_fit_rejects_a_design_without_two_input_counts():
    # Arrange
    units = [u for u in _design_units() if u["n_inputs"] == 100]
    # Act
    call = lambda: e5.fit_per_input_cost(units, reps=10)
    # Assert
    with pytest.raises(ValueError, match="rank-deficient"):
        call()


@pytest.mark.parametrize("size", ["small", "large"])
def test_refit_of_the_archived_units_matches_the_committed_summary(summary, archived_groups, size):  # fmt: skip
    # Arrange
    committed = summary["per_input"][size]
    keys = ("slope_s", "se_s", "ci_lo_s", "ci_hi_s")
    # Act
    fit = e5.fit_per_input_cost(e5.per_input_units(archived_groups, size))
    # Assert
    assert [fit[k] for k in keys] == pytest.approx([committed[k] for k in keys], rel=1e-9)  # fmt: skip
