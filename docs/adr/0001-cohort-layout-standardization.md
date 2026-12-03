# ADR-0001: Cohort layout standardization (one shared scaffold + per-cohort manifests)

- **Status**: Accepted (2026-05-23)
- **Related PRs**: #32 (builds on the cohort-A-specific PRs #30, #31)
- **Supersedes**: —

## Context

The project evaluates three benchmark cohorts:

| Cohort | Benchmark | Scale |
|---|---|---|
| A | CORE-Bench | 49 Python capsules |
| B | BixBench | 54 capsules × ~4 questions = 205 records |
| C | BioMysteryBench | 5 preview problems (99 full, gated) |

The cohort-A scaffold (PRs #30, #31) was authored against CORE-Bench
shapes directly: cohort-specific template, cohort-specific generator,
cohort-specific launcher, the literal string "CORE-Bench" baked into the
prompt. Cohorts B and C had ad-hoc scripts inherited from earlier pilots.
Three problems followed:

1. Per-cohort copies of essentially the same SAC scaffold would drift.
2. New collaborators would have to learn three layouts.
3. The paper's methodology claim — *"the SciTeX+Clew workflow generalizes
   across benchmarks"* — is only credible if the harness is provably
   identical across cohorts. Per-cohort divergence undermines that.

## Decision

Promote the cohort-agnostic skeleton to `scripts/cohorts/_shared/sac/`:

- `spec.yaml.tmpl` — parameterized SAC spec template.
- `pre_agent.sh.tmpl` — cohort-agnostic agent prompt body; cohort-specific
  question file names enter via `{{QUESTION_FILES_BLOCK}}`.
- `generate_specs.py` — single generator. `--cohort X` discovers
  `scripts/cohorts/*/sac/cohort.yaml` whose `metadata.cohort == X`.
- `launch_all.sh` — single launcher.

Each cohort declares its specifics in `scripts/cohorts/<x>/sac/cohort.yaml`
under the schema `paper-scitex-clew/cohort-manifest/v1`:

- `metadata`: cohort letter, slug, benchmark human name.
- `spec`: `capsule_list`, `capsule_root`, `questions_dir`, `question_files`
  (list), `playbook`, `sif`, `host_run_root`, `capsule_id_pattern`,
  `agent_name_prefix`, optional `slurm: {partition, time_limit, ...}`.

The on-disk layout (`data/cohort_<letter>_<slug>/{src/,capsules/}`) is
fixed by `docs/COHORT_LAYOUT.md`; all 3 cohorts conform.

## Alternatives considered

- **Per-cohort scaffolds**: rejected — drift, triple maintenance burden,
  undermines the cross-cohort generalization claim.
- **One-size-fits-all script that ignores cohort differences**: rejected —
  inherent benchmark differences (capsule_id regex, train/test split for A,
  rubric for C) must live somewhere; the manifest is that somewhere.
- **Inherit the cohort-A scaffold for B/C**: rejected as a transition state
  only; the cohort-A template had cohort-A literals it was hard to scrub
  without genericizing.

## Consequences

**Positive.**

- Cross-cohort symmetry: same generator, same template, same launcher
  across A/B/C → any observed agent-behavior delta is attributable to the
  benchmark, not the harness. This is paper-meaningful (methodology
  section will cite this property).
- Adding a future cohort D is a single `cohort.yaml` + capsule list.
- The mount-discipline guard (forbidden host substrings) lives in one
  place and applies to all cohorts uniformly.

**Negative.**

- Manifest indirection: a reader has to look at both the template and the
  cohort manifest to reconstruct what a given agent will see. Mitigated
  by `generate_invocation.py --cohort X --capsule Y --dry-run` (added in
  the runner PR).

**Neutral.**

- Three cohort.yaml files are 3× the surface area to keep aligned, but
  this is much smaller than 3× the scaffold.

## Notes

- Test coverage: `tests/scripts/cohorts/_shared/sac/test_generate_specs.py`
  (43 cases at PR #32 time, including cross-cohort tests that prove the
  prompt contains no cohort-A literals when generating for B/C).
- The cohort-A-specific generator files (`spec.yaml.tmpl`,
  `pre_agent.sh.tmpl`, etc. under `scripts/cohorts/a_corebench/sac/`)
  were deleted in #32; the cohort-A manifest is what remains.
