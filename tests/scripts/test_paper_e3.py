"""E3 evidence: the committed summary renders every e3_* claim, and the
producer's table parsing reads the instrument's own output correctly.

No store is opened and no producer session runs here.
"""

import json
import sys
from pathlib import Path

import pytest

REPO = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts._register_claims._spec_helpers import rendered
from scripts._register_claims._specs_e3 import EXPERIMENTS_E3
from scripts.paper.summarise_e3_claims import (
    parse_copy_level,
    parse_untouched,
    parse_verdict_row,
)

from scripts._fault_eval._claims import (
    CORRECT_CONTRACT,
    CORRECT_UNCHECKABLE,
    MISS,
    UNCHANGED_VALUE,
    _verdict_row,
    untouched_table,
)
from scripts._fault_eval._faults import FAULTS

SPEC = EXPERIMENTS_E3[0]
EVIDENCE = REPO / "data" / SPEC.name


def _row(project, copy, fault, verdict, outcome, affected=True):
    return {"project": project, "copy_id": copy, "fault": fault, "verdict": verdict,
            "outcome": outcome, "affected": affected, "baseline": "OK"}  # fmt: skip


@pytest.fixture(scope="module")
def summary():
    # Plain json, as the registrar reads it (_core.read_summary): no store.
    with open(EVIDENCE / "summary.json") as f:  # stx-allow: STX-IO006
        return json.load(f)  # stx-allow: STX-IO006


@pytest.fixture(scope="module")
def wrong_binding_counts():
    rows = [
        _row("p1", "wb-0", "wrong_binding", CORRECT_CONTRACT, "VALUE_MISMATCH"),
        _row("p1", "wb-1", "wrong_binding", UNCHANGED_VALUE, "OK"),
        _row("p2", "wb-0", "wrong_binding", CORRECT_UNCHECKABLE, "VALUE_UNCHECKED"),
        _row("p2", "wb-1", "wrong_binding", MISS, "OK"),
    ]
    return parse_verdict_row(_verdict_row("wrong_binding", rows))


@pytest.fixture(scope="module")
def copy_level():
    head = "projects: 3 scored, 1 excluded; seed(s) [7]\n\n"
    rows = [f"| {f} | 1/3 | {i + 1} | 0 / 0 | {i}/{i + 1} = 0.50 | x | x | x | x | x | x | 0 |"
            for i, f in enumerate(FAULTS)]  # fmt: skip
    rows.append("| **controls** (control_copy, control_touch) | 3/3 | 6 | 0 | "
                "false alarms 1/6 = 0.17 | x | x | – | – | – | – | 0 |")  # fmt: skip
    return parse_copy_level(head + "\n".join(rows))


@pytest.mark.parametrize("claim", SPEC.claims, ids=lambda c: c.claim_id)
def test_every_e3_claim_renders_a_plain_non_empty_value(claim, summary):
    # Arrange
    allowed = set("0123456789./")
    # Act
    value = rendered(claim.value(summary))
    # Assert
    assert value and set(value) <= allowed


def test_producer_names_the_evidence_directory():
    # Arrange
    producer = REPO / SPEC.producer
    # Act
    source = producer.read_text()
    # Assert
    assert SPEC.name in source


def test_csv_has_a_row_per_class_plus_all_controls_and_unreached():
    # Arrange
    expected = {
        *FAULTS,
        "all fault classes",
        "controls",
        "other claims in fault copies",
    }
    # Act
    lines = (EVIDENCE / "e3_claim_states.csv").read_text().splitlines()
    # Assert
    assert {line.split(",")[0] for line in lines[1:]} == expected


def test_correct_state_excludes_value_unchanged_from_the_denominator(
    wrong_binding_counts,
):
    # Arrange
    got = wrong_binding_counts
    # Act
    frac = (got["correct"], got["judged"])
    # Assert
    assert frac == (2, 3)


def test_verdict_counts_are_read_from_the_instrument_row(wrong_binding_counts):
    # Arrange
    keys = (
        "correct_contract",
        "correct_not_checkable",
        "value_unchanged",
        "wrong_supported",
    )
    # Act
    got = [wrong_binding_counts[k] for k in keys]
    # Assert
    assert got == [1, 1, 1, 1]


def test_reported_outcomes_are_read_from_the_instrument_row(wrong_binding_counts):
    # Arrange
    expected = {"OK": 2, "VALUE_MISMATCH": 1, "VALUE_UNCHECKED": 1}
    # Act
    got = wrong_binding_counts["reported_outcomes"]
    # Assert
    assert got == expected


def test_untouched_parse_matches_the_instrument_table():
    # Arrange
    rows = [_row("p1", "control_copy-0", "control_copy", "unchanged", "OK", False),
            _row("p1", "control_copy-0", "control_copy", "changed", "HASH_MISMATCH", False)]  # fmt: skip
    # Act
    got = parse_untouched(untouched_table(rows))["controls"]
    # Assert
    assert got == {"copies": 1, "claims": 2, "state_unchanged": 1, "state_changed": 1}


def test_copy_level_parse_reads_detected_over_planted(copy_level):
    # Arrange
    third = FAULTS[2]
    # Act
    got = copy_level["copy"][third]
    # Assert
    assert got == {"planted": 3, "detected": 2}


def test_copy_level_parse_reads_control_false_alarms(copy_level):
    # Arrange
    key = "controls"
    # Act
    got = copy_level["copy"][key]
    # Assert
    assert got == {"planted": 6, "false_alarms": 1}


def test_copy_level_parse_reads_projects_and_seed(copy_level):
    # Arrange
    keys = ("n_projects_scored", "n_projects_excluded", "seeds")
    # Act
    got = [copy_level[k] for k in keys]
    # Assert
    assert got == [3, 1, [7]]
