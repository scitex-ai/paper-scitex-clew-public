"""Whole-paper ``clew verify --strict``: the state table and its verdict.

``make verify-paper`` runs ``clew verify --strict --json`` against the private
store (after ``$(STORE_GUARD)``) and saves clew's JSON. This module reads that
file and prints

* the state table (clew outcome -> number of claims),
* one line per claim that is not ``OK``, with clew's reason,

and returns clew's own exit code, so the target fails exactly when clew does.
Nothing here re-classifies a claim: the outcomes are clew's. A file that is
not clew's verify JSON (empty, truncated, another command's output) is an
error, never a pass.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from ._common import read_source

OK = "OK"


class VerifyOutputError(ValueError):
    """The file is not a ``clew verify --json`` result."""


def load_result(path: Path) -> dict:
    text = read_source(Path(path))
    try:
        result = json.loads(text)  # stx-allow: STX-IO006 (clew CLI output, not data)
    except json.JSONDecodeError as exc:
        raise VerifyOutputError(f"{path}: not JSON ({exc})") from exc
    if not isinstance(result, dict) or not {"exit_code", "claims"} <= set(result):
        raise VerifyOutputError(f"{path}: no exit_code/claims: not clew verify --json")
    return result


def state_table(result: dict) -> dict[str, int]:
    """``outcome -> claims``, from the per-claim outcomes (sorted, OK first)."""
    counts = Counter(c["outcome"] for c in result["claims"])
    return dict(sorted(counts.items(), key=lambda kv: (kv[0] != OK, kv[0])))


def non_ok(result: dict) -> list[dict]:
    """``{claim_id, outcome, reason}`` for every claim clew did not pass."""
    out = []
    for c in result["claims"]:
        if c["outcome"] == OK:
            continue
        details = c.get("details") or []
        out.append(
            {
                "claim_id": c["claim_id"],
                "outcome": c["outcome"],
                "reason": details[-1] if details else "",
            }
        )
    return out


def summary(result: dict) -> dict:
    return {
        "exit_code": result["exit_code"],
        "exit_name": result.get("exit_name"),
        "strict": result.get("strict"),
        "total": len(result["claims"]),
        "states": state_table(result),
        "not_ok": non_ok(result),
    }


def render(s: dict) -> str:
    lines = [
        f"clew verify --strict: {s['exit_name']} (exit {s['exit_code']}), "
        f"{s['total']} claim(s)",
        "",
        "| state | claims |",
        "|---|---|",
        *(f"| `{k}` | {v} |" for k, v in s["states"].items()),
    ]
    if s["not_ok"]:
        lines += ["", "not OK:"]
        lines += [
            f"  {c['claim_id']}: {c['outcome']}: {c['reason']}" for c in s["not_ok"]
        ]
    return "\n".join(lines)


def main(path: Path, as_json: bool = False) -> int:
    """Print the table (or the summary JSON) and return clew's exit code."""
    try:
        result = load_result(path)
    except VerifyOutputError as exc:
        print(f"[verify-paper] ERROR {exc}")
        return 1
    s = summary(result)
    # stdout of a repo check, not a data file; stx.io would record a run in
    # the store being verified (same reason as the hook's stdin JSON).
    print(json.dumps(s, indent=2) if as_json else render(s))  # stx-allow: STX-IO006
    return int(s["exit_code"])
