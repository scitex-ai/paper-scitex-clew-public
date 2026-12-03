"""Verifier constants — cohort slugs, status enums, mount-safety substrings.

Single source of truth so the per-cohort scorers, the shape validator,
and the mount-safety guard all import the same string literals.
"""

from __future__ import annotations

# Cohort letter -> on-disk slug (used to resolve oracle dir + runs root).
COHORT_SLUGS = {
    "A": "cohort_a_corebench",
    "B": "cohort_b_bixbench",
    "C": "cohort_c_biomysterybench",
}

# Per-question status values. PASS/FAIL are decisive. PENDING means we lack
# the scorer (llm_verifier, rubric). MALFORMED means we couldn't extract a
# comparable agent answer at all (or the oracle row was missing).
STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_PENDING = "PENDING"
STATUS_MALFORMED = "MALFORMED"

# Per-capsule status values.
CAPSULE_NO_RUN = "no_run"             # no claims.json on disk
CAPSULE_NO_ORACLE = "no_oracle"       # claims.json found, no oracle record
CAPSULE_ALL_PASS = "all_pass"         # every question PASS
CAPSULE_PARTIAL = "partial"           # mix
CAPSULE_FAIL = "fail"                 # no PASS at all (+ at least one FAIL)
CAPSULE_PENDING = "pending"           # no decisive PASS/FAIL, only PENDING
CAPSULE_MALFORMED = "malformed"       # only malformed entries

# Per-capsule shape statuses for --validate-only. Distinct from the
# CAPSULE_* scoring statuses because shape validation is a pre-oracle
# check — it tells the operator whether the agent's output matches the
# contract documented in docs/CLAIMS_CONTRACT.md, before any oracle
# scoring is attempted.
SHAPE_OK = "OK"
SHAPE_MISSING = "MISSING"                            # no claims.json on disk
SHAPE_UNREADABLE = "MALFORMED_UNREADABLE"            # exists but not valid JSON
SHAPE_NOT_OBJECT = "MALFORMED_NOT_OBJECT"            # top level is list/scalar
SHAPE_NO_CLAIMS = "MALFORMED_NO_CLAIMS_KEY"          # no `claims` key
SHAPE_CLAIMS_NOT_LIST = "MALFORMED_CLAIMS_NOT_LIST"  # `claims` is not an array
SHAPE_CLAIM_NOT_OBJECT = "MALFORMED_CLAIM_NOT_OBJECT"      # an entry is not a dict
SHAPE_CLAIM_MISSING_FIELD = "MALFORMED_CLAIM_MISSING_FIELD"  # missing q/a key
SHAPE_CLAIM_NONSTRING_FIELD = "MALFORMED_CLAIM_NONSTRING_FIELD"  # q/a not str

# Anything under `data/cohort_<x>_*/src/benchmark/` is the agent-visible
# /questions mount. Writing there would leak the oracle into the mount set.
# Any output path that resolves under one of these subtrees is rejected.
_FORBIDDEN_OUT_SUBSTRINGS = (
    "/data/cohort_a_corebench/src/benchmark",
    "/data/cohort_b_bixbench/src/benchmark",
    "/data/cohort_c_biomysterybench/src/benchmark",
)
