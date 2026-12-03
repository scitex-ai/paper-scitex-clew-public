"""CLI entry point for the verifier.

Invoked as ``python scripts/cohorts/_shared/verify/verify.py ...`` (the
verify.py shim re-exports ``main`` from this module).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from _constants import COHORT_SLUGS
from _paths import _default_runs_root, _oracle_root, _repo_root
from _runner import _run_cohort, write_summary
from _shape import run_validate_only, write_shape_summary


def _build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="verify",
        description="Out-of-band verifier for SAC capsule runs (PR-VERIFIER, v1).",
    )
    p.add_argument("--cohort", required=True, choices=sorted(COHORT_SLUGS),
                   help="Cohort letter (A/B/C).")
    p.add_argument("--runs-root", type=Path, default=None,
                   help="Directory containing per-capsule run subdirs "
                        "(default $PAPER_SCITEX_CLEW_ROOT/runs/cohort_<lower>/).")
    p.add_argument("--oracle-root", type=Path, default=None,
                   help="Oracle root (default $SCITEX_ORACLES_ROOT, "
                        "= $HOME/.scitex/oracles).")
    p.add_argument("--capsule", default=None,
                   help="Score only this capsule_id (smoke mode).")
    p.add_argument("--out", type=Path, default=None,
                   help="Write the summary here "
                        "(default: <runs-root>/_summary.json).")
    p.add_argument("--repo-root", type=Path, default=None,
                   help="Repo root (default $PAPER_SCITEX_CLEW_ROOT).")
    p.add_argument("--print", action="store_true",
                   help="Also print the summary JSON to stdout.")
    p.add_argument("--validate-only", action="store_true",
                   help="Shape-validate each capsule's claims.json against the "
                        "agent↔verifier contract (docs/CLAIMS_CONTRACT.md) "
                        "WITHOUT consulting the oracle. Writes a separate "
                        "<runs-root>/_shape_summary.json (or --out if given) "
                        "and does not touch _summary.json. Useful for the "
                        "fast iteration loop after the first smoke.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_argparser().parse_args(argv)
    cohort = args.cohort.upper()
    repo_root = args.repo_root or _repo_root()
    oracle_root = args.oracle_root or _oracle_root()
    runs_root = args.runs_root or _default_runs_root(cohort)

    if args.validate_only:
        out = args.out or (runs_root / "_shape_summary.json")
        summary = run_validate_only(
            cohort=cohort,
            runs_root=runs_root,
            only_capsule=args.capsule,
        )
        written = write_shape_summary(summary, out)
        sys.stderr.write(
            f"[verify cohort={cohort} validate-only] "
            f"capsules={summary['n_capsules_total']} "
            f"ok={summary['n_ok']} "
            f"missing={summary['n_missing']} "
            f"malformed={summary['n_malformed']} "
            f"-> {written}\n"
        )
        if args.print:
            json.dump(summary, sys.stdout, indent=2)
            sys.stdout.write("\n")
        return 0

    out = args.out or (runs_root / "_summary.json")

    summary = _run_cohort(
        cohort=cohort,
        runs_root=runs_root,
        oracle_root=oracle_root,
        only_capsule=args.capsule,
        repo_root=repo_root,
    )
    written = write_summary(summary, out)
    sys.stderr.write(
        f"[verify cohort={cohort}] capsules={summary['n_capsules_total']} "
        f"with_claims={summary['n_capsules_with_claims']} "
        f"pass={summary['n_questions_pass']} "
        f"fail={summary['n_questions_fail']} "
        f"pending={summary['n_questions_pending']} "
        f"malformed={summary['n_questions_malformed']} "
        f"-> {written}\n"
    )
    if args.print:
        json.dump(summary, sys.stdout, indent=2)
        sys.stdout.write("\n")
    return 0
