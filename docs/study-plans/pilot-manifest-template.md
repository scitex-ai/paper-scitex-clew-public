# Smallest proposed pilot manifest — Stage A preparation (PLANNED, not admitted)

Status: **proposed structure**. No task is selected, no budget is launched,
no run is admitted, no score is reported. This file defines the shape a
future minimal pilot must take to qualify — it does not start one.

## Purpose `[planned]`

A single small blinded pilot task proving the end-to-end receipt chain
works (frozen input → isolated run → retained outputs → blinded score →
provenance/claim links) before any study budget is considered. Feasibility
of the machinery, not a scientific result.

## Required frozen fields (all PENDING)

- `runset_id`: qualified runset identity — PENDING.
- `protocol_sha256`: frozen protocol bytes this pilot runs under — PENDING.
- Task identity: dataset name + immutable revision, native ID, friendly ID,
  exact task IDs, input digests, selected-manifest digest — ALL PENDING.
- Condition: exactly one of `scitex` / `plain` per run; runs are paired
  across conditions on the same frozen task.
- `run_id`: unique per attempt; `parent_or_repeat_id` links repeats.

## Source and runtime (all PENDING)

Code commit, dependency-lock digest, spec digest, container-image digest,
private-Python identity, platform, and the permitted network/store policy
receipt. No run without all seven pinned.

## Parameters: requested vs effective

- Requested: model, temperature, seed, effort, output/iteration/time limits —
  PENDING approved ceiling.
- Effective: served backend revision, temperature, seed, defaults and
  unsupported fields, context/compaction behavior — UNKNOWN until measured
  on the admitted runtime. Both recorded; neither inferred.

## Analysis RNG

Master seed proposal exists; per-task derived seed, RNG library versions,
and device/parallelism determinism are PENDING until the runset freezes.

## Results section (NOT_RUN)

Visible trace artifacts, submission digest, evaluator-private result
reference, provenance/claim/observer references, all-task-status records,
reproducibility measurement reference — all empty until an admitted run.

## Retention section (NONE)

Artifact-index reference, required retained sources, ephemeral inventory,
verified restore receipts, cleanup receipt — NONE. No run-generated
artifacts exist yet because nothing has run; prepared protocol and source
evidence themselves remain retained.

## Admission checklist (all must be true before this manifest activates)

1. Exact immutable dataset revision forwarded or pinned single-file
   acquisition, prepared network-free on frozen bytes.
2. Evaluator isolates selected tasks/oracles/scorers in an inaccessible
   location; solver inputs for both arms are identically blinded with full
   manifest coverage.
3. ID coverage, scorer qualification, and synthetic controls demonstrated.
4. Source/session/project run attribution demonstrated.
5. Minimal bounded pilot admitted with frozen quantitative budget.

Until then this file is a template with empty fields — truthfully so.
