"""Per-claim provenance summary from the agent's clew DB (if any).

For each claim in ``claims.json`` we attempt a ``clew.chain(<answer>)``
lookup against the per-capsule clew store (canonical
``.scitex/clew/runtime/clew.db``; legacy ``db.sqlite`` layouts also
accepted — resolution shared with ``._dag.find_clew_db``). We never
raise on missing deps: a missing clew DB or unimportable ``clew``
package produces ``status=no_db`` / ``status=no_module`` rows so the
provenance summary file always has a known shape.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ._dag import find_clew_db


def _load_claims(claims_path: Path) -> list[dict]:
    try:
        blob = json.loads(claims_path.read_text())
    except Exception:
        return []
    if isinstance(blob, list):
        return [c for c in blob if isinstance(c, dict)]
    if isinstance(blob, dict):
        for key in ("claims", "results", "answers"):
            v = blob.get(key)
            if isinstance(v, list):
                return [c for c in v if isinstance(c, dict)]
    return []


def _try_import_clew():
    """Return (module, name) for the first available clew query module."""
    try:
        import clew  # noqa: WPS433

        return clew, "clew"
    except Exception:
        pass
    try:
        import scitex_clew as clew  # noqa: WPS433

        return clew, "scitex_clew"
    except Exception:
        return None, ""


def _safe_chain(clew_mod, answer: Any) -> dict[str, Any]:
    """Best-effort chain lookup. Returns a single row dict."""
    fn = getattr(clew_mod, "chain", None) or getattr(clew_mod, "trace", None)
    if fn is None or not callable(fn):
        return {
            "chain_length": None,
            "root_file": None,
            "status": "no_chain_fn",
        }
    try:
        chain = fn(answer)
    except Exception as exc:  # noqa: BLE001
        return {
            "chain_length": None,
            "root_file": None,
            "status": "broken",
            "error": repr(exc),
        }
    if chain is None:
        return {
            "chain_length": 0,
            "root_file": None,
            "status": "broken",
        }
    # Tolerate a list-like or an object with .nodes / .root.
    nodes = chain
    if hasattr(chain, "nodes"):
        nodes = getattr(chain, "nodes")
    try:
        n = len(nodes)
    except TypeError:
        n = None
    root = None
    if hasattr(chain, "root"):
        try:
            root = str(getattr(chain, "root"))
        except Exception:  # noqa: BLE001
            root = None
    elif isinstance(nodes, (list, tuple)) and nodes:
        first = nodes[0]
        if isinstance(first, dict):
            root = first.get("file") or first.get("path")
        else:
            root = str(first)
    return {
        "chain_length": n,
        "root_file": root,
        "status": "ok",
    }


def summarise_provenance(
    capsule_rundir: Path,
    claims_path: Path | None,
) -> dict[str, Any]:
    """Build a per-claim provenance summary dict for one capsule.

    Shape::

        {
          "status": "ok|no_db|no_module|no_claims",
          "claims": [
            {"question": "...", "chain_length": N|None,
             "root_file": "...|None", "status": "ok|broken|..." },
            ...
          ]
        }
    """
    if claims_path is None or not claims_path.exists():
        return {"status": "no_claims", "claims": []}
    claims = _load_claims(claims_path)
    if not claims:
        return {"status": "no_claims", "claims": []}
    db_path = find_clew_db(capsule_rundir)
    if db_path is None:
        return {
            "status": "no_db",
            "claims": [
                {
                    "question": c.get("question"),
                    "chain_length": None,
                    "root_file": None,
                    "status": "no_db",
                }
                for c in claims
            ],
        }
    clew_mod, mod_name = _try_import_clew()
    if clew_mod is None:
        return {
            "status": "no_module",
            "claims": [
                {
                    "question": c.get("question"),
                    "chain_length": None,
                    "root_file": None,
                    "status": "no_module",
                }
                for c in claims
            ],
        }
    # Some clew APIs need the DB pointed at via env or open(). Try a
    # ``connect`` / ``open`` shim first; if unsupported, fall through to
    # bare chain() calls.
    for opener_name in ("open", "connect", "use_db"):
        opener = getattr(clew_mod, opener_name, None)
        if callable(opener):
            try:
                opener(str(db_path))
            except Exception:
                pass
            break
    rows = []
    for c in claims:
        ans = c.get("answer")
        row = _safe_chain(clew_mod, ans)
        row["question"] = c.get("question")
        rows.append(row)
    return {
        "status": "ok",
        "clew_module": mod_name,
        "claims": rows,
    }


def write_provenance_summary(
    capsule_rundir: Path,
    claims_path: Path | None,
    out_path: Path,
) -> dict[str, Any]:
    """Compute + write ``provenance_summary.json``."""
    summary = summarise_provenance(capsule_rundir, claims_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2, default=str))
    return summary
