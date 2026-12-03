# ADR-0006: Verifier — out-of-band scorer (LLM hooks pending)

- **Status**: Accepted (2026-05-23)
- **Related PRs**: #47

## Context

The agent inside the SAC container must never see its own score (any
score signal in-band corrupts the eval). The three cohorts have three
scoring schemas:

- **CORE-Bench (A)**: numeric with 95% prediction interval, string
  case-insensitive equality, list set-equality. Upstream
  `evaluations.py` is the authoritative spec but pulls in numpy / scipy /
  openai / backoff — heavyweight, not present in every environment.
- **BixBench (B)**: `str_verifier`, `range_verifier`, `llm_verifier`
  (~83 of 205 records).
- **BioMystery (C)**: rubric-based grading (LLM judge against
  `answer_rubric`).

The agent produces `data/results/claims.json` per capsule via
`stx.io.save`. Scoring must (a) run outside the SAC container,
(b) read from the oracle path in-place, and (c) under no
circumstances write back into the agent's `/questions:ro` mount.

## Decision

`scripts/cohorts/_shared/verify/verify.py` — one CLI, per-cohort
dispatch via `--cohort {A,B,C}`. Single per-cohort + aggregate summary
emitted to `runs/cohort_<x>/_summary.json`.

Implementation:

- **stdlib + PyYAML only** (no numpy / scipy / openai / HF). The
  Student's-t critical value table (df ∈ [1, 30], asymptotic 1.96
  beyond) is bundled in-tree, enough for the 95% PI computation.
- **`n=1` fallback**: ±5% relative tolerance with the per-question
  record flagged so a downstream auditor knows the inference was
  degenerate.
- **Best-effort upstream import** (`try_load_upstream_evaluations()`)
  for environments that do have scipy / openai installed; defaults to
  the stdlib reimpl otherwise.
- **Mount-safety guard**: `write_summary()` refuses any output path
  containing `/data/cohort_<x>_*/src/benchmark/` — making oracle
  leakage into the SAC mount set structurally impossible regardless
  of how the operator passes `--out`. Covered by `TestMountSafety`.
- **LLM hooks pending**: cohort B `llm_verifier` records and cohort C
  `answer_rubric` records are emitted with `STATUS_PENDING` and carry
  `expected` (rubric/ideal), `got` (agent answer), and `note`
  (`eval_mode`) fields so the follow-up LLM-scorer PR can backfill
  in-place. Aggregator works unchanged. Insertion points tagged
  `# FOLLOW-UP PR (LLM-scorer) hook:` in `verify.py`.

`make verify-a` / `verify-b` / `verify-c` Makefile targets land in #47.

## Alternatives considered

- **Per-cohort verifier**: rejected — drift; three Student's-t
  reimplementations; three sets of mount-safety guards to keep aligned.
- **Reuse upstream `evaluations.py` directly**: rejected as the
  *default* — heavyweight dependency footprint, not portable across
  environments. Kept as a best-effort fallback for environments that
  do have it.
- **Score in-band (agent writes self-score)**: rejected — corrupts the
  eval; the agent must not know its own score.

## Consequences

**Positive.**

- One verifier across all 3 cohorts.
- The scoring path is structurally separated from the agent's mount —
  the verifier reads the oracle, the agent never does.
- stdlib-only means a fresh bm043 (or any host) can verify without
  installing the heavyweight upstream dependency tree.

**Negative.**

- LLM-judged records (cohort B `llm_verifier`, all of cohort C) are
  PENDING; the headline pass-rate for those records is incomplete
  until the LLM-scorer follow-up lands.
- Stdlib reimpl of 95% PI is approximate vs. the scipy reference —
  acceptable given the t-table coverage, but a paper-quality run
  should cite which path was used.

## Notes

- Test coverage: `tests/scripts/cohorts/_shared/verify/test_verify.py`
  (26 cases at #47 time).
- The follow-up LLM-scorer PR is the immediate next step in the
  verifier track; aggregator and PENDING-record schema already
  accommodate it.
