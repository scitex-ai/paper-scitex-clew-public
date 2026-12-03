"""scripts._fault_eval._claims: E3 re-scored per REGISTERED claim.

Nothing is mocked: the scorer runs on real inventory / plan / verify
structures (the shapes ``clew verify --strict --json`` and the E3 build
write), and ``claims_summary`` on a real output tree written to disk.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts._fault_eval.__main__ import claims_summary
from scripts._fault_eval._claims import (
    CORRECT_CONTRACT,
    CORRECT_UNCHECKABLE,
    MISS,
    OTHER,
    UNCHANGED_VALUE,
    affected,
    expected,
    judge,
    raw_values,
    score_project,
    search_result,
    state,
    value_unchanged,
)
from scripts._fault_eval._faults import Graph
from scripts._runner._files import write_json

P = "/work/project"


def _inventory() -> dict:
    """data/in.csv -> run A (a.py) -> a_out/mid.csv -> run B (b.py) -> b_out/out.json.
    c1 (with locator) stands on out.json; c2 (no locator) on mid.csv."""
    e = lambda s, t, k: {"source": s, "target": t, "kind": k}  # noqa: E731
    sl1 = {"runs": ["A", "B"], "files": [{"path": f"{P}/data/in.csv"}, {"path": f"{P}/a_out/mid.csv"},
                                         {"path": f"{P}/b_out/out.json"}],
           "edges": [e(f"file:{P}/data/in.csv", "run:A", "input"), e("run:A", f"file:{P}/a_out/mid.csv", "output"),
                     e(f"file:{P}/a_out/mid.csv", "run:B", "input"), e("run:B", f"file:{P}/b_out/out.json", "output")]}  # fmt: skip
    sl2 = {"runs": ["A"], "files": [{"path": f"{P}/data/in.csv"}, {"path": f"{P}/a_out/mid.csv"}],
           "edges": [e(f"file:{P}/data/in.csv", "run:A", "input"), e("run:A", f"file:{P}/a_out/mid.csv", "output")]}  # fmt: skip
    runs = [{"session_id": "A", "script_path": f"{P}/a.py"}, {"session_id": "B", "script_path": f"{P}/b.py"}]  # fmt: skip
    claims = [{"claim_id": "c1", "claim_value": "0.42", "value": 0.42, "source_file": f"{P}/b_out/out.json",
               "source_keys": {".": {"pointer": "/v"}}, "status": "verified"},
              {"claim_id": "c2", "claim_value": "best: Round 2", "value": "Round 2",
               "source_file": f"{P}/a_out/mid.csv", "source_keys": None, "status": "verified"}]  # fmt: skip
    base = {"json": {"claims": [{"claim_id": "c1", "outcome": "OK"},
                                {"claim_id": "c2", "outcome": "VALUE_UNCHECKED",
                                 "details": ["value[.]: value Round 2 unchecked: no source_keys and ambiguous: "
                                             "2 locations in mid.csv match (/a, /b) — declare source_keys"]}]}}  # fmt: skip
    return {"claims": claims, "runs": runs, "slices": {"c1": {"json": sl1}, "c2": {"json": sl2}},
            "verify_strict": base}  # fmt: skip


def _verify(**outcomes) -> dict:
    return {"verify_strict": {"json": {"claims": [{"claim_id": c, "outcome": o} for c, o in outcomes.items()]}}}  # fmt: skip


@pytest.mark.parametrize("outcome, want", [("OK", "supported"), ("VALUE_UNCHECKED", "not checkable"),
                                           ("NO_LINEAGE", "no evidence graph"),
                                           ("HASH_MISMATCH", "not supported (HASH_MISMATCH)")])  # fmt: skip
def test_state_maps_each_per_claim_outcome(outcome, want):
    # Arrange
    o = outcome
    # Act
    got = state(o)
    # Assert
    assert got == want


def test_a_plant_reaches_claims_through_their_slice_or_their_scripts():
    # Arrange
    g = Graph(_inventory())
    # Act
    got = [affected({"node": n}, g) for n in (f"file:{P}/b_out/out.json", f"file:{P}/a_out/mid.csv",
                                              f"file:{P}/a.py", "claim:c2", None)]  # fmt: skip
    # Assert
    assert got == [{"c1"}, {"c1", "c2"}, {"c1", "c2"}, {"c2"}, set()]


def test_an_edited_file_is_a_hash_mismatch_for_its_own_claim_and_stale_downstream():
    # Arrange
    g = Graph(_inventory())
    plant = {"fault": "stale_output", "node": f"file:{P}/a_out/mid.csv"}
    # Act
    got = {cid: expected("stale_output", plant, g.claims[cid]) for cid in ("c1", "c2")}
    # Assert
    assert got == {"c1": {"STALE_LINEAGE"}, "c2": {"HASH_MISMATCH"}}


@pytest.mark.parametrize("fault, outcome, locator, unchanged, want", [
    ("value_transcription", "VALUE_MISMATCH", True, False, CORRECT_CONTRACT),
    ("value_transcription", "VALUE_UNCHECKED", False, False, CORRECT_UNCHECKABLE),
    ("value_transcription", "VALUE_UNCHECKED", True, False, OTHER),
    ("altered_input", "VALUE_UNCHECKED", False, False, OTHER),
    ("value_transcription", "OK", False, False, MISS),
    ("wrong_binding", "OK", False, True, UNCHANGED_VALUE),
])  # fmt: skip
def test_judge_separates_not_checkable_from_a_miss(
    fault, outcome, locator, unchanged, want
):
    # Arrange
    contract = {"VALUE_MISMATCH"} if fault != "altered_input" else {"STALE_LINEAGE"}
    # Act
    got = judge(fault, outcome, contract, locator, unchanged)
    # Assert
    assert got == want


def test_a_twin_cannot_change_a_text_value_but_can_change_a_number():
    # Arrange
    text, num = {"value": "Round 2"}, {"value": 0.42}
    res = {"plant": {"located_value_differs": None}}
    # Act
    got = [value_unchanged("wrong_binding", res, c) for c in (text, num)]
    # Assert
    assert got == [True, False]


def _project() -> tuple[dict, dict]:
    proj = {"key": "run_x", "results": [{"copy_id": "stale_output-0", "status": "scored"},
                                        {"copy_id": "value_transcription-0", "status": "scored"},
                                        {"copy_id": "control_copy-0", "status": "scored"},
                                        {"copy_id": "wrong_binding-0", "status": "plant_failed"}]}  # fmt: skip
    plan = {"copies": [{"copy_id": "stale_output-0", "fault": "stale_output", "node": f"file:{P}/b_out/out.json"},
                       {"copy_id": "value_transcription-0", "fault": "value_transcription", "node": "claim:c2"},
                       {"copy_id": "control_copy-0", "fault": "control_copy", "node": None},
                       {"copy_id": "wrong_binding-0", "fault": "wrong_binding", "node": "claim:c1"}]}  # fmt: skip
    return proj, plan


def test_score_project_judges_reached_claims_and_keeps_the_rest_unchanged():
    # Arrange
    proj, plan = _project()
    verifies = {"stale_output-0": _verify(c1="HASH_MISMATCH", c2="VALUE_UNCHECKED"),
                "value_transcription-0": _verify(c1="OK", c2="VALUE_UNCHECKED"),
                "control_copy-0": _verify(c1="OK", c2="OK")}  # fmt: skip
    # Act
    rows = score_project(proj, plan, _inventory(), verifies)
    # Assert
    got = {(r["copy_id"], r["claim_id"]): r["verdict"] for r in rows}
    assert got == {("stale_output-0", "c1"): CORRECT_CONTRACT, ("stale_output-0", "c2"): "unchanged",
                   ("value_transcription-0", "c1"): "unchanged",
                   ("value_transcription-0", "c2"): CORRECT_UNCHECKABLE,
                   ("control_copy-0", "c1"): "unchanged", ("control_copy-0", "c2"): "changed"}  # fmt: skip


@pytest.mark.parametrize("detail, want", [
    ("value[.]: value 0.5 found at /auc in r.json (unique match by search; pin it with source_keys)",
     "found at exactly one location"),
    ("value[.]: value 0 unchecked: no source_keys and ambiguous: 8 locations in s.json match (/a, /b)",
     "ambiguous (several locations)"),
    ("value[.]: value 3 unchecked: no source_keys and not found in r.json — declare source_keys",
     "not found in r.json"),
    ("Source file missing: /work/project/r.json", "not searched (source missing)"),
])  # fmt: skip
def test_search_result_reads_what_clew_found_without_a_locator(detail, want):
    # Arrange
    details = ["Source file hash matches", detail]
    # Act
    got = search_result(details)
    # Assert
    assert got == want


def test_raw_values_describes_each_registered_claim():
    # Arrange
    inv = _inventory()
    # Act
    md, recs = raw_values({"run_x": inv})
    # Assert
    got = [(r["claim_id"], r["locator"], r["search"], r["state"]) for r in recs]
    assert got == [("c1", "declared", "-", "supported"),
                   ("c2", "none", "ambiguous (several locations)", "not checkable")] and "| json | 1 |" in md  # fmt: skip


def test_claims_summary_rescores_a_kept_output_tree(tmp_path: Path):
    # Arrange
    proj, plan = _project()
    d = tmp_path / "run_x"
    write_json(d / "project.json", proj)
    write_json(d / "plan.json", plan)
    write_json(d / "base" / "plan" / "inventory.json", _inventory())
    for cid, ver in {"stale_output-0": _verify(c1="HASH_MISMATCH", c2="VALUE_UNCHECKED"),
                     "value_transcription-0": _verify(c1="OK", c2="OK"),
                     "control_copy-0": _verify(c1="OK", c2="VALUE_UNCHECKED")}.items():  # fmt: skip
        write_json(d / "copies" / cid / "plan" / "verify.json", ver)
    # Act
    text = claims_summary(tmp_path)
    # Assert
    row = next(
        line for line in text.splitlines() if line.startswith("| value_transcription |")
    )
    assert "| 1 | 1 | 0 | 0 | 0 | 0 | 1 | 0/1 = 0.00 | OK×1 |" in row and (tmp_path / "claims_summary.json").is_file()  # fmt: skip
