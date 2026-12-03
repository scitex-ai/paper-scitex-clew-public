"""scripts._sac_runner completion + stop: DONE, the closing turn in Hermes'
transcript, SAC's outcome record, and the driver's neutral git identity.

Real SQLite stores in Hermes' ``messages`` layout and real files; nothing
is mocked.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from scripts._sac_runner._collect import outcome_status
from scripts._sac_runner._completion import last_message, turn_ended, wait_for_done
from scripts._sac_runner._proc import GIT_ID


def _hermes_db(path: Path, rows: list[tuple[str, str | None, float]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, role TEXT, finish_reason TEXT, timestamp REAL)")  # fmt: skip
    con.executemany("INSERT INTO messages (role, finish_reason, timestamp) VALUES (?, ?, ?)", rows)  # fmt: skip
    con.commit()
    con.close()
    return path


def test_last_message_reads_the_newest_transcript_row(tmp_path):
    # Arrange
    db = _hermes_db(tmp_path / "h" / "state.db", [("user", None, 1.0), ("assistant", "stop", 2.0)])  # fmt: skip
    # Act
    got = last_message(db, scratch=tmp_path / "scratch")
    # Assert
    assert got == {"role": "assistant", "finish_reason": "stop", "timestamp": 2.0}


def test_turn_has_not_ended_while_a_tool_call_is_pending():
    # Arrange
    msg = {"role": "assistant", "finish_reason": "tool_calls", "timestamp": 10.0}
    # Act
    got = turn_ended(msg, since=5.0)
    # Assert
    assert got is False


def test_a_reply_that_stopped_before_done_is_not_the_closing_turn():
    # Arrange
    msg = {"role": "assistant", "finish_reason": "stop", "timestamp": 4.0}
    # Act
    got = turn_ended(msg, since=5.0)
    # Assert
    assert got is False


def test_wait_returns_at_the_closing_turn_not_after_a_fixed_settle(tmp_path):
    # Arrange: DONE exists and the transcript already shows the closing reply
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "DONE").write_text("done\n")
    home = tmp_path / "home"
    _hermes_db(home / "state.db", [("assistant", "stop", time.time() + 1)])
    # Act
    got = wait_for_done(
        wt,
        [home],
        deadline=time.time() + 30,
        turn_end_max_s=20,
        poll_s=0.1,
        scratch=tmp_path / "s",
    )
    # Assert
    assert (got["reason"], got["turn_ended"], got["settle_s"] < 5) == (
        "done",
        True,
        True,
    )


def test_wait_without_a_closing_turn_is_bounded_and_says_so(tmp_path):
    # Arrange
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "DONE").write_text("done\n")
    # Act
    got = wait_for_done(wt, [tmp_path / "nohome"], deadline=time.time() + 30, turn_end_max_s=0.5, poll_s=0.1, scratch=tmp_path / "s")  # fmt: skip
    # Assert
    assert (got["reason"], got["turn_ended"]) == ("done", False)


def test_outcome_status_is_read_from_sacs_record(tmp_path):
    # Arrange: SAC's sealed-run dir layout (spec.sandbox)
    run = tmp_path / "sandbox" / "run"
    (run / "out").mkdir(parents=True)
    (run / "out" / "outcome.json").write_text('{"status": "finalized"}\n')
    # Act
    got = (outcome_status(run), outcome_status(tmp_path / "absent"))
    # Assert
    assert got == ("finalized", None)


def test_driver_commits_under_a_neutral_identity():
    # Arrange
    ident = " ".join(GIT_ID)
    # Act
    roles = [w for w in ("solver", "reader", "pscl") if w in ident]
    # Assert
    assert roles == []
