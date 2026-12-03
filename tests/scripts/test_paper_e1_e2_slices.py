"""E1/E2 development claims: committed evidence renders, producer helpers hold.

(a) Every claim of EXPERIMENTS_E1_E2 renders a non-empty plain value from the
    committed data/paper_e1_e2_slices/summary.json, and the values equal the
    numbers the dev-run records report (docs/dev-runs/2026-11-19-rebuild-
    clew030.md, -clew031.md). The bootstrap-CI claims (not in those records)
    bracket their estimates and their parameters equal config/BOOTSTRAP.yaml.
(b) The producer's own code (per-claim table, pooling, config unwrap, mean/sd)
    agrees with the instrument on one real archived directory. The archive test
    is skipped when /scratch is not mounted. No store is opened.
"""

from __future__ import annotations

import json
import statistics as st
from pathlib import Path

import pandas as pd
import pytest
import yaml

from scripts._batch_eval import _minimality as mn
from scripts._register_claims._core import Ctx
from scripts._register_claims._spec_helpers import rendered
from scripts._register_claims._specs_e1_e2 import EXPERIMENTS_E1_E2
from scripts.paper.summarise_e1_e2_slices import (
    SIZE_CI_KEYS,
    bootstrap_kwargs,
    compute_e2_intervals,
    mean_sd,
    per_claim_rows,
    pool_minimality,
    pooled_fraction,
    unwrap_namespace,
)

REPO = Path(__file__).resolve().parents[2]
CTX = Ctx(str(REPO))
(SPEC,) = EXPERIMENTS_E1_E2
SUMMARY = Path(CTX.data_dir) / SPEC.name / "summary.json"
ARCHIVE = Path("/scratch/ywatanabe/paper-scitex-clew-runs/e2-minimality-batch2-clew030")
REAL_DIR = "cur-A3-p3-r1"

#: values as the dev-run records print them
DOC_VALUES = {
    "e1_recall_mean": "0.92",
    "e1_recall_sd": "0.10",
    "e1_precision_mean": "0.99",
    "e1_precision_sd": "0.03",
    "e1_n_runs": "12",
    "e1_n_projects": "4",
    "e2_sufficiency": "51/51",
    "e2_n_infeasible": "12",
    "e2_minimality": "256/270",
    "e2_minimality_frac": "0.95",
    "e2_unnecessary_input": "11",
    "e2_unnecessary_code": "3",
    "e2_size_files_median": "0.167",
    "e2_size_files_all_median": "0.143",
    "e2_size_bytes_median": "0.385",
    "e2_size_bytes_noinputs_median": "0.00276",
    "e2_target_sufficiency_pct": "95",
    "e2_target_minimality_pct": "90",
    "e2_target_size_bytes_pct": "10",
}


#: estimates that carry a bootstrap CI (``<key>_ci_lower`` / ``_ci_upper``)
CI_ESTIMATES = ("e2_minimality_frac", *SIZE_CI_KEYS)
CI_PARAM_CLAIMS = ("e2_ci_level_pct", "e2_ci_n_resamples")


def _boot_config():
    # Plain yaml, not stx.io: no session here and no store may be opened.
    path = REPO / "config" / "BOOTSTRAP.yaml"
    return yaml.safe_load(path.read_text())["BOOTSTRAP"]  # stx-allow: STX-IO010


def _read_json(path):
    with open(path) as f:  # stx-allow: STX-IO006
        return json.load(f)  # stx-allow: STX-IO006


@pytest.fixture(scope="module")
def summary():
    return _read_json(SUMMARY)


@pytest.fixture(scope="module")
def real_runs():
    if not ARCHIVE.is_dir():
        pytest.skip("archived dev run not mounted")
    ev = ARCHIVE / REAL_DIR / "evaluation"
    return {
        REAL_DIR: {
            "summary": _read_json(ev / "summary.json"),
            "minimality": _read_json(ev / "minimality.json"),
        }
    }


def test_producer_source_names_the_evidence_dir():
    # Arrange
    src_path = REPO / SPEC.producer
    # Act
    src = src_path.read_text()
    # Assert
    assert SPEC.name in src


@pytest.mark.parametrize("claim", SPEC.claims, ids=lambda c: c.claim_id)
def test_claim_renders_a_plain_non_empty_value(claim, summary):
    # Arrange
    forbidden = set("%\\$")
    # Act
    value = rendered(claim.value(summary))
    # Assert
    assert value.strip() and not forbidden & set(value)


@pytest.mark.parametrize("claim", SPEC.claims, ids=lambda c: c.claim_id)
def test_claim_context_marks_development_material(claim, summary):
    # Arrange
    marker = "[dev, clew 0.30.0, batch-2 A3 replay]"
    # Act
    context = claim.context_for(summary)
    # Assert
    assert context.startswith(marker)


def test_rendered_claims_equal_the_dev_run_records(summary):
    # Arrange
    claims = SPEC.claims
    # Act
    shown = {
        c.claim_id: rendered(c.value(summary))
        for c in claims
        if c.claim_id in DOC_VALUES
    }
    # Assert
    assert shown == DOC_VALUES


def test_claims_beyond_the_records_are_exactly_the_ci_claims():
    # Arrange
    expected = {
        f"{k}_ci_{side}" for k in CI_ESTIMATES for side in ("lower", "upper")
    } | set(CI_PARAM_CLAIMS)
    # Act
    extra = {c.claim_id for c in SPEC.claims} - set(DOC_VALUES)
    # Assert
    assert extra == expected


