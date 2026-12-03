"""Internals of scripts/register_claims.py.

Split out 2026-08-19: register_claims.py had reached 894 lines against the
repo's 512-line limit, as one main() carrying twelve near-identical
per-experiment blocks. The blocks are DATA and now live in _specs; the
machinery lives here.

Import order matters for the caller: register_claims.py installs its jax
stub and TF log level BEFORE importing scitex_writer, so nothing here should
be imported ahead of that.
"""

from ._clew_sync import register_into_clew
from ._core import Ctx, Registrar, read_summary, resolve_producing_session, sha256_file
from ._finalize import (
    HOVER_WHITELIST,
    annotate_whitelist,
    declared_claim_ids,
    evidence_gate,
    load_claims,
    orphan_pass,
    print_provenance_report,
    render,
    retire_claims,
)
from ._specs import EXPERIMENTS, ClaimSpec, ExperimentSpec, select_specs

__all__ = [
    "EXPERIMENTS",
    "HOVER_WHITELIST",
    "ClaimSpec",
    "Ctx",
    "ExperimentSpec",
    "Registrar",
    "annotate_whitelist",
    "declared_claim_ids",
    "evidence_gate",
    "load_claims",
    "orphan_pass",
    "print_provenance_report",
    "read_summary",
    "register_into_clew",
    "render",
    "resolve_producing_session",
    "retire_claims",
    "select_specs",
    "sha256_file",
]

# EOF
