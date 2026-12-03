# Agent ↔ Verifier Claims Contract

This document is the **canonical contract** between the in-capsule
agent and the out-of-band verifier
(`scripts/cohorts/_shared/verify/verify.py`). It defines the exact
JSON shape the agent MUST produce at
`/workdir/data/results/claims.json` so the verifier can score it
without ambiguity.

The contract is also embedded verbatim in the agent prompt
(`scripts/cohorts/_shared/prompt.tmpl`, OUTPUT FORMAT section)
so the agent doesn't need to read this file to comply. This document
exists so humans and follow-up PRs have a single source of truth.
The contract is launcher-agnostic — it survives the 2026-05-24
SAC-from-SAC pivot unchanged.

## TL;DR

```json
{
  "capsule_id": "capsule-7038571",
  "cohort":     "A",
  "claims": [
    {"question": "Report AUC of the model.", "answer": "0.94"},
    {"question": "Report the F1 score.",      "answer": "0.78"}
  ]
}
```

- Top level is a JSON **object** (not a list, not a flat dict).
- `claims` is an **array**; one object per question.
- Each claim object has at minimum **`question` (string)** and
  **`answer` (string)** keys. Extra keys are tolerated and ignored.

## Field reference

### Top-level keys

| key | type | required | meaning |
|---|---|---|---|
| `capsule_id` | string | yes | The agent's assigned capsule id. MUST match the value the runner passed in via `{{CAPSULE_ID}}`. |
| `cohort` | string | recommended | One of `A`, `B`, `C`. Helps human triage; the verifier does not enforce it. |
| `claims` | array | yes | One claim object per question your capsule was asked. Use `[]` only if your capsule genuinely has zero questions (the verifier will score this as malformed for any non-empty oracle). |

The verifier ignores any other top-level keys (e.g. `model`, `ts`,
`notes`). Feel free to include diagnostic metadata.

### Per-claim keys

| key | type | required | meaning |
|---|---|---|---|
| `question` | string | yes | Per-cohort lookup key — see the next section. |
| `answer` | string | yes | The agent's answer, serialized as a string. Numbers (`"0.94"`), lists (`"[0.05, 0.01, 0.1]"`), booleans (`"true"`), names (`"ResNet-50"`) all stringify. |
| _other_ | any | no | Extra fields like `notes`, `confidence`, `evidence_path`, `units` are tolerated and ignored by the verifier. |

### Per-cohort `question` semantics

The verifier looks up each oracle question in `claims[]` using a
cohort-specific key. Use that exact key on the agent side and the
match is unambiguous:

| Cohort | Use as `question` | Example | Why |
|---|---|---|---|
| A (CORE-Bench) | The verbatim question STRING from `/questions/` (= the dict key under `results[i]` in the oracle entry) | `"Report AUC of the model."` | Cohort A oracle stores answers as `{<question_text>: <value>}`. The verifier matches on the question text. |
| B (BixBench) | The `question_id` from `/questions/` | `"bix-01-q1"` | Cohort B has natural per-question ids; the verifier's primary lookup key is `question_id`, not the natural-language question text. |
| C (BioMysteryBench) | The problem `id` from `/questions/` | `"hb020"` | Cohort C's id is also the capsule id; using it makes the verifier-side lookup trivial. |

## Verifier tolerance

The verifier (`_extract_claims_list()` + `_find_answer_for_key()` in
`verify.py`) is intentionally tolerant of common deviations so a smoke
that mis-shapes the JSON still produces useful per-question records.
Specifically it will accept:

- `{"claims": [...]}` (canonical)
- `{"results": [...]}` (alias)
- `{"answers": [...]}` (alias)
- `[{"question": ..., "answer": ...}, ...]` (top-level array)
- `{"<question>": "<answer>", ...}` (flat dict — cohort-A friendly)

And it will match on any of:

- `question`, `question_id`, `id`, `key` (exact, case-insensitive)
- substring match in either direction on the question text
- prefix match (≥8 chars) on the question text

