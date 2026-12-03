"""No-harm / manipulation-check evidence and its claim spec.

(a) every claim of EXPERIMENTS_NOHARM renders a non-empty plain value from the
committed data/paper_noharm/summary.json;
(b) the producer's own computations (the composite manipulation predicate and
the per-project comparison) on real archived run records and on small tables.
No mocks.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest
from scripts._register_claims._spec_helpers import rendered
from scripts._register_claims._specs_noharm import EXPERIMENTS_NOHARM
from scripts.paper.summarise_noharm import (
    manipulation_took,
    parse_cell,
    per_arm_project,
    projects_differing,
)

REPO = Path(__file__).resolve().parents[2]
EVIDENCE = REPO / "data" / "paper_noharm"
BATCH2 = Path("/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-18-batch2")
PLAIN = re.compile(r"^\d+(\.\d+)?(/\d+)?$")
(SPEC,) = EXPERIMENTS_NOHARM
EXPECTED_IDS = {
    "noharm_acc_a0",
    "noharm_acc_a3",
    "noharm_n_projects",
    "noharm_n_repeats",
    "noharm_n_projects_differing",
    "manip_check_a3",
    "manip_check_a0",
}
ACTIVE_BASE = {"research_code_as_scripts": True, "sessions_ok": 1, "uses_stx_io": True}


@pytest.fixture(scope="module")
def summary():
    with open(EVIDENCE / "summary.json") as f:  # stx-allow: STX-IO006
        return json.load(f)  # stx-allow: STX-IO006


@pytest.fixture(scope="module")
def csv_table():
    with open(
        EVIDENCE / "noharm_per_project.csv", newline=""
    ) as f:  # stx-allow: STX-IO006
        rows = list(csv.DictReader(f))
    for r in rows:
        r["correct"] = int(r["correct"])
        r["n_questions"] = int(r["n_questions"])
    return per_arm_project(rows)


def test_spec_declares_every_claim_id():
    # Arrange
    claims = SPEC.claims
    # Act
    ids = {c.claim_id for c in claims}
    # Assert
    assert ids == EXPECTED_IDS


def test_producer_names_the_evidence_dir():
    # Arrange
    producer = REPO / SPEC.producer
    # Act
    source = producer.read_text()
    # Assert
    assert SPEC.name in source


@pytest.mark.parametrize("claim", SPEC.claims, ids=lambda c: c.claim_id)
def test_claim_renders_a_plain_value(claim, summary):
    # Arrange
    s = summary
    # Act
    value = rendered(claim.value(s))
    # Assert
    assert PLAIN.match(value), (claim.claim_id, value)


@pytest.mark.parametrize("claim", SPEC.claims, ids=lambda c: c.claim_id)
def test_claim_has_a_context(claim, summary):
    # Arrange
    s = summary
    # Act
    context = claim.context_for(s)
    # Assert
    assert context.startswith("[dev")


@pytest.mark.parametrize("arm", ["A0", "A3"])
def test_csv_reproduces_arm_accuracy(arm, csv_table, summary):
    # Arrange
    cells = csv_table[arm].values()
    # Act
    rendered = f"{sum(p['correct'] for p in cells)}/{sum(p['n_q'] for p in cells)}"
    # Assert
    assert rendered == summary[f"acc_{arm.lower()}"]


def test_csv_reproduces_projects_differing(csv_table, summary):
    # Arrange
    table = csv_table
    # Act
    differing = projects_differing(table)
    # Assert
    assert differing == summary["projects_differing"]


def test_projects_differing_finds_only_the_unequal_project():
    # Arrange
    rows = [
        {"arm": "A0", "project": "p1", "correct": 2, "n_questions": 3},
        {"arm": "A3", "project": "p1", "correct": 2, "n_questions": 3},
        {"arm": "A0", "project": "p2", "correct": 3, "n_questions": 3},
        {"arm": "A3", "project": "p2", "correct": 1, "n_questions": 3},
    ]
    # Act
    differing = projects_differing(per_arm_project(rows))
    # Assert
    assert differing == ["p2"]


def test_parse_cell_splits_arm_project_repeat():
    # Arrange
    cell = "A3-p4-r1"
    # Act
    parsed = parse_cell(cell)
    # Assert
    assert parsed == ("A3", "p4", 1)


@pytest.mark.skipif(
    not BATCH2.is_dir(), reason="archived batch-2 runs not on this host"
)
@pytest.mark.parametrize("cell", ["A3-p1-r1", "A0-p1-r1", "A3-p4-r1"])
def test_manipulation_predicate_on_archived_runs(cell):
    # Arrange
    with open(
        BATCH2 / cell / "evaluation" / "summary.json"
    ) as f:  # stx-allow: STX-IO006
        man = json.load(f)["manipulation"]  # stx-allow: STX-IO006
    # Act
    took = manipulation_took(
        {
            "research_code_as_scripts": man["research_code_as_scripts"],
            "sessions_ok": man["n_successful_session_runs"],
            "uses_stx_io": man["uses_stx_io"],
            "capture_states": man["clew_capture_states"],
        }
    )
    # Assert: A3 wrote SciTeX-form code (A3-p4-r1 too: killed at the budget,
    # but its sessions ran under the active audit hook); A0 recorded nothing.
    assert took is cell.startswith("A3")


@pytest.mark.parametrize(
    "check, expected",
    [
        ({**ACTIVE_BASE, "capture_states": {"active": 3}}, True),
        ({**ACTIVE_BASE, "capture_states": {}}, False),
        ({**ACTIVE_BASE, "capture_states": {"active": 2, "absent": 1}}, False),
        ({**ACTIVE_BASE, "sessions_ok": 0, "capture_states": {"active": 1}}, False),
        ({**ACTIVE_BASE, "uses_stx_io": False, "capture_states": {"active": 1}}, False),
    ],
)
def test_manipulation_predicate_requires_every_condition(check, expected):
    # Arrange
    record = check
    # Act
    took = manipulation_took(record)
    # Assert
    assert took is expected


# EOF
