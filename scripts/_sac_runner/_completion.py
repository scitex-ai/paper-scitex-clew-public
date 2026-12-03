"""Step 4 of _driver: when is a sealed run finished?

DONE in the agent's worktree (the finish protocol makes it the agent's last
write), then the agent's closing turn in Hermes' transcript. The reply that
follows DONE is still one model call whose usage Hermes records when the
turn ends, so the driver waits for that turn's end (at most
``turn_end_max_s``) and then stops at once; SAC's outcome record is awaited
by ``_collect.stop_agent``.

This replaced a wait for the whole Hermes home to be quiet for 30 s, which
never happened and cost the 180 s cap on every unit (live pilot 2026-11-19,
F5).
"""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

from . import _layout as L

DONE_FILE = "DONE"
_LAST_MSG = (
    "SELECT role, finish_reason, timestamp FROM messages ORDER BY id DESC LIMIT 1"
)


def last_message(state_db: Path, scratch: Path | None = None) -> dict | None:
    """Hermes' newest transcript row, read from a COPY of its live store
    (``state.db`` + WAL; never opened in place while Hermes writes it)."""
    if not state_db.is_file():
        return None
    scratch = scratch or L.ROOT
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        for suffix in ("", "-wal"):
            src = state_db.with_name(state_db.name + suffix)
            if src.is_file():
                shutil.copyfile(src, Path(tmp) / f"state.db{suffix}")
        try:
            con = sqlite3.connect(Path(tmp) / "state.db")
            try:
                row = con.execute(_LAST_MSG).fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            return None
    return dict(zip(("role", "finish_reason", "timestamp"), row)) if row else None


def turn_ended(msg: dict | None, since: float) -> bool:
    """The agent's turn is over: its newest row is an assistant reply that
    STOPPED (no pending tool call) at or after ``since``."""
    return bool(msg and msg["role"] == "assistant" and msg["finish_reason"] == "stop"
                and (msg["timestamp"] or 0) >= since)  # fmt: skip


def wait_for_done(
    worktree: Path,
    hermes_homes_: list[Path],
    deadline: float,
    turn_end_max_s: float = 60,
    poll_s: float = 2,
    scratch: Path | None = None,
) -> dict:
    """DONE in the worktree, then the closing turn's end (bounded)."""
    t0 = time.time()
    dbs = [h / "state.db" for h in hermes_homes_]
    while time.time() < deadline:
        done = worktree / DONE_FILE
        if done.is_file():
            t_done = time.time()
            since = done.stat().st_mtime
            ended = False
            while time.time() - t_done < turn_end_max_s:
                if any(turn_ended(last_message(db, scratch), since) for db in dbs):
                    ended = True
                    break
                time.sleep(poll_s)
            return {"reason": "done", "t_done_s": round(t_done - t0, 1),
                    "turn_ended": ended, "settle_s": round(time.time() - t_done, 1)}  # fmt: skip
        time.sleep(poll_s)
    return {"reason": "budget", "t_done_s": None}