@pytest.mark.parametrize("key", CI_ESTIMATES)
def test_committed_ci_brackets_its_estimate(summary, key):
    # Arrange
    lo, hi = summary[f"{key}_ci_lower"], summary[f"{key}_ci_upper"]
    # Act
    estimate = summary[key]
    # Assert
    assert lo <= estimate <= hi


def test_committed_ci_parameters_equal_the_config(summary):
    # Arrange
    boot = _boot_config()
    # Act
    got = (
        summary["e2_ci_seed"],
        summary["e2_ci_n_resamples"],
        summary["e2_ci_level_pct"],
        summary["e2_ci_method"],
    )
    # Assert
    assert got == (
        boot["SEED"],
        boot["N_RESAMPLES"],
        pytest.approx(100 * boot["CONFIDENCE"]),
        boot["METHOD"],
    )


def test_pooled_fraction_is_ratio_of_sums_not_mean_of_ratios():
    # Arrange
    necessary, decided = [1, 9], [2, 10]
    # Act
    out = pooled_fraction(necessary, decided)
    # Assert
    assert out == pytest.approx(10 / 12)


def _synthetic(sufficient):
    n = len(sufficient)
    l1 = pd.DataFrame(
        {
            "feasible": [True] * n,
            "sufficient": sufficient,
            "n_necessary": [3.0, 2.0, 4.0, 5.0, 1.0, 2.0][:n],
            "n_decided": [3.0, 3.0, 4.0, 6.0, 2.0, 2.0][:n],
        }
    )
    P = {k: [0.1, 0.2, 0.15, 0.3, 0.05, 0.4][:n] for k in SIZE_CI_KEYS.values()}
    boot = {"SEED": 1, "N_RESAMPLES": 200, "CONFIDENCE": 0.9, "METHOD": "percentile"}
    return P, l1, boot


def test_intervals_record_no_ci_when_every_claim_is_sufficient():
    # Arrange
    P, l1, boot = _synthetic([True] * 6)
    # Act
    ci = compute_e2_intervals(P, l1, boot)
    # Assert
    assert ci["e2_sufficiency_frac"]["interval"] is None


def test_intervals_are_seeded_and_bracket_the_estimates():
    # Arrange
    P, l1, boot = _synthetic([True, False, True, True, False, True])
    # Act
    first, second = compute_e2_intervals(P, l1, boot), compute_e2_intervals(P, l1, boot)
    # Assert
    assert first == second and all(
        r["ci_lower"] <= r["estimate"] <= r["ci_upper"] for r in first.values()
    )


def test_bootstrap_kwargs_map_the_config_keys():
    # Arrange
    boot = _boot_config()
    # Act
    kw = bootstrap_kwargs(boot)
    # Assert
    assert kw == {
        "seed": boot["SEED"],
        "n_resamples": boot["N_RESAMPLES"],
        "confidence": boot["CONFIDENCE"],
        "method": boot["METHOD"],
    }


@pytest.mark.parametrize(
    "cfg, expected",
    [
        ({"T": {"T": {"E2": 1}}}, {"E2": 1}),
        ({"T": {"E2": 1}}, {"E2": 1}),
        ({"T": {"T": 1, "U": 2}}, {"T": 1, "U": 2}),
    ],
)
def test_unwrap_namespace_strips_only_a_same_name_wrapper(cfg, expected):
    # Arrange
    name = "T"
    # Act
    out = unwrap_namespace(cfg, name)
    # Assert
    assert out == expected


def test_mean_sd_drops_none_and_uses_sample_sd():
    # Arrange
    xs = [1.0, 0.5, None, 0.75]
    # Act
    out = mean_sd(xs)
    # Assert
    assert out == (0.75, pytest.approx(st.stdev([1.0, 0.5, 0.75])), 3)


def test_per_claim_rows_cover_every_claim_and_level(real_runs):
    # Arrange
    m = real_runs[REAL_DIR]["minimality"]
    # Act
    rows = per_claim_rows(real_runs)
    # Assert
    assert len(rows) == len(m["claims"]) * len(mn.LEVELS)


@pytest.mark.parametrize("lvl", mn.LEVELS)
def test_per_claim_necessity_sums_equal_the_instrument(real_runs, lvl):
    # Arrange
    direct = mn.summarize(real_runs[REAL_DIR]["minimality"])[lvl]
    # Act
    mine = [r for r in per_claim_rows(real_runs) if r["level"] == int(lvl)]
    got = (
        sum(r["n_necessary"] or 0 for r in mine),
        sum(r["n_decided"] or 0 for r in mine),
    )
    # Assert
    assert got == (direct["necessary"], direct["decided"])


@pytest.mark.parametrize("lvl", mn.LEVELS)
def test_pooled_minimality_equals_the_instrument_on_one_dir(real_runs, lvl):
    # Arrange
    direct = mn.summarize(real_runs[REAL_DIR]["minimality"])[lvl]
    # Act
    pooled = pool_minimality(real_runs)[lvl]
    # Assert
    assert (pooled["necessary"], pooled["files_vs_raw_neither"]) == (
        direct["necessary"],
        direct["files_vs_raw_neither"],
    )


def test_per_claim_ratio_is_slice_over_raw_of_its_count_columns(real_runs):
    # Arrange
    rows = [
        r for r in per_claim_rows(real_runs) if r["files_vs_raw_neither"] is not None
    ]
    # Act
    recomputed = [r["slice_files_neither"] / r["raw_files_neither"] for r in rows]
    # Assert
    assert [r["files_vs_raw_neither"] for r in rows] == pytest.approx(recomputed)


# EOF
