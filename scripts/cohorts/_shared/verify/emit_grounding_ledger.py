#!/usr/bin/env python3
"""Post-step grounding-ledger emitter for cohort capsule runs.

Runs after ``spartan_one_capsule.sh`` returns rc=0 (capsule completed,
submission.json written), alongside ``render_dag.py``. Reads the
PERSISTED per-capsule Clew ledger and writes the sorted list of
ROW-LEVEL grounded claim_ids to ``submission/grounded_claim_ids.json``
so the aggregate scorer + the completeness check (missing/orphan vs
submission_ids) can read per-claim grounding DIRECTLY, instead of
INFERRING it from gate-acceptance.

# Why this exists

The signed cohort-A grounding was auditable only at the gate-accept
level: the per-capsule Clew ledger was on disk, but nothing distilled
the row-level ``grounded`` flag into a run-dir artefact the scorer
reads. This step closes that gap.

# Persistence note (verified 2026-07-04)

The Clew ledger is ALREADY persisted on GPFS: the solver's cwd inside
the container is ``/workdir``, which apptainer binds to the PERSISTENT
GPFS capsule run dir (``${RUNS_COHORT}/${CAPSULE_ID}``). Clew resolves
its store to ``{project_root}/.scitex/clew/...`` walking up from cwd, so
``/workdir/.scitex/clew/{runtime/,}{clew.db,claims.json}`` lands on
GPFS via the bind and survives container/node teardown. Confirmed on
the signed capsule-009 run (then still the legacy ``db.sqlite`` name):
``.scitex/clew/runtime/{db.sqlite,claims.json}`` present post-teardown;
scitex-clew ≥0.10 writes the fleet-canonical ``clew.db`` instead.

The node-local ``/tmp/${USER}-sac-state/.../state.db`` is the
scitex-agent-container ORCHESTRATION db (runs / file_hashes /
verification_results), NOT the Clew CLAIMS ledger, and is not read by
``grounded_claim_ids`` — so it is intentionally NOT copied here.

``rescue_node_local_ledger`` remains as a defensive safety-net: if a
future layout ever writes the Clew ledger somewhere node-local
(``$SCITEX_CLEW_DB_PATH`` / a nested project root under the run dir),
it is copied into the canonical ``.scitex/clew/runtime/`` path BEFORE
the ledger is computed. In the verified-current layout it is a no-op.

# Behaviour contract

- Always exits 0 (the wrapper must NOT fail on ledger failure — the
  capsule's submission.json + claims are the load-bearing artefacts).
- Always writes ``grounding_ledger_status.txt`` with one of:
    - ``ledger_written``  — grounded_claim_ids.json present
    - ``no_ledger``       — no Clew db / claims.json under the run dir
    - ``error``           — unexpected failure; details in the message
- Ledger source, in order (first that works wins):
    1. ``scitex_clew.grounded_claim_ids(workdir=<run-dir>)`` — the
       0.14.0+ primitive, when the host-side clew exposes it.
    2. ``<run-dir>/.scitex/clew/{runtime/,}claims.json`` — the
       persisted per-claim export (``grounded`` bool per claim).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any


# ----------------------------------------------------------------------
# Ledger location — mirrors render_dag.find_clew_db's search order so the
# two post-steps resolve the SAME persisted store.
# ----------------------------------------------------------------------
def find_clew_db(capsule_rundir: Path) -> Path | None:
    """Locate the persisted Clew sqlite (canonical clew.db preferred).

    Order: runtime/clew.db (canonical, scitex-clew ≥0.10), then the
    legacy runtime/db.sqlite and flat-layout names.
    """
    for cand in (
        capsule_rundir / ".scitex" / "clew" / "runtime" / "clew.db",
        capsule_rundir / ".scitex" / "clew" / "runtime" / "db.sqlite",
        capsule_rundir / ".scitex" / "clew" / "clew.db",
        capsule_rundir / ".scitex" / "clew" / "db.sqlite",
    ):
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def find_clew_claims_json(capsule_rundir: Path) -> Path | None:
    """Locate the persisted per-claim export (runtime/ preferred)."""
    for cand in (
        capsule_rundir / ".scitex" / "clew" / "runtime" / "claims.json",
        capsule_rundir / ".scitex" / "clew" / "claims.json",
    ):
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def rescue_node_local_ledger(capsule_rundir: Path) -> dict[str, Any]:
    """Defensive copy-out: normalise a node-local Clew ledger onto GPFS.

    No-op in the verified-current layout (the ledger is already under the
    GPFS-bound run dir). Acts only if the canonical run-dir path holds NO
    db/claims but a node-local candidate does — then copies the db +
    claims.json into ``<run-dir>/.scitex/clew/runtime/`` so
    ``grounded_claim_ids`` / claims.json resolution finds them.

    Candidates (first existing wins):
      1. ``$SCITEX_CLEW_DB_PATH`` (+ sibling claims.json) — clew's own
         explicit-store override.
    Returns a status dict {copied: bool, source: str|None, dest: str|None}.
    """
    import os

    if find_clew_db(capsule_rundir) or find_clew_claims_json(capsule_rundir):
        return {"copied": False, "source": None, "dest": None}

    env_db = os.environ.get("SCITEX_CLEW_DB_PATH")
    src_db = Path(env_db) if env_db else None
    if not (src_db and src_db.is_file() and src_db.stat().st_size > 0):
        return {"copied": False, "source": None, "dest": None}

    dest_dir = capsule_rundir / ".scitex" / "clew" / "runtime"
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_db, dest_dir / "clew.db")
    src_claims = src_db.with_name("claims.json")
    if src_claims.is_file() and src_claims.stat().st_size > 0:
        shutil.copy2(src_claims, dest_dir / "claims.json")
    return {
        "copied": True,
        "source": str(src_db),
        "dest": str(dest_dir / "clew.db"),
    }


# ----------------------------------------------------------------------
# Ledger computation.
# ----------------------------------------------------------------------
def _grounded_ids_via_primitive(capsule_rundir: Path) -> list[str] | None:
    """Try the scitex_clew.grounded_claim_ids(workdir=...) primitive.

    Returns the sorted ids, or None if the primitive is unavailable /
    unusable in this env (host-side clew may predate 0.14.0).
    """
    try:
        import scitex_clew  # noqa: F401
    except Exception:
        return None
    fn = getattr(scitex_clew, "grounded_claim_ids", None)
    if not callable(fn):
        return None
    try:
        ids = fn(workdir=str(capsule_rundir))
    except TypeError:
        try:
            ids = fn(str(capsule_rundir))
        except Exception:
            return None
    except Exception:
        return None
    try:
        return sorted(str(i) for i in ids)
    except Exception:
        return None


def _claim_ids_from_claims_json(claims_json: Path) -> tuple[list[str], list[str]]:
    """Return (grounded_ids, all_ids) sorted, read from claims.json.

    A claim is grounded when its ``grounded`` flag is truthy (the
    ``scitex_clew.export_claims_json`` schema, ``schema_version`` 1.x).
    """
    data = json.loads(claims_json.read_text())
    claims = data.get("claims")
    if isinstance(claims, dict):
        claims = list(claims.values())
    if not isinstance(claims, list):
        return [], []
    grounded: list[str] = []
    every: list[str] = []
    for c in claims:
        if not isinstance(c, dict):
            continue
        cid = c.get("claim_id") or c.get("id")
        if cid is None:
            continue
        cid = str(cid)
        every.append(cid)
        if c.get("grounded"):
            grounded.append(cid)
    return sorted(grounded), sorted(every)


def compute_grounded_ledger(capsule_rundir: Path) -> dict[str, Any]:
    """Compute the grounded-claim-id ledger for a capsule run dir.

    Returns a dict:
      - status: 'ledger_written' | 'no_ledger' | 'error'
      - source: 'grounded_claim_ids' | 'claims_json' | None
      - grounded_claim_ids: sorted list[str]
      - all_claim_ids: sorted list[str] (for the completeness check)
      - grounded_count / claims_count: ints
      - message: explanation
    """
    claims_json = find_clew_claims_json(capsule_rundir)
    db = find_clew_db(capsule_rundir)
    if claims_json is None and db is None:
        return {
            "status": "no_ledger",
            "source": None,
            "grounded_claim_ids": [],
            "all_claim_ids": [],
            "grounded_count": 0,
            "claims_count": 0,
            "message": (
                "no .scitex/clew/{runtime/,}claims.json or db.sqlite "
                f"under {capsule_rundir}"
            ),
        }

    # all_claim_ids comes from claims.json when present (the primitive
    # returns only the grounded subset).
    all_ids: list[str] = []
    if claims_json is not None:
        try:
            _, all_ids = _claim_ids_from_claims_json(claims_json)
        except Exception:
            all_ids = []

    primitive_ids = _grounded_ids_via_primitive(capsule_rundir)
    if primitive_ids is not None:
        return {
            "status": "ledger_written",
            "source": "grounded_claim_ids",
            "grounded_claim_ids": primitive_ids,
            "all_claim_ids": all_ids,
            "grounded_count": len(primitive_ids),
            "claims_count": len(all_ids) or len(primitive_ids),
            "message": "via scitex_clew.grounded_claim_ids(workdir=...)",
        }

    if claims_json is not None:
        try:
            grounded_ids, all_ids = _claim_ids_from_claims_json(claims_json)
        except Exception as exc:
            return {
                "status": "error",
                "source": "claims_json",
                "grounded_claim_ids": [],
                "all_claim_ids": [],
                "grounded_count": 0,
                "claims_count": 0,
                "message": f"failed to parse {claims_json}: {exc!r}",
            }
        return {
            "status": "ledger_written",
            "source": "claims_json",
            "grounded_claim_ids": grounded_ids,
            "all_claim_ids": all_ids,
            "grounded_count": len(grounded_ids),
            "claims_count": len(all_ids),
            "message": f"derived from {claims_json.name} (grounded flag)",
        }

    # db exists but no claims.json and no primitive — cannot derive
    # row-level grounding without the export or the 0.14.0 primitive.
    return {
        "status": "no_ledger",
        "source": None,
        "grounded_claim_ids": [],
        "all_claim_ids": [],
        "grounded_count": 0,
        "claims_count": 0,
        "message": (
            "db.sqlite present but no claims.json export and no "
            "scitex_clew.grounded_claim_ids primitive available"
        ),
    }


def write_ledger(out_dir: Path, capsule_rundir: Path, ledger: dict[str, Any]) -> Path:
    """Write grounded_claim_ids.json into out_dir; return its path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "capsule": capsule_rundir.name,
        "source": ledger.get("source"),
        "grounded_count": ledger.get("grounded_count", 0),
        "claims_count": ledger.get("claims_count", 0),
        "grounded_claim_ids": ledger.get("grounded_claim_ids", []),
        "all_claim_ids": ledger.get("all_claim_ids", []),
    }
    p = out_dir / "grounded_claim_ids.json"
    p.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return p


