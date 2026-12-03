# ADR-0005: Unified masked filename (`questions.<ext>` + backward-compat symlinks)

- **Status**: Accepted (2026-05-23)
- **Related PRs**: #45

## Context

After PRs #30-#44 landed the three cohorts on a shared scaffold (ADR-0001),
a shared mount-discipline guard (ADR-0002), and a shared mask convention
(ADR-0004), the *masked filename* was the last remaining asymmetry across
`data/cohort_*/src/benchmark/`:

| Cohort | Historical name |
|---|---|
| A | `questions_01.json`, `questions_02.json` |
| B | `BixBench_masked.jsonl` |
| C | `problems_masked.jsonl` |

Three problems:

1. A reviewer / collaborator listing
   `ls data/cohort_*/src/benchmark/` sees three unrelated names. They
   have to know which is which.
2. The operator initially scoped "inherent benchmark differences stay"
   (which would freeze the historical names), then relaxed the
   constraint on review: *file naming is OUR engineering layer, not
   inherent benchmark structure*. The historical names are accidents
   of the original per-cohort scripts, not properties of upstream data.
3. Renaming naively would break any external script / doc that still
   references the historical names.

## Decision

Real-file names unified to a `questions.<ext>` pattern:

| Cohort | Real-file name(s) | Backward-compat symlink |
|---|---|---|
| A | `questions_train.json`, `questions_test.json` | `questions_01.json` → `questions_train.json`<br>`questions_02.json` → `questions_test.json` |
| B | `questions.jsonl` | `BixBench_masked.jsonl` → `questions.jsonl` |
| C | `questions.jsonl` | `problems_masked.jsonl` → `questions.jsonl` |

Cohort A keeps two files because CORE-Bench's train/test split is an
*inherent* two-file structure; the `_train` / `_test` suffixes reflect
the upstream `core_{train,test}.json` provenance (vs the opaque
`_01` / `_02` ordinals).

Symlinks are **relative** (within the same directory, mode `120000`),
git-trackable, portable across hosts. Each `mask_questions.py`
(re)creates them alongside the real file on every run — no manual
upkeep.

Each cohort's `sac/cohort.yaml` `question_files:` list was updated to
declare the new real-file names so the generated `pre_agent.sh` prompts
reference the unified pattern via `{{QUESTION_FILES_BLOCK}}`.

## Cross-cohort observability

This is the operator-flagged paper-meaningful property: `ls
data/cohort_<x>/src/benchmark/` always shows files starting with
`questions` across every cohort. Cross-cohort readability becomes
instant for reviewers and new collaborators, and the methodology
section can describe "the agent's `/questions:ro` mount always
contains a file named `questions.<ext>`" as a uniform property.

## Alternatives considered

- **Rename without symlinks**: rejected — breaks any external reference
  (other PRs in flight, snippets in `GITIGNORED/AGENT_PROMPT.md`,
  external collaborators' notes).
- **Keep historical names**: rejected after operator review — the
  asymmetry is not inherent benchmark structure; it is residual
  engineering drift.
- **Symlink-only (keep `BixBench_masked.jsonl` as the real file, add
  `questions.jsonl` as the symlink)**: rejected — the *new* unified
  name should be the canonical (real) file; symlinks are the legacy
  alias, not the other way around.

## Consequences

**Positive.**

- Cross-cohort readability: one filename pattern across all 3 cohorts.
- Zero breaking change: every old reference still resolves.
- Manifest alignment is one schema field (`question_files:`) — no
  generator branch logic per cohort.

**Negative.**

- Slightly more git churn: each `mask_questions.py` now writes two
  paths (real file + symlink). Mitigated: the symlinks are tiny
  120000-mode entries.

**Neutral.**

- Cohort A's two-file structure is preserved (`_train` / `_test`
  suffixes); this is deliberate — the inherent CORE-Bench train/test
  split survives the rename.

## Notes

- `mask_questions.py` for cohorts A/B/C all recreate the symlinks
  idempotently. The mask scope (ADR-0004) was NOT changed by this PR.
- Cohort A re-tracks the masked outputs under `data/` (vs. just the
  oracle) so masked content is human-inspectable from a fresh clone —
  same principle as B/C's tracked masked files. The upstream files
  (ADR-0002) stay under `$SCITEX_ORACLES_ROOT/`.
