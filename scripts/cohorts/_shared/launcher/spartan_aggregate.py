#!/usr/bin/env python3
"""Aggregate Spartan SLURM-array results into a single launch summary.

This is the cohort-A structural rerun's post-processing step. The
SLURM-array dispatcher (spartan_array.sbatch) leaves three sources of
truth per capsule:

1. ``runs/cohort_<x>/<capsule_id>/submission/submission.json``
   The agent's terminal artifact — present iff the capsule completed
   far enough to write it. The cohort-A SOLE artifact the host-side
   verifier consumes (per scripts/cohorts/_shared/prompt.tmpl).

2. ``runs/cohort_<x>/<capsule_id>/data/results/summary.json``
   The agent's self-reported `{n_questions, n_claims, n_source_verified,
   io_mode, iterations, blockers}` — present alongside claims.json
   when the agent reached the end of its stage-3 self-verify pass.

3. ``runs/cohort_<x>/slurm/cap-<task_id>.{out,err}``
   The SLURM task's stdio. Even when (1) and (2) are missing this
   tells us if the failure was at the wrapper level (rc=1 generate.py;
   rc=2 sac agents start; rc=3 sac exited 0 but no claims.json) or
   inside the agent (BLOCKER without claims, time-out, etc).

This aggregator reads all three for each capsule in capsules.txt
and emits a single ``_launch_summary_spartan.json`` mirroring the
shape of ``launch_cohort.py``'s ``_launch_summary.json``.

No capsule is auto-banked. Operator can pass ``--banked <id>``
explicitly (repeatable) to keep a prior result for a specific
capsule. The 2026-06-03 operator-laptop re-smoke for capsule-0201225
ran on Anthropic Claude haiku and is NOT apples-to-apples with the
Spartan Qwen36/LiteLLM backend, so the full Spartan array (-array
1-49) re-runs it from scratch — see PR #77 + PR #78 history.

Run after the sbatch array completes (typically as a dependency job
with ``--dependency=afterany:<array_jobid>``), e.g.:

::

    sbatch --dependency=afterany:$ARRAY_JOBID --wrap "
        $ROOT/scripts/cohorts/_shared/launcher/spartan_aggregate.py \\
            --cohort A
    "

Stdlib only; runs on any Python the compute node has (Spartan's
default ``python3`` is fine).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Per-capsule classification
# ---------------------------------------------------------------------------

# A capsule's status maps to one of these enum-ish values; mirrors the
# `_classify()` taxonomy in launch_cohort.py for downstream tooling that
# may consume both operator-laptop and Spartan summaries interchangeably.

STATUS_BANKED = "banked"        # the pre-Spartan re-smoke result
STATUS_DONE = "started"         # full agent run + claims.json present
STATUS_NO_CLAIMS = "rejected"   # SLURM rc==3 (agent ran but no claims)
STATUS_WRAPPER_FAIL = "error"   # SLURM rc==1 or 2 (pre-agent failure)
STATUS_TIMEOUT = "error"        # SLURM rc==124 / Killed: TIME_LIMIT
STATUS_NO_LOG = "missing"       # array never scheduled (rare)


def _read_summary(summary_path: Path) -> dict[str, Any] | None:
    """Best-effort summary.json read. None if missing/malformed."""
    if not summary_path.is_file():
        return None
    try:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _count_claims(claims_path: Path) -> int | None:
    """Count claim entries in claims.json. None if missing/malformed.

    Tolerant of both canonical (``{capsule_id, cohort, claims: [...]}``)
    and the older flat shapes the verifier still accepts.
    """
    if not claims_path.is_file():
        return None
    try:
        data = json.loads(claims_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if isinstance(data, dict) and isinstance(data.get("claims"), list):
        return len(data["claims"])
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        return len(data["results"])
    if isinstance(data, list):
        return len(data)
    return None


def _slurm_rc(slurm_out: Path) -> int | None:
    """Parse the [array] rc=<n> tail line written by spartan_array.sbatch.

    Falls back to None if the .out file is missing or doesn't contain
    the tail marker (e.g. the task was killed before the wrapper exited).
    """
    if not slurm_out.is_file():
        return None
    try:
        text = slurm_out.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # Search the last 4 KB for the tail marker; cheaper than splitlines().
    tail = text[-4096:]
    for line in reversed(tail.splitlines()):
        # tail line shape: "[array] capsule=... rc=N at <ts>"
        if "[array]" in line and " rc=" in line:
            after = line.split(" rc=", 1)[1]
            try:
                return int(after.split()[0])
            except (ValueError, IndexError):
                return None
    return None


# ---------------------------------------------------------------------------
# Per-capsule row build
# ---------------------------------------------------------------------------

def _classify_capsule(
    capsule_id: str,
    array_task_id: int,
    runs_dir: Path,
    slurm_dir: Path,
    banked_ids: set[str],
) -> dict[str, Any]:
    """One row in the summary's ``rows`` list.

    Mirrors the keys ``launch_cohort.py`` emits + a few Spartan-specific
    additions (``slurm_array_task_id``, ``slurm_rc``).
    """
    capsule_dir = runs_dir / capsule_id
    claims_path = capsule_dir / "submission" / "submission.json"
    summary_path = capsule_dir / "data" / "results" / "summary.json"
    slurm_out = slurm_dir / f"cap-{array_task_id}.out"

    row: dict[str, Any] = {
        "capsule_id": capsule_id,
        "agent_name": f"clew-cohort-a-{capsule_id}",
        "slurm_array_task_id": array_task_id,
    }

    if capsule_id in banked_ids:
        n = _count_claims(claims_path)
        row.update({
            "status": STATUS_BANKED,
            "n_claims": n,
            "slurm_rc": None,
            "error": None,
            "summary": _read_summary(summary_path),
        })
        return row

    rc = _slurm_rc(slurm_out)
    n_claims = _count_claims(claims_path)
    summary = _read_summary(summary_path)

    if rc is None and not claims_path.exists():
        row.update({
            "status": STATUS_NO_LOG,
            "n_claims": None,
            "slurm_rc": None,
            "error": "no slurm log + no claims.json (task may not have started)",
            "summary": None,
        })
        return row

    if rc == 0 and n_claims is not None:
        row.update({
            "status": STATUS_DONE,
            "n_claims": n_claims,
            "slurm_rc": 0,
            "error": None,
            "summary": summary,
        })
        return row

    # All non-zero rc paths land here.
    if rc == 1:
        err = "wrapper failure: generate.py (spec.yaml not produced)"
    elif rc == 2:
        err = "wrapper failure: sac agents start non-zero (check runtime markers)"
    elif rc == 3:
        err = "agent ran but did not write claims.json (probable BLOCKER)"
    elif rc is not None:
        err = f"unexpected rc={rc}"
    else:
        err = "no rc captured; check slurm/cap-*.err"

    status = STATUS_NO_CLAIMS if rc == 3 else STATUS_WRAPPER_FAIL
    row.update({
        "status": status,
        "n_claims": n_claims,
        "slurm_rc": rc,
        "error": err,
        "summary": summary,
    })
    return row


# ---------------------------------------------------------------------------
# Top-level orchestration
# ---------------------------------------------------------------------------

def _default_repo_root() -> Path:
    """``$PAPER_SCITEX_CLEW_ROOT`` env > ``$HOME/proj/paper-scitex-clew``."""
    if env := os.environ.get("PAPER_SCITEX_CLEW_ROOT"):
        return Path(env)
    return Path.home() / "proj" / "paper-scitex-clew"


def _default_punim_root() -> Path:
    """``$CLEW_PUNIM_ROOT`` env > persistent GPFS under punim0264.

    Default changed 2026-06-09 from /data/scratch/... (purged) to
    /data/gpfs/projects/punim0264/$USER/paper-scitex-clew. Any caller
    that explicitly sets CLEW_PUNIM_ROOT to a scratch path raises.
    """
    if env := os.environ.get("CLEW_PUNIM_ROOT"):
        p = Path(env)
        if str(p).startswith("/data/scratch/"):
            raise ValueError(
                f"CLEW_PUNIM_ROOT={env} is on scratch (purged periodically). "
                "Use a GPFS persistent path, e.g. "
                "/data/gpfs/projects/punim0264/$USER/paper-scitex-clew"
            )
        return p
    user = os.environ.get("USER", "unknown")
    return Path("/data/gpfs/projects/punim0264") / user / "paper-scitex-clew"


def aggregate(
    *,
    cohort_letter: str,
    repo_root: Path,
    runs_dir: Path,
    slurm_dir: Path,
    banked_ids: set[str],
) -> dict[str, Any]:
    """Walk the cohort's capsule list + return the summary dict.

    Capsule list is the same ``scripts/cohorts/<x>/capsules.txt`` the
    SLURM array indexes into; line N → ``SLURM_ARRAY_TASK_ID=N``.
    """
    caps_path = repo_root / "scripts" / "cohorts" / _scripts_dir_for(cohort_letter) / "capsules.txt"
    if not caps_path.is_file():
        raise FileNotFoundError(f"capsule list not found: {caps_path}")

    capsule_ids = [
        ln.strip() for ln in caps_path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]

    rows: list[dict[str, Any]] = []
    counts = {
        STATUS_BANKED: 0,
        STATUS_DONE: 0,
        STATUS_NO_CLAIMS: 0,
        STATUS_WRAPPER_FAIL: 0,
        STATUS_NO_LOG: 0,
    }
    for idx, cid in enumerate(capsule_ids, start=1):
        row = _classify_capsule(
            capsule_id=cid,
            array_task_id=idx,
            runs_dir=runs_dir,
            slurm_dir=slurm_dir,
            banked_ids=banked_ids,
        )
        rows.append(row)
        counts[row["status"]] = counts.get(row["status"], 0) + 1

    return {
        "cohort": cohort_letter,
        "ts": datetime.now(timezone.utc).isoformat(),
        "host": os.environ.get("SLURMD_NODENAME") or os.uname().nodename,
        "runs_dir": str(runs_dir),
        "slurm_dir": str(slurm_dir),
        "n_total": len(capsule_ids),
        "n_banked": counts[STATUS_BANKED],
        "n_started": counts[STATUS_DONE],
        "n_rejected": counts[STATUS_NO_CLAIMS],
        "n_error": counts[STATUS_WRAPPER_FAIL],
        "n_missing": counts[STATUS_NO_LOG],
        "rows": rows,
    }


def _scripts_dir_for(cohort_letter: str) -> str:
    """Map cohort letter -> scripts/cohorts/<x>/ subdir name."""
    return {
        "A": "a_corebench",
        "B": "b_bixbench",
        "C": "c_biomysterybench",
    }[cohort_letter.upper()]


def _build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="spartan_aggregate",
        description=(
            "Aggregate Spartan SLURM-array results into a single launch "
            "summary JSON. Reads claims.json + summary.json + slurm/*.out "
            "per capsule, builds a row, emits _launch_summary_spartan.json."
        ),
    )
    p.add_argument("--cohort", required=True, help="Cohort letter (A/B/C).")
    p.add_argument("--arm", default="scitex", choices=["scitex", "plain"],
                   help=("Paired-arm wave to aggregate (default: "
                         "scitex). Each arm's runs land under "
                         "<runs-root>/cohort_<x>_<arm>/<capsule>/ so the "
                         "two waves don't clobber each other (see "
                         "spartan_one_capsule.sh's RUNS_COHORT)."))
    p.add_argument("--repo-root", type=Path, default=None,
                   help=("SIF-/local-visible project root the aggregator "
                         "reads (capsules.txt). Default $PAPER_SCITEX_CLEW_ROOT "
                         "or $HOME/proj/paper-scitex-clew."))
    p.add_argument("--runs-dir", type=Path, default=None,
                   help=("Per-capsule outputs dir. Default "
                         "<CLEW_PUNIM_ROOT>/runs/cohort_<lower>/ where "
                         "CLEW_PUNIM_ROOT defaults to "
                         "/data/gpfs/projects/punim0264/$USER/paper-scitex-clew "
                         "(persistent GPFS — scratch banned 2026-06-09)."))
    p.add_argument("--slurm-dir", type=Path, default=None,
                   help=("SLURM per-task stdio dir. Default "
                         "<runs-dir>/slurm/."))
    p.add_argument("--banked", action="append", default=[],
                   help=("Capsule id to mark as 'banked' (prior result "
                         "that's apples-to-apples with the current "
                         "backend; not re-run by the Spartan array). "
                         "Repeatable. No default banking — the ywata-note-"
                         "win re-smoke of capsule-0201225 (Anthropic "
                         "haiku) doesn't match the Spartan Qwen36/LiteLLM "
                         "backend, so the array re-runs it from scratch "
                         "under --array=1-49 (PR #77 + #78)."))
    p.add_argument("--out", type=Path, default=None,
                   help=("Where to write the summary. Default "
                         "<runs-dir>/_launch_summary_spartan.json."))
    p.add_argument("--print", action="store_true",
                   help="Also print the summary to stdout.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_argparser().parse_args(argv)
    cohort = args.cohort.upper()
    if cohort not in {"A", "B", "C"}:
        raise SystemExit(f"unknown cohort '{args.cohort}'; expected A/B/C")

    repo_root = (args.repo_root or _default_repo_root()).resolve()
    punim_root = _default_punim_root().resolve()
    # Per-arm runs dir keeps scitex / plain output separate. Matches
    # spartan_one_capsule.sh's RUNS_COHORT layout (cohort_<x>_<arm>/).
    runs_dir = (
        args.runs_dir
        or punim_root / "runs" / f"cohort_{cohort.lower()}_{args.arm}"
    ).resolve()
    slurm_dir = (args.slurm_dir or runs_dir / "slurm").resolve()
    out_path = (
        args.out
        or runs_dir / f"_launch_summary_spartan_{args.arm}.json"
    ).resolve()

    # Banked-set: ONLY whatever the operator passes via --banked. No
    # default cohort-A entry — the 2026-06-03 operator-laptop re-smoke
    # was on Anthropic Claude haiku and doesn't match the Spartan
    # Qwen36/LiteLLM backend (apples-to-apples requirement; PR #77
    # documented the v0 baseline). The full Spartan array re-runs
    # capsule-0201225 from scratch under Qwen36 (--array=1-49, not
    # --array=2-49). Operator can still pass `--banked capsule-XXX`
    # explicitly to re-include any prior result that DOES match the
    # current backend.
    banked = set(args.banked)

    summary = aggregate(
        cohort_letter=cohort,
        repo_root=repo_root,
        runs_dir=runs_dir,
        slurm_dir=slurm_dir,
        banked_ids=banked,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(summary, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(
        f"[spartan_aggregate] wrote {out_path}  "
        f"(total={summary['n_total']} "
        f"banked={summary['n_banked']} "
        f"started={summary['n_started']} "
        f"rejected={summary['n_rejected']} "
        f"error={summary['n_error']} "
        f"missing={summary['n_missing']})",
        file=sys.stderr,
    )
    if args.print:
        print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# EOF
