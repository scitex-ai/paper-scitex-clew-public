# ADR-0010: Per-capsule isolation — open follow-up (capsule_id lookup vs full anonymization)

- **Status**: **Proposed** (2026-05-23) — not yet implemented
- **Related PRs**: — (proposed; no implementation PR yet)
- **2026-05-24 update**: the original trigger-condition text referred to
  ADR-0007's runner-V1 smoke gate, which was removed when ADR-0007 was
  superseded. The trigger now reads: re-evaluate this ADR after the
  forthcoming SAC-from-SAC mechanism is producing structurally-isolated
  capsule runs end-to-end. The implementation sketch (per-cohort
  `mask_questions.py --per-capsule` mode, per-agent file selection at
  spec-generation time) remains valid against the new mechanism.

## Context

ADR-0004 (mask scope) and ADR-0008 (paper identity + canary) decided to
preserve `capsule_id` (cohort A) and `capsule_uuid` (cohort B) in the
masked manifest. The reason: the agent's prompt instructs it to
*"find the entry whose capsule_id matches {{CAPSULE_ID}}"* — masking
the lookup key would break the lookup mechanism.

The operator flagged on 2026-05-23 that this leaves a residual
identifying handle. A determined LLM could in principle web-search the
capsule ID itself (CORE-Bench publishes capsule pages with the IDs in
their URLs). If LLM-reviewer pushback during paper review questions
whether this residual handle is too identifying, we need a remediation
plan.

The remediation that would work: **per-capsule questions files**. Each
agent's `/questions/questions.<ext>` mount would contain ONLY the
single entry for that capsule (with `capsule_id` either fully nulled,
or replaced with a per-run nonce). The SAC scaffold + runner already
supports per-agent file content via `generate_specs.py` templating;
the change would be to *compute* the file content per capsule rather
than mounting the shared file.

## Decision (proposed)

**Wait** until ADR-0007's runner-V1 is verified end-to-end (single-capsule
smoke + full fleet smoke pass).

**Trigger condition** for implementation: if LLM reviewers push back
on the residual `capsule_id` handle as too identifying, OR if a
training-data scan shows non-trivial overlap between training data and
CORE-Bench capsule pages.

**Implementation sketch** (when triggered):

1. Per-cohort `mask_questions.py` grows a `--per-capsule` mode that
   emits `data/cohort_<x>/src/benchmark/per_capsule/<capsule_id>.<ext>`
   (one record each) alongside the unified `questions.<ext>` (kept for
   debugging / introspection).
2. `cohort.yaml`'s `question_files:` becomes per-agent in the
   generator: instead of mounting the shared file, the generator
   selects the matching per-capsule file at spec-generation time.
3. The agent's prompt drops the "find the entry whose capsule_id
   matches {{CAPSULE_ID}}" step; the entry IS the file.
4. `capsule_id` in the per-capsule file can be fully nulled (the
   filesystem path replaces it as the implicit handle).

## Alternatives considered

- **Implement now**: rejected — premature. The runner isn't proven
  E2E (ADR-0007's smoke gate is still pending), and this would add
  scope on top of an unverified critical path. Also, the residual
  leak channel is theoretical; no current evidence the agent is
  exploiting capsule_id web-lookup.
- **Leave `capsule_id` permanently as a residual leak surface**:
  rejected as a *long-term* posture — the paper would have to caveat
  the residual handle. Acceptable as a *current* posture until the
  runner is proven.
- **Mask `capsule_id` immediately without per-capsule files**:
  rejected — breaks the lookup mechanism (the agent has no way to
  find its assigned record in the shared file).

## Consequences (if implemented)

**Positive.**

- The agent's view per capsule is fully self-contained: one file,
  one record, no shared-manifest cross-reference.
- `capsule_id` can be fully anonymized (per-run nonce), closing
  the web-lookup channel.

**Negative.**

- N per-capsule files per cohort (49 + 205 + 99 = 353 at full scale).
  Manageable but more files to manage in `data/`.
- Per-capsule spec generation is more state per agent; debug surface
  grows.
- Loss of "operator can `cat` the shared manifest to inspect all
  records" (mitigated by keeping the unified `questions.<ext>` for
  introspection).

## Notes

- The SAC scaffold's `generate_specs.py` already supports declaring
  `question_files` per agent (PR #32 schema). The work is the
  per-capsule file emission in `mask_questions.py` + the
  per-agent file selection in `generate_specs.py`.
- The runner-V1 (ADR-0007) is the gating dependency. Re-evaluate this
  ADR after the smoke gate passes.
- OPEN QUESTION: should `capsule_id` in the per-capsule file be
  nulled, replaced with a per-run nonce, or set to a stable hash of
  the upstream ID? Deferred to implementation-time operator
  decision.
