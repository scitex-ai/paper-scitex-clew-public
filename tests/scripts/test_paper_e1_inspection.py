"""E1 read-attribution evidence (scripts/paper/summarise_e1_inspection.py) and its claim spec.

(a) Every claim of EXPERIMENTS_E1_INSPECTION renders a plain number from the
    committed data/paper_e1_inspection/summary.json, and the counts equal the
    inspection document's table (two replays; 5 + 2 missed files).
(b) The producer's checks: a replay without a missed file is refused, and so
    is a replay the inspection document does not name.
(c) The committed counts equal the archived replays' own E1 scores (skipped
    only when the archive is absent on this host).

Nothing is mocked and no store is opened.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from scripts._register_claims._specs_e1_inspection import EXPERIMENTS_E1_INSPECTION
from scripts.paper.summarise_e1_inspection import (
    E1_SCORE,
    replay_counts,
    summarise,
)

REPO = Path(__file__).resolve().parents[2]
(SPEC,) = EXPERIMENTS_E1_INSPECTION
SUMMARY_PATH = REPO / "data" / SPEC.name / "summary.json"
DOC = REPO / "docs" / "dev-runs" / "2026-11-20-e1-read-attribution.md"
PLAIN = re.compile(r"^\d+$")
EXPECTED_IDS = {"e1_n_inspected_replays", "e1_n_inspected_misses"}
#: docs/dev-runs/2026-11-20-e1-read-attribution.md, the "Original TP / FN / FP" column
DOC_VALUES = {"e1_n_inspected_replays": "2", "e1_n_inspected_misses": "7"}


def _read_json(path: Path) -> dict:
    """Plain json, as in the registrar: stx.io's load hook would open a store."""
    with open(path) as f:  # stx-allow: STX-IO006
        return json.load(f)  # stx-allow: STX-IO006


@pytest.fixture(scope="module")
def summary():
    return _read_json(SUMMARY_PATH)


@pytest.fixture(scope="module")
def rendered(summary):
    return {c.claim_id: (c.value(summary), c.context_for(summary)) for c in SPEC.claims}  # fmt: skip


# ---------------------------------------------------------------- (a) claims
def test_the_spec_mints_exactly_the_inspection_claim_ids(rendered):
    # Arrange
    expected = EXPECTED_IDS
    # Act
    ids = set(rendered)
    # Assert
    assert ids == expected


@pytest.mark.parametrize("claim_id", sorted(EXPECTED_IDS))
def test_each_claim_value_is_a_plain_count(rendered, claim_id):
    # Arrange
    value, _ = rendered[claim_id]
    # Act
    ok = bool(PLAIN.match(value))
    # Assert
    assert ok, f"{claim_id}: {value!r} is not a plain count"


@pytest.mark.parametrize("claim_id", sorted(DOC_VALUES))
def test_count_matches_the_inspection_document(rendered, claim_id):
    # Arrange
    expected = DOC_VALUES[claim_id]
    # Act
    value, _ = rendered[claim_id]
    # Assert
    assert value == expected


def test_every_committed_replay_is_named_in_the_inspection_document(summary):
    # Arrange
    text = DOC.read_text()
    # Act
    unnamed = [name for name in summary["per_replay"] if name not in text]
    # Assert
    assert not unnamed


# ---------------------------------------------------------------- (b) checks
def test_a_replay_without_a_missed_file_is_refused():
    # Arrange
    score = {"tp": 3, "fn": 0, "fp": 0}

    # Act
    def call():
        return replay_counts(score, "r")

    # Assert
    with pytest.raises(ValueError, match="no missed file"):
        call()


def test_a_replay_the_document_does_not_name_is_refused():
    # Arrange
    per_replay = {"named": {"tp": 1, "fn": 1, "fp": 0}, "other": {"tp": 1, "fn": 2, "fp": 0}}  # fmt: skip

    # Act
    def call():
        return summarise(per_replay, "the table names only `named`")

    # Assert
    with pytest.raises(ValueError, match="other"):
        call()


def test_summarise_totals_the_missed_files():
    # Arrange
    per_replay = {"a": {"tp": 17, "fn": 5, "fp": 0}, "b": {"tp": 7, "fn": 2, "fp": 0}}
    # Act
    out = summarise(per_replay, "a and b")
    # Assert
    assert (out["n_replays"], out["n_missed"]) == (2, 7)


# ---------------------------------------------------------------- (c) archive
@pytest.fixture(scope="module")
def archived_dirs(summary):
    dirs = [Path(d) for d in summary["provenance"]["replay_dirs"]]
    if not all((d / E1_SCORE).is_file() for d in dirs):
        pytest.skip("archived pilot replays not on this host")
    return dirs


def test_committed_counts_equal_the_archived_e1_scores(summary, archived_dirs):
    # Arrange
    dirs = archived_dirs
    # Act
    archived = {d.name: replay_counts(_read_json(d / E1_SCORE), d.name) for d in dirs}
    # Assert
    assert archived == summary["per_replay"]


# EOF
