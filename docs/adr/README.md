# Architecture Decision Records

This directory holds the Architecture Decision Records (ADRs) for the
`paper-scitex-clew` reproducibility project. Each ADR captures a single,
load-bearing design choice — what we decided, why, and what we rejected.

These are dated decision records. Status describes the decision at its recorded
time; check the current implementation before treating it as operational guidance.
See the [documentation index](../README.md) for active entry points.

## Convention

- **Format**: [Michael Nygard's ADR template](https://github.com/joelparkerhenderson/architecture-decision-record/tree/main/locales/en/templates/decision-record-template-by-michael-nygard).
- **Filename**: `NNNN-<kebab-title>.md`. `NNNN` is a four-digit zero-padded
  monotonically increasing integer, ordered by the date the decision was first
  made (not by the date the file was committed).
- **Status field** (one of):
  - `Proposed` — decision documented but not yet implemented.
  - `Accepted` — decision is in force; the codebase reflects it.
  - `Superseded` — a later ADR replaced it. The superseding ADR's number
    appears as `Superseded by: ADR-XXXX` and is referenced in `Supersedes:`
    on the new ADR.
  - `Deprecated` — no longer in force, but not directly replaced.
- **Related PRs**: every ADR cross-references the GitHub PR(s) that landed
  (or will land) the implementation.

## Index

| # | Title | Status | Related PRs |
|---|-------|--------|-------------|
| [0001](0001-cohort-layout-standardization.md) | Cohort layout standardization (one shared scaffold + per-cohort manifests) | Accepted (2026-05-23) | #32 |
| [0002](0002-oracle-directory-convention.md) | Oracle directory convention (`$SCITEX_ORACLES_ROOT/<cohort>/`) | Accepted (2026-05-23) | #41, #42, #43 |
| [0003](0003-off-volume-staging-convention.md) | Off-volume staging convention (`$COHORT_DATA_STAGE_ROOT`) | Accepted (2026-05-23) | #35 |
| [0004](0004-mask-scope-per-cohort.md) | Mask scope per cohort | Accepted (2026-05-23) | #36, #37, #40, #44 |
| [0005](0005-unified-masked-filename.md) | Unified masked filename (`questions.<ext>` + backward-compat symlinks) | Accepted (2026-05-23) | #45 |
| [0006](0006-verifier-out-of-band-scorer.md) | Verifier — out-of-band scorer (LLM hooks pending) | Accepted (2026-05-23) | #47 |
| [0007](0007-fleet-runner-bare-apptainer-sbatch.md) | Fleet runner — bare apptainer + sbatch wrapper (B2 design) | **Superseded** (2026-05-24) | #30, #48 (removed) |
| [0008](0008-hidden-paper-identity-preserved-canary.md) | Hidden paper identity + preserved canary (cohort B) | Accepted (2026-05-23) | #44 |
| [0009](0009-python-env-bootstrap-convention.md) | Python env bootstrap convention (`/opt/venv-agent` + shared selector) | Accepted (2026-05-23) | #34 |
| [0010](0010-per-capsule-isolation-followup.md) | Per-capsule isolation — open follow-up (capsule_id lookup vs full anonymization) | Proposed (2026-05-23; trigger updated 2026-05-24) | — |
| [0011](0011-claude-model-default-haiku.md) | Claude model default = haiku for development iteration | Pending re-status (2026-05-24) | PR-MODEL-HAIKU (removed) |
| [0012](0012-qwen-serving-config-cohort-a.md) | Qwen3.6-35B-A3B serving config for cohort A (TP=2 / 256K / FP8 / FP8-KV) | Accepted (2026-06-06) | #77, #85 |
| [0013](0013-post-submission-inode-cleanup.md) | Post-submission runtime cleanup on GPFS (inode-quota safety; purge regenerable, keep records) | Accepted (2026-07-06); **amended 2026-07-28** (structural detector replaces the dir-name purge-list) | feat/post-submission-inode-cleanup; fix/purge-list-misses-r-conda-envs |
| [0014](0014-scitex-arm-grounding-and-workdir-example.md) | Scitex-arm grounding idiom + workdir-example as its teaching vehicle (+ CPU-not-GPU for cohort A) | Accepted (2026-07-06) | #182 |

## Cross-cohort generalization

A recurring property the paper relies on: the SciTeX+Clew workflow must be
**identical across cohorts A/B/C** so that any observed agent-behavior
difference is attributable to the benchmark, not the harness. ADRs that
explicitly defend this property:

- ADR-0001 — one shared scaffold across all 3 cohorts.
- ADR-0005 — unified masked filename = cross-cohort readability.
- ADR-0007 — *(Superseded 2026-05-24)* one runner orchestration mechanism
  across all 3 cohorts. The replacement (SAC-from-SAC) will preserve this
  cross-cohort property; ADR pending.

(ADR-0002, ADR-0006, ADR-0009 also use a single mechanism across cohorts;
ADR-0001/0005/0007 are the ones where cross-cohort symmetry is the
*primary* motivator.)

## Adding a new ADR

1. Pick the next free `NNNN`.
2. Copy an existing ADR's structure (Context / Decision / Alternatives /
   Consequences / Notes).
3. Add a row to the index above.
4. Submit in its own PR; do not bundle with the code change it documents.
   (Backfill PRs documenting prior work are an exception — this directory
   was bootstrapped that way.)
