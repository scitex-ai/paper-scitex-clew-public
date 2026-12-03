# ADR-0008: Hidden paper identity + preserved canary (cohort B)

- **Status**: Accepted (2026-05-23)
- **Related PRs**: #44

## Context

ADR-0004 (mask scope) settled which answer-bearing fields are nulled.
Two adjacent concerns surfaced in the same operator review:

1. **Paper identity**: if the agent can read the source paper's title,
   DOI, or URL, it can web-search for the paper and effectively look up
   the answer — defeating the eval's whole premise. The pre-#44 cohort B
   mask did not null `paper` (the source-paper URL); cohort A did not
   null `capsule_title` / `capsule_doi`.
2. **BixBench's `canary` field**: a long random string + record GUID,
   designed by BixBench's upstream to be IN the prompt so that
   post-hoc training-data scans can detect whether a model was trained
   on this benchmark. Naive masking that nulls `canary` would *defeat*
   the leak-detection mechanism upstream provides.

## Decision

**Mask paper-identity fields:**

- Cohort A: `capsule_title`, `capsule_doi` → `null`.
- Cohort B: `paper` (URL) → `null`.
- Cohort C: no DOI / URL fields in the upstream schema; no change needed.

**Preserve `canary` (cohort B):**

- Treat `canary` as load-bearing eval infrastructure, not a spoiler.
- The mask script's `MASK_FIELDS` set does NOT include `canary`.
- A regression test (`tests/scripts/cohorts/b_bixbench/dataset/test_mask_questions.py`)
  asserts `canary` survives the mask.

**Capsule identifiers stay:**

- `capsule_id` (A) and `capsule_uuid` (B) remain opaque handles the
  agent uses to look up its assigned record. ADR-0010 tracks the
  follow-up question of whether to anonymize them further.

## Paper rhetoric

The methodology section can state:

> *"We mask paper title, DOI, and external URLs to prevent web-search
> lookup of the source paper; capsule identifiers remain as opaque
> handles. BixBench's upstream `canary` token is preserved verbatim
> per its design as a training-set leak detector."*

This is a clean, defensible disclosure.

## Alternatives considered

- **Leave paper identifiers visible**: rejected — direct web-lookup
  channel; undermines ADR-0002's structural isolation.
- **Also mask `capsule_id`**: rejected for now — breaks the agent's
  lookup mechanism (the prompt instructs the agent to find the entry
  whose `capsule_id` matches `{{CAPSULE_ID}}`). Full anonymization
  would require per-capsule questions files — tracked in ADR-0010.
- **Null `canary`**: rejected — would defeat BixBench's upstream
  leak-detection mechanism. The canary is not a spoiler; it is a
  random sentinel. Including it in our masked output is the correct
  cooperation with the benchmark's design.

## Consequences

**Positive.**

- The agent cannot identify the source paper from the manifest →
  cannot web-search for hints.
- BixBench's leak-detection mechanism continues to work end-to-end
  for any downstream training-data audit of the model under test.
- The disclosure is paper-quality (sampled-evidence-justified).

**Negative.**

- `capsule_id` (cohort A) remains an opaque-but-identifying handle. A
  determined LLM might in principle web-search the ID itself; this is
  the residual risk ADR-0010 tracks.

**Neutral.**

- Cohort C's upstream schema is already minimal — no DOI / URL fields
  to mask — so the cohort C mask is structurally simpler than A/B's.

## Notes

- Test coverage: `test_mask_record_nulls_paper_identity_fields`
  (cohort A) + `test_mask_record_nulls_paper` (cohort B).
- See ADR-0004 for the broader mask-scope decision and the
  spoiler-vs-context distinction.
- See ADR-0010 for the open follow-up on full per-capsule
  anonymization.
