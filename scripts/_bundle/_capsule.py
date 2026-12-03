"""Per-capsule artefact collection.

For one capsule under ``<runs_root>/<arm>/<capsule>/`` we copy the
operator-visible materials into ``<bundle_root>/per_capsule/<capsule>/``
and emit a small ``solver_summary.json`` extracted from the agent's
``solver.jsonl`` stream-json output.

Strictly read-only on the source. If a capsule has no ``claims.json``
we record that in a ``_missing/<cap>_status.txt`` file under the
bundle's ``per_capsule/`` dir.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from . import _dag, _provenance


CLAIMS_REL = Path("submission") / "submission.json"


def _read_jsonl_tail(path: Path, n_tail: int = 50) -> list[dict]:
    """Return the LAST ``n_tail`` parseable JSON objects from a JSONL file.

    Streams via simple readlines (the runs we care about are <50 MB).
    """
    if not path.exists():
        return []
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return []
    out: list[dict] = []
    for line in lines[-n_tail * 4 :]:  # generous slack for non-JSON lines
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out[-n_tail:]


def summarise_solver_log(jsonl_path: Path) -> dict[str, Any]:
    """Extract n_turns, tool calls, exit code from a stream-json solver log."""
    if not jsonl_path.exists():
        return {
            "present": False,
            "n_events": 0,
            "n_assistant_turns": 0,
            "n_tool_use": 0,
            "exit_code": None,
            "result_subtype": None,
        }
    n_events = 0
    n_assistant = 0
    n_tool = 0
    exit_code: int | None = None
    result_subtype: str | None = None
    try:
        with jsonl_path.open(errors="replace") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                n_events += 1
                try:
                    obj = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                ev_type = obj.get("type")
                if ev_type == "assistant":
                    n_assistant += 1
                    # Tool uses live inside message.content[].type=="tool_use"
                    msg = obj.get("message") or {}
                    for c in msg.get("content") or []:
                        if isinstance(c, dict) and c.get("type") == "tool_use":
                            n_tool += 1
                elif ev_type == "result":
                    # Final summary event
                    if "exit_code" in obj:
                        exit_code = obj.get("exit_code")
                    result_subtype = obj.get("subtype") or result_subtype
    except OSError:
        pass
    return {
        "present": True,
        "n_events": n_events,
        "n_assistant_turns": n_assistant,
        "n_tool_use": n_tool,
        "exit_code": exit_code,
        "result_subtype": result_subtype,
    }


def _list_scripts_tree(rundir: Path) -> str:
    """Return a newline-delimited list of files under ``rundir/scripts/``."""
    s = rundir / "scripts"
    if not s.exists() or not s.is_dir():
        return ""
    rows: list[str] = []
    for p in sorted(s.rglob("*")):
        try:
            if p.is_file():
                rows.append(str(p.relative_to(rundir)))
        except OSError:
            continue
    return "\n".join(rows) + ("\n" if rows else "")


def _score_card_for_capsule(
    arm_compare: dict | None,
    arm: str,
    capsule: str,
) -> dict[str, Any]:
    """Build a per-claim score card for ``capsule`` under ``arm``.

    Walks the scorer's per-arm ``per_capsule`` list looking for the
    matching entry. Returns ``{status: "no_score"}`` if the scorer
    output wasn't loaded or the entry is missing.
    """
    if not isinstance(arm_compare, dict):
        return {"status": "no_score"}
    per_arm = arm_compare.get("per_arm") or {}
    arm_block = per_arm.get(arm) or {}
    entries = arm_block.get("per_capsule") or []
    entry = next((e for e in entries if e.get("capsule") == capsule), None)
    if entry is None:
        return {"status": "not_in_scorer", "arm": arm, "capsule": capsule}
    return {"status": "ok", "arm": arm, "capsule": capsule, "scorer_entry": entry}


def collect_capsule(
    runs_root: Path,
    arm: str,
    capsule: str,
    bundle_per_cap_dir: Path,
    *,
    arm_compare: dict | None = None,
) -> dict[str, Any]:
    """Collect one capsule's materials into the bundle.

    Returns a small dict describing what was found (used by the README
    and the manifest).
    """
    rundir = runs_root / arm / capsule
    cap_out = bundle_per_cap_dir / capsule
    cap_out.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "capsule": capsule,
        "arm": arm,
        "source": str(rundir),
        "had_claims": False,
        "had_prompt": False,
        "had_solver_log": False,
        "had_scripts": False,
        "had_clew_db": False,
    }

    claims_src = rundir / CLAIMS_REL
    claims_out = cap_out / "claims.json"
    if claims_src.exists():
        try:
            shutil.copy2(claims_src, claims_out)
            summary["had_claims"] = True
        except OSError as exc:
            (cap_out / "NOT_FOUND.txt").write_text(f"copy error: {exc!r}\n")
    else:
        (cap_out / "NOT_FOUND.txt").write_text(
            f"claims.json missing under {claims_src}\n"
        )

    prompt_src = rundir / "PROMPT.md"
    if prompt_src.exists():
        try:
            shutil.copy2(prompt_src, cap_out / "PROMPT.md")
            summary["had_prompt"] = True
        except OSError:
            pass

    jsonl_src = rundir / "solver.jsonl"
    summary["had_solver_log"] = jsonl_src.exists()
    solver_summary = summarise_solver_log(jsonl_src)
    (cap_out / "solver_summary.json").write_text(json.dumps(solver_summary, indent=2))

    tail = _read_jsonl_tail(jsonl_src, n_tail=50)
    if tail:
        with (cap_out / "solver_tail.jsonl").open("w") as f:
            for obj in tail:
                f.write(json.dumps(obj) + "\n")

    scripts_tree = _list_scripts_tree(rundir)
    if scripts_tree:
        (cap_out / "scripts_tree.txt").write_text(scripts_tree)
        summary["had_scripts"] = True

    # DAG render (best-effort)
    db = _dag.find_clew_db(rundir)
    if db is not None:
        summary["had_clew_db"] = True
        result = _dag.render_dag(db, cap_out, basename="dag")
        _dag.write_dag_status(cap_out, result["status"], result.get("message", ""))
    else:
        _dag.write_dag_status(
            cap_out,
            "no_clew_db",
            f"no clew DB (.scitex/clew/{{runtime/,}}{{clew.db,db.sqlite}}) "
            f"under {rundir}",
        )

    # Provenance summary (best-effort)
    _provenance.write_provenance_summary(
        rundir,
        claims_src if claims_src.exists() else None,
        cap_out / "provenance_summary.json",
    )

    # Score card (per-claim PASS/FAIL/PENDING + ideal if scorer ran)
    score_card = _score_card_for_capsule(arm_compare, arm, capsule)
    (cap_out / "score_card.json").write_text(json.dumps(score_card, indent=2))

    return summary


def record_missing(
    bundle_per_cap_dir: Path,
    capsule: str,
    arm: str,
    reason: str,
) -> Path:
    """Write a per-capsule status file under ``per_capsule/_missing/``."""
    miss_dir = bundle_per_cap_dir / "_missing"
    miss_dir.mkdir(parents=True, exist_ok=True)
    p = miss_dir / f"{capsule}_status.txt"
    p.write_text(f"arm={arm}\ncapsule={capsule}\nreason={reason}\n")
    return p