Tolerance is a safety net — it is **not** a license to be sloppy. Use
the canonical shape unless you have a specific reason: the canonical
shape guarantees an unambiguous match and a clean
`docs/CLAIMS_CONTRACT.md`-conformant `--validate-only` report.

## Pre-oracle shape check: `--validate-only`

Before running the full verifier (which reads the oracle and computes
PASS/FAIL), the operator can run a pure shape check that requires no
oracle access:

```bash
python scripts/cohorts/_shared/verify/verify.py --cohort A --validate-only
python scripts/cohorts/_shared/verify/verify.py --cohort B --validate-only --capsule bix-01
```

This:

- iterates `runs/cohort_<x>/<id>/data/results/claims.json` per capsule;
- validates SHAPE only (top-level object, `claims` array, per-claim
  `question` + `answer` strings) — does not score correctness;
- writes a separate summary at `runs/cohort_<x>/_shape_summary.json`
  (or whatever `--out` points to);
- does **not** touch `_summary.json` and does **not** read the oracle.

Per-capsule shape statuses:

| status | meaning |
|---|---|
| `OK` | top-level object with a `claims` array, every entry has `question` and `answer` as strings |
| `MISSING` | no `claims.json` on disk (capsule didn't produce output) |
| `MALFORMED_UNREADABLE` | file exists but is not valid JSON |
| `MALFORMED_NOT_OBJECT` | top level is a list/scalar instead of an object |
| `MALFORMED_NO_CLAIMS_KEY` | top-level object has no `claims` key |
| `MALFORMED_CLAIMS_NOT_LIST` | `claims` exists but isn't an array |
| `MALFORMED_CLAIM_NOT_OBJECT` | one of the entries in `claims` isn't an object |
| `MALFORMED_CLAIM_MISSING_FIELD` | one of the claim entries is missing `question` or `answer` |
| `MALFORMED_CLAIM_NONSTRING_FIELD` | `question` or `answer` is not a string |

The per-capsule record also includes `extra_keys` (the sorted union of
non-canonical keys seen on claim entries — useful for spotting fields
the agent gratuitously included) and `top_level_keys` (so the operator
can see what was on the top-level object).

### Iteration loop

```
1. Run smoke (one capsule, --capsule X)
2. python verify.py --cohort A --validate-only --capsule X
3. If OK → run the real verifier:
       python verify.py --cohort A --capsule X
4. If MALFORMED_* → either
       (a) fix the prompt (preferred — adjust prompt.tmpl OUTPUT FORMAT
           or your project's adapter to emit the canonical shape), OR
       (b) teach the verifier the new shape (only if the deviation is
           genuinely useful) — extend `_extract_claims_list()` and add
           a test.
5. Repeat from step 1 until OK, then promote to the full fleet.
```

## Stability

The contract above is the **canonical** shape. The verifier's
tolerance list is **not part of the contract** — it is an
implementation detail of the current verifier and may tighten over
time. Future PRs may demote the dict-of-`{question: answer}` form, the
`results`/`answers` aliases, and the substring fallback to warnings.
The canonical shape is forward-compatible.

## Agent model selection

The Claude model the agent runs under is controlled by the `$CLAUDE_MODEL`
env var (resolved by `_shared/runner/sbatch_wrapper.sh` from env > the
cohort's `cohort.yaml` `claude_model:` field > the `claude-haiku-4-5`
fallback; see ADR-0011, now pending re-status). The model choice does
not change the JSON shape above — agents under any model must emit
the canonical claims.json.

## See also

- `scripts/cohorts/_shared/prompt.tmpl` — the prompt that
  embeds this contract.
- `scripts/cohorts/_shared/verify/verify.py` — the verifier
  implementation. The shape validator is `validate_shape()`; the
  scoring path is `_run_cohort()`.
- `scripts/cohorts/_shared/verify/README.md` — verifier usage notes.
- `docs/COHORT_LAYOUT.md` — cohort layout standard + verifier section.