def write_status(out_dir: Path, status: str, message: str = "") -> Path:
    """Write a human-readable grounding_ledger_status.txt."""
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "grounding_ledger_status.txt"
    body = f"{status}\n{message}\n" if message else f"{status}\n"
    p.write_text(body)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="emit_grounding_ledger",
        description=(
            "Emit the sorted row-level grounded claim_ids of a capsule "
            "run into submission/grounded_claim_ids.json as a post-step "
            "after sac success."
        ),
    )
    parser.add_argument(
        "--capsule-rundir",
        type=Path,
        required=True,
        help=(
            "The capsule's writable run directory (the workdir bind "
            "source) — typically "
            "$CLEW_RUNS_SCRATCH/cohort_<x>_<arm>/<capsule_id>. Used to "
            "locate .scitex/clew/{runtime/,}claims.json."
        ),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help=(
            "Directory to write grounded_claim_ids.json / "
            "grounding_ledger_status.txt into. Typically "
            "<capsule-rundir>/submission so the operator + scorer see "
            "the ledger alongside submission.json."
        ),
    )
    args = parser.parse_args(argv)

    try:
        rescue = rescue_node_local_ledger(args.capsule_rundir)
        ledger = compute_grounded_ledger(args.capsule_rundir)
    except Exception as exc:  # never fail the wrapper
        write_status(args.out_dir, "error", f"unexpected: {exc!r}")
        print(f"[emit_grounding_ledger] error: {exc!r}", file=sys.stderr)
        return 0

    if ledger["status"] == "ledger_written":
        write_ledger(args.out_dir, args.capsule_rundir, ledger)

    msg = ledger["message"]
    if rescue.get("copied"):
        msg = f"{msg}; rescued node-local ledger from {rescue['source']}"
    write_status(args.out_dir, ledger["status"], msg)
    print(
        f"[emit_grounding_ledger] {ledger['status']}: {msg}; "
        f"grounded={ledger['grounded_count']}/{ledger['claims_count']}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
