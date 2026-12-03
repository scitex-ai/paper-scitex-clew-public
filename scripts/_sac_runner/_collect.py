"""Stop, collection and SAC outcome of one sealed run (steps 5-6 of _driver)."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

from scripts._runner._files import read_json
from scripts._runner._run import RunError

from . import _layout as L
from ._proc import _last_json, _run, sac

#: Hermes profile entries safe to collect (secrets live in .env / auth / pools).
COLLECT = (
    "sessions",
    "logs",
    "state.db",
    "state.db-wal",  # Hermes keeps the live session rows in the WAL
    "state.db-shm",
    "config.yaml",
    "stx-gate/stx_gate.jsonl",
)


# -- 5. collection ------------------------------------------------------------
def sac_run_dir(name: str) -> Path:
    """SAC's current sealed-run dir for ``name`` (spec.sandbox; SAC >= 0.40.0)."""
    return L.RUNTIME_DIR / name / "sandbox" / "run"


def hermes_homes(name: str, root: Path) -> list[Path]:
    """The host backing of the agent's $HERMES_HOME: the sealed run's fresh
    $HOME (kept after stop because spec.sandbox.run.after is ``archive``)."""
    del root
    return [sac_run_dir(name) / "home" / ".hermes"]


def collect_hermes(homes: list[Path], dest: Path) -> dict[str, str]:
    """Copy the safe profile entries; for each, the backing it came from."""
    got = {}
    for rel in COLLECT:
        for home in homes:
            src = home / rel
            if src.is_dir():
                shutil.copytree(src, dest / rel, symlinks=True, dirs_exist_ok=True)
            elif src.is_file():
                (dest / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest / rel)
            else:
                continue
            got[rel] = str(home)
    return got


def hermes_usage(state_db: Path) -> dict | None:
    """Token / cost / end columns of Hermes' ``sessions`` table (whatever it has)."""
    if not state_db.is_file():
        return None
    con = sqlite3.connect(f"file:{state_db}?mode=ro", uri=True)
    try:
        cols = [r[1] for r in con.execute("PRAGMA table_info(sessions)")]
        if not cols:
            return None
        rows = [dict(zip(cols, r)) for r in con.execute("SELECT * FROM sessions")]
    finally:
        con.close()
    keep = [
        c
        for c in cols
        if any(
            k in c
            for k in ("token", "cost", "model", "end", "started", "message_count", "id")
        )
    ]
    sessions = [{c: r.get(c) for c in keep} for r in rows]
    totals = {
        c: sum(r.get(c) or 0 for r in rows)
        for c in cols
        if "token" in c
        and all(isinstance(r.get(c), (int, float, type(None))) for r in rows)
    }
    return {"sessions": sessions, "token_totals": totals}


def outcome_status(run_dir: Path) -> str | None:
    """``status`` of SAC's outcome record of a sealed run dir (None: no record)."""
    path = run_dir / "out" / "outcome.json"
    return (read_json(path) or {}).get("status") if path.is_file() else None


def stop_agent(
    name: str,
    log: Path,
    drain_s: float = 300,
    finalize_wait_s: float = 120,
    poll_s: float = 2,
) -> dict:
    """ONE ``sac agents stop --drain-timeout drain_s``, then wait on SAC's
    outcome record.

    SAC >= 0.40.1 finalizes ``outcome.json`` (exit with ``stopped_by: sac``,
    tool calls, files, token usage) on every stop, also when its pane
    teardown check fails or is slow under load (the layers are then kept,
    ``layers.deferred``). SAC 0.40.0 finalized only after a verified
    teardown, so the driver used to repeat the stop up to 3x (live pilot
    2026-11-19, F1); that repeat is gone.

    SAC refuses to stop a Hermes agent whose turn is still running (an A3
    agent nudged on by its finish gate after DONE, live pilot 2, F11); the
    drain lets that turn finish, bounded. A stop SAC still refuses is
    reported (``rc``, ``outcome_status: running``) and not waited on; the
    driver's ``sac agents delete`` then tears the agent down and
    ``complete_outcome`` derives the outcome's parts, marked.
    """
    t0 = time.time()
    rc = sac("agents", "stop", name, "-y", "--drain-timeout", str(int(drain_s)),
             log=log, check=False, timeout=int(drain_s) + 600).returncode  # fmt: skip
    status = outcome_status(sac_run_dir(name))
    while rc == 0 and status != "finalized" and time.time() - t0 < finalize_wait_s:
        time.sleep(poll_s)
        status = outcome_status(sac_run_dir(name))
    return {"attempts": 1, "rc": rc, "drain_s": drain_s, "finalized": status == "finalized",
            "outcome_status": status, "stop_to_final_s": round(time.time() - t0, 1)}  # fmt: skip


_DERIVE_PY = """
import json, sys
from pathlib import Path
from scitex_agent_container._sandbox._outcome import hermes_transcript, hermes_usage
db, scratch = Path(sys.argv[1]), Path(sys.argv[2])
print(json.dumps({"transcript": hermes_transcript(db, scratch), "usage": hermes_usage(db)}))
"""


def derive_outcome(out_dir: Path, log: Path) -> dict | None:
    """SAC's OWN transcript/usage readers applied to the collected Hermes
    ``state.db``, for a run whose outcome SAC did not finalize."""
    db = out_dir / "hermes" / "state.db"
    if not db.is_file():
        return None
    argv = [
        str(L.SAC_PY),
        "-I",
        "-c",
        _DERIVE_PY,
        str(db),
        str(out_dir / ".derive-tmp"),
    ]
    got = _last_json(_run(argv, env=L.sac_env(), log=log, timeout=300).stdout)
    tr = got["transcript"] or {}
    return {
        "tool_calls": tr or {"available": False, "reason": "no transcript in the collected state.db"},
        "files": {"read": tr.get("files_read"), "read_source": tr.get("source")},
        "token_usage": got["usage"],
        "derived_by": "driver: SAC's _sandbox._outcome.hermes_transcript/hermes_usage on the collected "
                      "state.db (SAC's stop did not finalize the outcome)",
    }  # fmt: skip


def complete_outcome(out_dir: Path, result: dict, log: Path) -> None:
    """Add the derived parts to ``result['sac_outcome']`` when SAC left it
    unfinalized (SAC's own fields are kept; only absent ones are added)."""
    rec = result.get("sac_outcome")
    if not rec or rec.get("status") == "finalized":
        return
    try:
        derived = derive_outcome(out_dir, log)
    except (RunError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        # called from the driver's `finally`: never lose result.json over it
        rec["derive_error"] = f"{type(exc).__name__}: {exc}"
        return
    if derived:
        result["sac_outcome"] = {**derived, **{k: v for k, v in rec.items() if k not in derived}}  # fmt: skip
