"""The paper's eligibility criteria are configs applied by scitex-dataset.

``config/eligibility/*.yaml`` hold the batch-2 criteria; the frozen results
in ``docs/dev-runs/2026-11-19-eligibility-batch2/`` were produced from them by
``make screen-batch2`` (scitex-dataset ``<bench> screen --fetch``). These
tests need no data: they check that each config is valid for the installed
scitex-dataset, that each frozen result was produced by the config as it is
now, and that the frozen results reproduce the verdicts recorded by hand in
``docs/dev-runs/2026-11-18-capsule-batch2.manifest.yaml``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import scitex_io as sio

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "config" / "eligibility"
RESULTS = ROOT / "docs" / "dev-runs" / "2026-11-19-eligibility-batch2"
MANIFEST = ROOT / "docs" / "dev-runs" / "2026-11-18-capsule-batch2.manifest.yaml"
STEMS = ["batch2-v1-corebench", "batch2-v2-corebench", "batch2-v3-corebench",
         "batch2-v3-bixbench"]  # fmt: skip


def _result(stem: str) -> dict:
    return sio.load(str(RESULTS / f"{stem}.json"))


def _recorded() -> dict[str, dict[str, str]]:
    """Recorded label -> "SELECTED" or the excluding rule id, per config."""
    doc = sio.load(str(MANIFEST))

    def verdicts(section: dict) -> dict[str, str]:
        return {k: ("SELECTED" if v.get("verdict") == "SELECTED" else v["rule"])
                for k, v in section.items() if isinstance(v, dict) and k != "near_misses"
                and (v.get("verdict") or v.get("rule"))}  # fmt: skip

    v1 = verdicts(doc["screened_rule_v1"])
    carried = verdicts(doc["amendment_v2"]["carried_verdicts"])
    v2 = {**v1, **carried, **verdicts(doc["screened_rule_v2"])}
    return {
        "batch2-v1-corebench": v1,
        "batch2-v2-corebench": v2,
        "batch2-v3-corebench": verdicts(doc["screened_rule_v3"]["corebench"]),
        "batch2-v3-bixbench": verdicts(doc["screened_rule_v3"]["bixbench"]),
    }


@pytest.mark.parametrize("stem", STEMS)
def test_config_is_valid_for_scitex_dataset(stem):
    # Arrange
    from scitex_dataset.ai_for_science import load_eligibility_config

    path = CONFIGS / f"{stem}.yaml"
    # Act
    cfg = load_eligibility_config(path)
    # Assert
    assert cfg["benchmark"] in ("corebench", "bixbench")


@pytest.mark.parametrize("stem", STEMS)
def test_frozen_result_was_produced_by_the_current_config(stem):
    # Arrange
    from scitex_dataset.ai_for_science import load_eligibility_config

    cfg = load_eligibility_config(CONFIGS / f"{stem}.yaml")
    # Act
    frozen = _result(stem)["config"]
    # Assert
    assert frozen == cfg


@pytest.mark.parametrize("stem", STEMS)
def test_frozen_result_reproduces_every_recorded_verdict(stem):
    # Arrange
    recorded = _recorded()[stem]
    units = {u["label"]: u for u in _result(stem)["units"]}
    # Act
    got = {label: ("SELECTED" if units[label]["verdict"] == "selected"
                   else (units[label]["reason"] or {}).get("rule"))
           for label in recorded}  # fmt: skip
    # Assert
    assert got == recorded


# The v2 record mixes v1 / carried / new verdicts, so its key order is not a walk.
@pytest.mark.parametrize("stem", ["batch2-v1-corebench", "batch2-v3-corebench",
                                  "batch2-v3-bixbench"])  # fmt: skip
def test_frozen_result_walks_candidates_in_the_recorded_order(stem):
    # Arrange
    recorded = list(_recorded()[stem])
    ranked = sorted((u for u in _result(stem)["units"] if u["position"]),
                    key=lambda u: u["position"])  # fmt: skip
    # Act
    order = [u["label"] for u in ranked if u["label"] in recorded]
    # Assert
    assert order == recorded


def test_v3_selection_is_the_final_ready_set():
    # Arrange
    doc = sio.load(str(MANIFEST))
    ready = [doc["final_ready_set"][p]["native_id"] for p in ("p1", "p2", "p3", "p4")]
    # Act
    selected = (_result("batch2-v3-corebench")["selected_labels"]
                + _result("batch2-v3-bixbench")["selected_labels"])  # fmt: skip
    # Assert
    assert selected == ready


@pytest.mark.parametrize("stem", STEMS)
def test_frozen_result_gives_every_unit_a_verdict(stem):
    # Arrange
    units = _result(stem)["units"]
    # Act
    missing = [u["unit_id"] for u in units if not u["verdict"]]
    # Assert
    assert missing == []
