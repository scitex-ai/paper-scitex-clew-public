#!/usr/bin/env python3
"""Register all experiment numbers as manuscript claims.

Reads each data/<exp>/summary.json and calls sw.claim.add(...) with
session_id + output_hash linkage. Then runs sw.claim.render(...) to
regenerate paper/00_shared/claims_rendered.tex.

Idempotent: re-running replaces existing claims in place.

The session_id is RESOLVED FROM CLEW, not passed in. It used to be
hardcoded None while this docstring claimed otherwise, which left every
claim with an output_hash but no producing session -- i.e. a file-integrity
check wearing a provenance chain's clothes. Two silent traps make that easy
to do by accident, and both are handled in resolve_producing_session:
absolute-vs-relative paths, and truncated-vs-full hashes.

A claim whose producing session cannot be resolved is reported LOUDLY at the
end of the run. It is never quietly linked to nothing.

STRUCTURE (2026-08-19). This file is a thin orchestrator. The twelve
per-experiment claim definitions are DATA and live in
_register_claims/_specs.py; the machinery lives beside it. Adding an
experiment is a data edit there, not another block here -- which is how this
file reached 894 lines against a 512-line limit in the first place.
"""

import os
import sys
import types

os.environ["JAX_PLATFORMS"] = ""
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
_jc = types.ModuleType("jax._src.clusters")


class _FC:
    pass


_jc.ClusterEnv = _FC
sys.modules["jax._src.clusters"] = _jc

import scitex_writer as sw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _register_claims import (
    EXPERIMENTS,
    Ctx,
    Registrar,
    annotate_whitelist,
    declared_claim_ids,
    evidence_gate,
    load_claims,
    orphan_pass,
    print_provenance_report,
    register_into_clew,
    render,
    retire_claims,
    select_specs,
)
from _shared._paths import project_root

# Anchored to the repo marker, not to a parent count. This file sits in
# scripts/ so the old two-level form happened to be CORRECT -- it was exempted
# from the 2026-07-28 migration only because the 894-line file was blocked by
# the line-limit hook. PR #217 split it to 104 lines, the exemption's reason
# lapsed, and tests/scripts/_shared/test_paths.py said so.
PROJECT_ROOT = str(project_root(__file__))


def main(project_root=None, only=None):
    ctx = Ctx(project_root or PROJECT_ROOT)

    print("=" * 60)
    print("Registering manuscript claims from experiment summaries")
    print("=" * 60)

    registrar = Registrar(ctx=ctx, writer=sw)
    for spec in select_specs(EXPERIMENTS, only):
        registrar.run_spec(spec)

    print_provenance_report(registrar)

    claims_data = load_claims(ctx)
    registered = claims_data.get("claims", {})

    # Mirror into clew BEFORE the evidence gate, deliberately. The gate below
    # exits 1 on today's corpus, so registering after it would never run -- and
    # the whole point is to make the paper's broken chain VISIBLE to `clew
    # verify` rather than leave it invisible because it is embarrassing.
    register_into_clew(ctx, registered, os.environ.get("CLEW_REGISTER_MODE", "dry-run"))

    # Orphans BEFORE the gate: a pruned orphan should not also fail the
    # evidence check it was removed for. Report-only unless armed.
    orphan_pass(
        ctx,
        claims_data,
        registrar,
        prune=os.environ.get("CLAIMS_PRUNE_ORPHANS") == "1",
        writer=sw,
        archive_path=os.environ.get("CLAIMS_RETIRED_ARCHIVE"),
    )

    if not evidence_gate(ctx, registered):
        sys.exit(1)

    annotate_whitelist(ctx, claims_data)
    render(ctx, sw)


def retire_undeclared(archive_path, project_root=None):
    """Retire every claim no ExperimentSpec declares, WITHOUT re-minting.

    A spec removed from the table stops minting its claims, but their rows
    stay in the store. A full registrar run would find them as orphans, but
    it also re-mints every declared claim, and clew resolves producing
    sessions by ABSOLUTE path: run from any checkout other than the one the
    producers ran in, it would re-register every claim with no session. This
    path touches only the undeclared claims: it archives them to
    ``archive_path`` and retires them through writer (``retire_claims``).
    """
    ctx = Ctx(project_root or PROJECT_ROOT)
    claims_data = load_claims(ctx)
    declared = declared_claim_ids(EXPERIMENTS)
    undeclared = sorted(set(claims_data.get("claims", {})) - declared)
    print(f"UNDECLARED: {len(undeclared)} claim(s) no ExperimentSpec declares")
    for cid in undeclared:
        print(f"    {cid}")
    if not undeclared:
        return []
    retire_claims(ctx, sw, claims_data, undeclared, archive_path)
    render(ctx, sw)
    return undeclared


if __name__ == "__main__":
    import argparse

    # Refuse the fleet store before anything opens one: sw.claim / clew
    # resolve an unset SCITEX_STORE_DSN to fleet-store-host:55432.
    from _store._guard import UnsafeStoreError, check_environment

    try:
        print(f"[store-guard] private store: {check_environment()}")
    except UnsafeStoreError as exc:
        sys.exit(f"[store-guard] REFUSED: {exc}")

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="NAME",
        help="mint only these ExperimentSpecs (default: all)",
    )
    parser.add_argument(
        "--retire-undeclared",
        metavar="ARCHIVE_JSON",
        help="mint nothing; archive every claim no ExperimentSpec declares to "
        "ARCHIVE_JSON, then retire it through scitex-writer",
    )
    args = parser.parse_args()
    if args.retire_undeclared:
        retire_undeclared(args.retire_undeclared)
    else:
        main(only=args.only)

# EOF
