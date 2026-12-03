"""`make verify-paper`'s reader of `clew verify --strict --json` output.

Fixture JSON text only (the shape clew 0.36 prints); no store is opened.
The fixtures are written as literal text, so the test never routes a file
through a recording loader.
"""

from __future__ import annotations

import pytest
from scripts._enforce import _verify_paper

MIXED = """{"exit_code": 13, "exit_name": "NO_LINEAGE", "strict": true, "claims": [
  {"claim_id": "a", "outcome": "OK", "details": []},
  {"claim_id": "b", "outcome": "NO_LINEAGE",
   "details": ["Source file hash matches", "no recorded run"]},
  {"claim_id": "c", "outcome": "OK", "details": []},
  {"claim_id": "d", "outcome": "HASH_MISMATCH",
   "details": ["Source hash mismatch: stored=1, current=2"]}
]}"""
ALL_OK = """{"exit_code": 0, "exit_name": "OK", "strict": true, "claims": [
  {"claim_id": "a", "outcome": "OK", "details": []},
  {"claim_id": "b", "outcome": "OK", "details": []}
]}"""


def _write(tmp_path, text):
    path = tmp_path / "verify.json"
    path.write_text(text)
    return path


@pytest.fixture
def mixed(tmp_path):
    return _verify_paper.load_result(_write(tmp_path, MIXED))


def test_state_table_counts_each_outcome_with_ok_first(mixed):
    # Arrange
    result = mixed
    # Act
    table = _verify_paper.state_table(result)
    # Assert
    assert list(table.items()) == [("OK", 2), ("HASH_MISMATCH", 1), ("NO_LINEAGE", 1)]


def test_non_ok_lists_each_failing_claim_with_clews_last_detail(mixed):
    # Arrange
    result = mixed
    # Act
    rows = _verify_paper.non_ok(result)
    # Assert
    assert rows == [
        {"claim_id": "b", "outcome": "NO_LINEAGE", "reason": "no recorded run"},
        {"claim_id": "d", "outcome": "HASH_MISMATCH",
         "reason": "Source hash mismatch: stored=1, current=2"},
    ]  # fmt: skip


def test_summary_carries_the_exit_code_total_and_states(mixed):
    # Arrange
    result = mixed
    # Act
    s = _verify_paper.summary(result)
    # Assert
    assert (s["exit_code"], s["total"], s["states"]["OK"]) == (13, 4, 2)


def test_main_returns_clews_exit_code(tmp_path):
    # Arrange
    path = _write(tmp_path, MIXED)
    # Act
    code = _verify_paper.main(path)
    # Assert
    assert code == 13


def test_main_passes_an_all_ok_result(tmp_path):
    # Arrange
    path = _write(tmp_path, ALL_OK)
    # Act
    code = _verify_paper.main(path)
    # Assert
    assert code == 0


@pytest.mark.parametrize("text", ["", "{not json", '{"claims": []}', "[]"])
def test_main_fails_on_output_that_is_not_clew_verify_json(tmp_path, text):
    # Arrange
    path = _write(tmp_path, text)
    # Act
    code = _verify_paper.main(path)
    # Assert
    assert code == 1


def test_main_prints_the_state_table(tmp_path, capsys):
    # Arrange
    path = _write(tmp_path, MIXED)
    # Act
    _verify_paper.main(path)
    # Assert
    assert "| `NO_LINEAGE` | 1 |" in capsys.readouterr().out
