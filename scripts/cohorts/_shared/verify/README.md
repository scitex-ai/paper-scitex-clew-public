# Out-of-band SAC verifier

`verify.py` is the host-side scorer for capsule runs. It reads each
capsule's `submission/submission.json` (the agent's terminal artifact),
looks up the oracle answers from `$SCITEX_ORACLES_ROOT/<cohort_slug>/`,
applies the cohort-specific scoring rules, and writes a uniform summary
JSON.

The verifier runs **outside** the agent's container, never enters the
agent's mount set, and never tells the agent whether it passed. The
CONSTRAINTS that enforce that property live in the agent prompt
(`scripts/cohorts/_shared/prompt.tmpl`); the verifier itself is
launcher-agnostic and survived the 2026-05-24 SAC-from-SAC pivot
unchanged.

## Quick start

```bash
# Score every capsule in $PAPER_SCITEX_CLEW_ROOT/runs/cohort_a/, write
# the summary to runs/cohort_a/_summary.json.
python scripts/cohorts/_shared/verify/verify.py --cohort A

# Smoke-mode: score one capsule.
python scripts/cohorts/_shared/verify/verify.py --cohort B --capsule bix-10

# Custom runs root + summary path.
python scripts/cohorts/_shared/verify/verify.py \
    --cohort C \
    --runs-root /tmp/runs/cohort_c \
    --out      /tmp/runs/cohort_c/_summary.json

# Shape-only validation (no oracle access). Writes _shape_summary.json.
python scripts/cohorts/_shared/verify/verify.py --cohort A --validate-only
```

The shape `claims.json` must take is documented in
[`docs/CLAIMS_CONTRACT.md`](../../../../docs/CLAIMS_CONTRACT.md).
`--validate-only` runs the pure shape check described there.

Or via the top-level Makefile:

```bash
make verify-a   # cohort A only
make verify-b   # cohort B only
make verify-c   # cohort C only
make verify     # all 3
```

## Inputs

- **Per-capsule** `submission.json` (agent-produced) at
  `<runs-root>/<capsule_id>/submission/submission.json`. The schema isn't
  strictly enforced; the verifier accepts:

  ```
  {"capsule_id": "...", "claims": [{"question": "...", "answer": "..."}, ...]}
  {"capsule_id": "...", "results": [...]}
  [{"question": "...", "answer": "..."}, ...]
  {"<question>": "<answer>", ...}              # cohort-A friendly
  ```

  Lookup of "the agent's answer for question X" first tries the
  `question`/`question_id`/`id`/`key` field on each claim, then falls
  back to substring match on the question text.

- **Per-cohort oracle** under `$SCITEX_ORACLES_ROOT/<cohort_slug>/`:

  | Cohort | Files | Lookup key |
  |---|---|---|
  | A | `dataset/core_train.json` + `core_test.json` | `capsule_id` |
  | B | `BixBench.jsonl` | `short_id` + `question_id` |
  | C | `problems.csv` | ordinal `problem-NN` (1-indexed) or upstream `id` |

## Scoring rules

### Cohort A (CORE-Bench)

Mirrors `evaluations.py` (shipped under `$SCITEX_ORACLES_ROOT/cohort_a_corebench/`):

- **Numeric**: 95% prediction interval over the 3 reproduced runs.
  `lo, hi = mean ± t_{0.975, n-1} * sd * sqrt(1 + 1/n)`. Student's-t
  critical values for `df ∈ [1, 30]` are tabulated in `_T_CRIT_975`; for
  higher df we fall back to the asymptotic 1.96. When `n=1` (no spread)
  we fall back to a ±5% relative tolerance and flag it on the per-question
  record.
- **String**: case-insensitive equality after `strip()`.
- **List**: set equality (string-coerced).

The upstream `evaluations.py` is the authoritative spec; we re-implement
the same rules in stdlib (no numpy/scipy) because the verifier runs in
the agent venv. The function `try_load_upstream_evaluations()` is a
best-effort hook that loads the upstream module when its deps are
present.

### Cohort B (BixBench)

Dispatches on the per-question `eval_mode` field:

- **`str_verifier`**: case-insensitive equality after `strip()`, with a
  numeric-string fallback (e.g. `"19,159"` vs `"19159"`, `"0.05"` vs
  `"0.0500"`).
- **`range_verifier`**: parses `(lo, hi)` / `[lo, hi]` from `ideal`,
  checks `lo <= agent_answer <= hi`.
- **`llm_verifier`**: marked **PENDING** in this PR — see "Follow-up:
  LLM-scorer" below.

### Cohort C (BioMysteryBench preview)

All 5 problems use `answer_rubric` (free-text grading criterion). This
needs LLM interpretation. Every per-question record is marked **PENDING**
in this PR — see "Follow-up: LLM-scorer" below.

