# ADR-0004: Mask scope per cohort

- **Status**: Accepted (2026-05-23)
- **Related PRs**: #36 (cohort B initial), #37 (cohort C), #40 (cohort A
  scripted), #44 (refinement: hide paper identity, restore B `hypothesis`)
- **Supersedes**: —

## Context

ADR-0002 established that the agent's mount set never exposes the
oracle. But each cohort's *masked manifest* (the file mounted at
`/questions:ro`) is derived from the oracle by nulling answer-bearing
fields. The question is *which* fields to null.

Three categories surfaced during operator review with sampled records:

- **Spoilers** — literal answer / trivially-narrowing strings. Must be
  nulled.
- **Paper identity** — title / DOI / URL pointing at the source paper.
  Must be nulled (otherwise the agent can web-search the paper for
  hints, defeating the eval; see ADR-0008).
- **Legitimate scientific context** — fields any reader of the source
  paper would have. Must be preserved (nulling them removes information
  the experiment's premise grants the agent).

Over-masking removes context the agent needs to reason. Under-masking
leaks the answer.

## Decision

Per-cohort, after the #44 refinement:

| Cohort | Nulled | Preserved (notable) |
|---|---|---|
| **A (CORE-Bench)** | `results[i]` *values* (keys preserved), `capsule_title`, `capsule_doi` | `task_prompt`, `results[i]` keys (the question strings), `capsule_id`, `field`, `language` |
| **B (BixBench)** | `answer`, `ideal`, `result`, `distractors`, `paper` | `question`, `hypothesis`, `canary`, 11 metadata fields, `capsule_uuid` |
| **C (BioMystery)** | `answer_rubric` | `question`, `allowed_domains`, `human_solvable`, `id` |

### Why cohort B preserves `hypothesis`

Operator-led sampling of 5 records (#44) found `hypothesis` is
paper-level scientific direction — e.g. *"Truncating ASXL1 mutations
will lead to expression changes in blood that reflect alterations in
hematological function"* — with no realized numeric/string answers.
This is "legitimate scientific context a paper's reader would have";
nulling it would defeat the experiment's premise. Defensible in the
paper.

### Why cohort B masks `result`

Sampling found `result` contains spoilers. The bix-61 q3 `result`
paragraph literally said *"The MDR E. coli sample had 101,817 SNPs"* —
which is the `ideal` answer (101817). `result` therefore goes into the
mask set alongside `answer` / `ideal`.

### Why cohort A preserves `capsule_id` and `results[i]` keys

The agent's prompt instructs it to *"find the entry whose capsule_id
matches {{CAPSULE_ID}}"* — masking `capsule_id` would break the lookup
mechanism. The `results` dict keys ARE the question strings; masking
them would leave the agent with literally no question to answer. See
ADR-0010 for the open follow-up on full anonymization.

## Alternatives considered

- **Mask everything answer-adjacent**: rejected — over-aggressive;
  removes legitimate context the agent's task depends on.
- **Honor-system, mask nothing**: rejected per ADR-0002 — leaves the
  answer reachable.
- **One unified mask schema across cohorts**: rejected — the three
  benchmarks have different answer-field shapes; forcing a single schema
  would either over-mask or under-mask at least one of them.

## Consequences

**Positive.**

- The agent sees what a human reader of the paper's abstract /
  methodology would see, minus the answer.
- The mask scope is now defensible in the paper's methodology section
  with sampled-evidence justification.

**Negative.**

- Three per-cohort `mask_questions.py` scripts to maintain. Mitigated
  by stdlib-only implementations and shared test patterns.

**Neutral.**

- Cohort A also masks `capsule_title` / `capsule_doi` (added in #44),
  bringing it into structural parity with B's `paper` mask.

## Notes

- Each mask script is idempotent (re-running yields byte-identical
  output); md5s recorded in PR #44.
- The `canary` field in BixBench records is intentionally preserved —
  see ADR-0008.
- Test coverage: `tests/scripts/cohorts/<x>/dataset/test_mask_questions.py`
  in each cohort (39 cases total at #44 time).
