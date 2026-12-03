# ADR-0003: Off-volume staging convention (`$COHORT_DATA_STAGE_ROOT`)

- **Status**: Accepted (2026-05-23)
- **Related PRs**: #35

## Context

Cohort C's full BioMysteryBench snapshot is ~158 GB (99 per-problem
archives). On `bm043` (the current Spartan compute node), `/work` had
~163 GB free at the time of the decision — staging the full snapshot
would leave essentially no headroom for run artifacts, capsule
extraction, or sibling cohort growth.

An earlier session had manually moved the 148 GB cohort-C cache to
`/data/projects/punim2354/` (the project's GPFS quota with ~1.4 TB free)
and dropped a symlink from `/work`. The decision was: codify that ad-hoc
move into a reusable convention before cohort A's tarballs or cohort B's
larger artifacts hit the same wall.

Constraints surfaced during the design:

- Must work transparently for `ls`, `df`, and Apptainer bind mounts.
- Must NOT require rsync (the SAC SIF has no rsync on `$PATH`).
- Must be a no-op when the env var is unset (other hosts).

## Decision

Introduce `${COHORT_DATA_STAGE_ROOT:-/data/projects/punim2354}` and a
sourced helper at `scripts/cohorts/shared/lib/stage_dir.sh`.

Convention:

```
$COHORT_DATA_STAGE_ROOT/<cohort_slug>/<rel_subdir>
     symlinked-from
/work/data/<cohort_slug>/src/capsules/<rel_subdir>
```

The helper has four branches: no-op (env unset), already-linked
(idempotent), migration (data lives on `/work`, move it across), and
fresh-symlink (target doesn't exist yet). Cross-FS migration uses `mv`
per top-level entry with `dotglob`+`nullglob` to catch HF cache `.cache/`
and `.locks/` dotfiles. Disable explicitly with `COHORT_DATA_STAGE_ROOT=""`.

Currently wired into cohort C's `download.sh` (BMB full snapshot);
cohorts A and B will adopt the same pattern when they outgrow `/work`.

> **Follow-up note, 2026-07-28** (card `docs-corpus-path-drift`; does not
> change this ADR's decision, which stands for cohort C). The forward-looking
> sentence above did not come true for **cohort A**: rather than staging
> `data/cohort_a_corebench/src/capsules/` off-volume, cohort A moved its corpus
> out of `data/` entirely, to
> `$HOME/.scitex/dataset/ai-for-science/corebench/` (`raw/` tarballs +
> leak-stripped `for_solver/` + `eval/`), staged by
> `scripts/dataset/stage_corebench_full.sh`. `data/cohort_a_corebench/` exists
> on no current host. The path suffix's SSoT is
> `COHORTS["A"].capsule_root_rel` in `scripts/cohorts/_shared/spec/_config.py`;
> see `docs/COHORT_LAYOUT.md` § "Cohort A corpus". Cohort B likewise moved to a
> `for_solver` corpus. Read this ADR as the cohort-C staging convention it is.

## Alternatives considered

- **Stage in `/home/agent/` or `$HOME`**: rejected — same physical FS as
  `/work` on bm043; no headroom gained.
- **Stage in `/data/scratch`**: rejected — ephemeral, no per-user dir
  for the `punim2354` project quota.
- **Tighten `/work` usage** (delete intermediates aggressively): rejected
  — no realistic headroom recoverable without breaking other work.
- **`rsync -a --remove-source-files`**: rejected — SAC SIF has no rsync;
  switched to `mv` (POSIX, present everywhere, no transient disk doubling).
- **Bake the project-specific path into scripts**: rejected — drift
  across machines, and the next compute node will have a different
  quota path.

## Consequences

**Positive.**

- The 158 GB cohort-C full snapshot fits without touching `/work`
  headroom.
- One convention scales to cohorts A/B if/when they need it.
- Cross-FS symlinks work transparently for both shell tooling
  (`ls`, `du`, `df`) and Apptainer bind mounts.

**Negative.**

- The staged path is per-host, so reproducibility instructions must
  surface the env var. `docs/COHORT_LAYOUT.md` § "Off-volume staging"
  documents it.
- A bare clone on a host without `/data/projects/punim2354/` and without
  the env var set will silently behave as no-op (`/work` only); this is
  intentional for small-dataset hosts but can surprise an operator on a
  large-dataset host who forgot to set the var.

## Notes

- Test coverage: `tests/scripts/cohorts/shared/lib/test_stage_dir.py`
  (10 cases) — exercises all four helper branches via tmpdir fixtures.
- Out of scope (PR #35 flagged but did not fix): a 115 GB redundant
  flat-zip mirror at `/data/projects/.../_full/data/`, and a 1.2 GB
  stale cohort-B mirror from an earlier pilot.