## Output: `<runs-root>/_summary.json`

```json
{
  "cohort": "A",
  "ts": "2026-05-23T00:00:00Z",
  "runs_root": "/work/runs/cohort_a",
  "oracle_root": "/home/agent/.scitex/oracles",
  "n_capsules_total": 49,
  "n_capsules_with_claims": 47,
  "n_questions_pass": 134,
  "n_questions_fail": 11,
  "n_questions_pending": 0,
  "n_questions_malformed": 2,
  "per_capsule": [
    {
      "capsule_id": "capsule-7038571",
      "status": "all_pass",
      "n_pass": 1, "n_fail": 0, "n_pending": 0, "n_malformed": 0,
      "per_question": [
        {"question": "...", "status": "PASS", "expected": 0.9374,
         "got": "0.937", "note": "95%-PI=[0.937,0.938]"}
      ]
    }
  ]
}
```

Per-capsule `status` values:

| value | meaning |
|---|---|
| `no_run` | no `claims.json` on disk |
| `no_oracle` | claims found, but no oracle row for this capsule_id |
| `all_pass` | every question scored PASS |
| `partial` | mix of PASS + other |
| `fail` | only FAIL (no PASS) |
| `pending` | only PENDING (no decisive PASS/FAIL) |
| `malformed` | only MALFORMED |

## Mount-safety

The verifier writes only to `runs/...` and any `--out` path that doesn't
resolve under `data/cohort_<x>_*/src/benchmark/`. The
`_assert_safe_out_path()` guard raises `MountSafetyError` for any path
matching one of:

- `/data/cohort_a_corebench/src/benchmark`
- `/data/cohort_b_bixbench/src/benchmark`
- `/data/cohort_c_biomysterybench/src/benchmark`

This makes it physically impossible for the verifier to leak the oracle
into the agent's `/questions:ro` mount.

## Follow-up: LLM-scorer

`llm_verifier` (cohort B) and `answer_rubric` (cohort C) modes need an
LLM to judge free-form correctness. They are deliberately deferred to a
follow-up PR. The PENDING per-question records emitted by the current
verifier carry enough context for a downstream scorer to backfill
in-place:

- For each PENDING record we already store `expected` (the rubric or
  ideal answer), `got` (the agent's answer string), and `note` flagging
  the mode.
- The follow-up PR should add e.g. `score_b_llm(rec, agent_ans) ->
  (status, note)` and `score_c_rubric(rec, agent_ans) -> (status, note)`
  hooks, then rewrite the PENDING entries to PASS/FAIL with a short
  rationale. The summary aggregator works unchanged.

The two `# FOLLOW-UP PR (LLM-scorer) hook:` comments — in `_score_b.py`
(cohort B `llm_verifier` branch) and `_score_c.py` (rubric-scoring
branch) — mark the exact insertion points.

## Module layout

`verify.py` is a thin orchestrator (~140 lines) that re-exports the
public API from sibling `_*.py` modules. Each submodule is one
cohesive responsibility:

| Module | Responsibility |
|---|---|
| `_constants.py` | `COHORT_SLUGS`, `STATUS_*`, `CAPSULE_*`, `SHAPE_*`, mount-forbidden substrings |
| `_paths.py` | repo / oracle / runs-root resolution (env-overridable) |
| `_safety.py` | `MountSafetyError`, `_assert_safe_out_path` |
| `_results.py` | `QResult`, `CapsuleResult` dataclasses |
| `_numeric.py` | `_to_float`, `_normalize_numeric_string` (shared) |
| `_claims.py` | tolerant `claims.json` loader + answer lookup |
| `_score_a.py` | CORE-Bench scoring (numeric PI / string / list) |
| `_score_b.py` | BixBench scoring (str / range / llm-pending) |
| `_score_c.py` | BioMysteryBench rubric scoring (pending) |
| `_runner.py` | capsule discovery + per-cohort dispatch + summary aggregation |
| `_shape.py` | `--validate-only` shape checks (no oracle access) |
| `_upstream.py` | best-effort CORE-Bench `evaluations.py` loader hook |
| `_cli.py` | argparse + `main()` |

All submodules import each other by absolute name (e.g.
`from _claims import _find_answer_for_key`); `verify.py` adds its own
directory to `sys.path` at import time so this works whether the file
is loaded as a script, as a `-m` target, or via
`importlib.util.spec_from_file_location` (which is how the test suite
loads it).

## Constraints / conventions

- **stdlib + PyYAML only** (no numpy/scipy/HF). The Student's-t lookup
  table covers the n we actually see.
- **`/opt/venv-agent/bin/python`** — same interpreter the rest of the
  project pins.
- **No oracle path ever passed to the agent.** The verifier reads
  `$SCITEX_ORACLES_ROOT/<cohort_slug>/` in-place; it never copies or
  bind-mounts those files.
