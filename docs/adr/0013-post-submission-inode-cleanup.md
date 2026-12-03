# ADR-0013: Post-submission runtime cleanup on GPFS (inode-quota safety)

- **Status**: **Accepted** (2026-07-06) — implemented; **Amended
  2026-07-28** (Decision item 1: the dir-name PURGE-list is replaced by a
  structural detector — see "Amendment" below)
- **Related PRs**: feat/post-submission-inode-cleanup (original);
  fix/purge-list-misses-r-conda-envs (amendment)
- **Related cards**: `inode-incident-recurrence`,
  `purge-list-misses-r-conda-envs`
- **Coordinated with**: neurovista (shared punim0264 project space),
  scitex-storage (owner of the `find-recipe` detector verb)

## Context

The Spartan project space `punim0264` has a **hard 7,000,000-file inode
quota** (separate from the ~69%-used byte quota). On 2026-07-06 it hit
**7.0M / 7.0M** — space was fine, but the file-count ceiling was reached.
This crashed neurovista's RC/feit PAC drain (all `pac_rc_feit_*` jobs
FAILED on ENOSPC-inodes) and blocked a clew upgrade. A shared-quota
outage: one project's small-file churn stalls every other project on the
same allocation.

Census of the paper-scitex-clew footprint (`du --inodes`) at incident
time: ~1.25M inodes (~18% of the quota), dominated by:

| Path | inodes | Nature |
|---|---|---|
| `runs/cohort_a_plain/**` (per-capsule solver `venv/`) | ~798k | regenerable |
| `runs/cohort_a_scitex/**` (old `pylibs/algorithms/.old`) | ~239k | regenerable |
| `data/cohort_a_corebench` (dataset copy) | ~114k | regenerable (repo-staged) |
| `gate-venv-c312` (dead interpreter) | ~14k | regenerable |

The root pattern: **per-run runtime that lives on GPFS and is never
cleaned**. The 2026-07-04 node-local fixes already moved most caches +
the SAC runtime tree off GPFS (today's remote scitex run adds only ~46
GPFS inodes), so the debt is pre-fix runs — but two live leaks remain:

1. The **plain arm** still builds its solver `venv` inside the GPFS
   `/workdir` (~59k inodes per capsule).
2. Apptainer overlay upperdir / stray tool caches can land on GPFS.

## Decision

Add a **success-gated, purge-only post-submission cleanup** to the
cohort launcher (`_post_submission_cleanup.sh`, sourced by `_finalize.sh`
after the DAG render + grounding-ledger emit, before the DONE marker).

The contract (operator + neurovista, 2026-07-06):

1. **Purge ONLY regenerable runtime** via an explicit dir-name PURGE-list
   (`venv`, `.venv`, `env`, `__pycache__`, `.cache`, `.uv`, `.pip`,
   `.hf`, `.opt-tmp`, `node_modules`, …) — never a keep-list-and-delete-
   rest, which could nuke results.
   **AMENDED 2026-07-28**: the dir-name list is replaced by a structural
   detector. "Purge-only, never keep-list-and-delete-rest" is unchanged
   and still binding — only the oracle that decides *which* dirs are
   regenerable changed. See "Amendment" below.
2. **Preserve everything result-bearing AND every post-hoc-analysis
   record**: `submission/`, `sessions/` (agent transcripts), `.scitex/clew`
   (claims ledger + DAG), `data/results/`, `config/`, `scripts/`.
3. **Do NOT compress the kept records.** They are few + small fleet-wide
   (~300 capsules × 3 cohorts × ~10 files ≈ 3k inodes total) — well under
   any concern, so compression would add complexity for no benefit. (If
   this ever grows, revisit; neurovista's much larger ~262k-window drain
   DOES compress its session dirs — see "Asymmetry" below.)
4. **Success-gated.** Runs only when `submission/.accepted` (or
   `submission/submission.json`) exists. A failed run keeps its full
   runtime for post-mortem — a purged venv cannot be reconstructed for
   debugging. `_finalize.sh` already `exit`s on a non-zero poll-guard
   before reaching the hook, so this is belt-and-suspenders.
5. **No silent truncation.** Log the freed-inode delta.
6. **Opt-out**: `CLEW_SKIP_POSTRUN_CLEANUP=1`.

## Amendment (2026-07-28) — the oracle becomes structural

Card: `purge-list-misses-r-conda-envs` (P1).

### What was wrong

Decision item 1 named a dir-name PURGE-list as the contract. That list
**could not fail** — it simply had nothing in its list to match. It knew
`venv`, `.venv`, `env`, `.env-3.11`, `__pycache__`, `.pytest_cache`,
`.cache`, `.uv`, `.pip`, `.hf`, `.opt-tmp`, `node_modules`, matched only
at the run-dir top level. The R and conda capsules build their
environments under names nobody wrote down: `rsandbox`, `mamba`,
`pylibs`, `pylib`, `sdlib`, `mmroot`, `myenv`, `renv`. None matched, so
those runs kept their **entire** environment.

Measured on capsule-045: **83,667 inodes total, ~97% environment**
(`rsandbox` 54,891 + `mamba` 20,428); the results were **24 inodes**.
The hook has logged "green" since 2026-07-06 while reclaiming
approximately nothing. A probe of 10 capsules added two further classes
the name-list could never have anticipated either: `pylibs`/`pylib`/
`sdlib` are `pip install --target` FLAT trees (top-level `*.dist-info`,
no `pyvenv.cfg`, no `lib/pythonX/site-packages`), and `mamba`/`mmroot`
contain only `pkgs/` — conda package **caches**, not environments.

The defect class is a **name-based oracle for a structural property**.
Extending the list is the same bug with a longer list: the next capsule
invents the next name.

### What changed

The oracle is now an external **structural detector**, invoked per
candidate directory:

```
scitex-storage find-recipe <path> [--stop-at DIR] [--spec PATH ...] --json
```

returning `{path, verdict, ecosystem, marker, spec_path,
spec_provenance, reason, evidence}` where `verdict` is one of
`regenerable | cache | not-regenerable | could-not-look`, with
`exit 0` for regenerable **or** cache, `exit 10` for not-regenerable,
`exit 11` for could-not-look (1 and 2 are deliberately unused, so an
unexpected code means a broken or renamed verb). `--spec` is repeatable
and names a recipe the detector's ancestor walk cannot reach (e.g. the
capsule's `input/environment/Dockerfile`); a **discovered** recipe beats
a **supplied** one and `spec_provenance` records which did the work.
The binary + verb live in ONE constant (`_CLEW_REGENERABLE_DETECTOR`) in
`_post_submission_cleanup.sh`, so an upstream rename costs one line.

The detector answers "is this tree rebuildable from a recipe that still
exists?" — a property of the tool that built the tree, not of what
someone named it. It therefore catches `rsandbox` (renv), `mamba`
(conda-pkgs cache) and `pylibs` (pip `--target`) without knowing any of
those words.

### What did NOT change

- **The success gate is still the LICENCE to act, and still runs
  FIRST.** Purge happens only where `submission/.accepted` or
  `submission/submission.json` exists. A failed or in-flight run keeps
  its full runtime for post-mortem. The detector **never** licenses
  deletion on its own; it only chooses candidates. Both justifications
  must hold and they are logged on separate lines, so the evidence
  trail shows which did what.
- **Still purge-only, never keep-list-and-delete-rest.** A directory is
  deleted only on an affirmative `regenerable`/`cache` verdict. Silence,
  refusal, an unreadable tree, a missing detector, or any unrecognised
  exit code all mean KEEP. Enumerating the top level and asking about
  each entry is not a keep-list-and-delete-rest: the DEFAULT for every
  candidate is keep.
- **`not-regenerable` and `could-not-look` are not the same thing, and
  neither is a licence.** An unreadable directory is not a disposable
  one; "unknown" is never collapsed into either pole.
- **Preserve list (Decision item 2) is unchanged**, and is now enforced
  one step earlier: `submission/`, `sessions/`, `.scitex`, `data/`,
  `config/`, `scripts/`, `src/` (capsule sources / archived tarballs)
  and `.old/` are never even OFFERED to the detector.
- **`CLEW_SKIP_POSTRUN_CLEANUP=1` opt-out** and the freed-inode log
  (Decision items 5–6) are unchanged; the log gains one line per
  candidate carrying `verdict` + `ecosystem` + `spec_provenance`.

### Positive control on the instrument (new, and load-bearing)

A structural oracle that is **absent** fails in exactly the shape this
card exists to fix. If `scitex-storage find-recipe` is missing on the
compute node, every probe returns non-zero, every directory is
classified do-not-delete, and the run logs a cheerful `freed ~0 inodes`
and exits 0. That is the same false green as the name-list, with a
different cause: the name-list reclaimed nothing because its list
matched nothing; a dead oracle reclaims nothing because the instrument
is dead. Same green, same zero.

Measured 2026-07-28, in two separate containers:

```
$ scitex-storage find-recipe --help
Error: No such command 'find-recipe'.        # exit 2  — binary present, verb absent
$ which scitex-storage
                                             # (nothing) — binary absent entirely
```

So, before any verdict is believed:

1. **Probe the instrument once per invocation** —
   `scitex-storage find-recipe --help` must exit 0.
2. **A failed probe is not a verdict.** The cleanup does not proceed,
   does not report success, prints an explicit `ORACLE-UNAVAILABLE`
   block naming the binary/verb and stating that ZERO reclamation was
   attempted, and **returns 6**. It deliberately does NOT print a
   freed-inode line, because "~0 freed" is precisely the sentence that
   must not appear when nothing was examined.
3. **Exit codes are triaged, not lumped.** `0`/`10`/`11` are verdicts;
   *anything else* — including `2` (verb absent) and `127` (binary
   absent) — is INSTRUMENT FAILURE. Upstream deliberately left `1` and
   `2` unused, which is what makes this distinction possible: exit 2
   can never impersonate `could-not-look` (11). The same triage applies
   mid-sweep, so an oracle that dies after the first directory aborts
   loudly instead of silently classifying the rest as undeletable.
4. **Every outcome has its own name in the log**, per directory and in
   the summary: `DELETED`, `WOULD-DELETE`, `KEPT-not-regenerable`,
   `KEPT-could-not-look`, `KEPT-never-touch`, `ORACLE-UNAVAILABLE`. And
   whenever the freed delta is ~0 the log states *which* of these
   produced it — "nothing needed cleaning" and "nothing was examined"
   must never look alike.

`_finalize.sh` surfaces rc=6 as a loud `ERROR` line and **continues** by
default: the capsule's scientific result already landed and was already
scored, and a housekeeping-oracle outage must not retroactively mark a
successful run as failed. `CLEW_POSTRUN_CLEANUP_STRICT=1` makes it fatal
for operators who want the run to stop instead.

### Dry-run by default (new)

`scitex-storage find-recipe` is new and not yet on `develop`, so this
path **cannot be validated end-to-end**. Until it can, the cleanup
**reports what it would delete and deletes nothing**. Arming is an
explicit operator act: `CLEW_POSTRUN_CLEANUP_ARMED=1`.

Rationale: the constitution mandates dry-run for any operation whose
blast radius cannot be enumerated in advance. This one deletes
directories on a **shared** GPFS allocation (`punim0264`, shared with
another project) where a destroyed result dir is unrecoverable.
Deleting-by-default against an unreleased oracle would be exactly the
case the rule exists for. The intended sequence is: land dry-run → read
the per-candidate log from a real cohort run → arm.

Interim consequence, stated plainly: while unarmed (and, once armed,
while the verb is still absent → `could-not-look` → KEEP), this hook
reclaims **nothing**. That is not a regression in practice — it is what
the name-list was already achieving on the R/conda capsules — but it is
a regression against the plain arm's `venv`, which the old list *did*
delete. Accepted deliberately: an unvalidated deleter on shared storage
is the worse risk.

### Out of scope (deliberate)

The stale `.old` trees — `runs/cohort_a_scitex/.old` (111 archived run
dirs) and `runs/cohort_a_plain/.old` (7) — are **not** touched. They are
siblings of the run dir (`${RUNS_COHORT}/.old`), so this per-run sweep
structurally cannot reach them, and they interleave `sessions/` +
`submission/` records with `__pycache__`, so they need per-class
treatment rather than a per-run sweep. `.old` is in the never-touch list
anyway as cheap defence.

### Open question for the detector's owner

The old list also named `__pycache__`, `.pytest_cache`, `.cache`, `.uv`,
`.pip`, `.hf`, `.opt-tmp`. These are small (tens to low thousands of
inodes) and were not the incident driver, but they have no environment
marker and no `CACHEDIR.TAG`, so the structural detector will report
`not-regenerable` and they will now be kept. Whether bytecode and
tool-cache trees deserve a `cache` verdict is a detector-side question,
not a launcher-side one — deliberately NOT worked around here with a
residual name-list, which would reintroduce the exact defect this
amendment removes.

### Asymmetry with neurovista's drain (intentional)

The fix composes across two owners on the shared allocation, split by
artifact class:

- **Launcher level (paper-scitex-clew, this ADR)**: solver venvs +
  overlay + caches are **pure regenerable runtime** with zero record
  value → **DELETE**. Tarring ~59k throwaway files would just move the
  cost to space + wall-time with nothing worth keeping.
- **Worker level (neurovista)**: per-`@stx.session` session dirs are
  **record-bearing** (they feed scitex-session's upcoming DB-backed
  logging) → **tar.gz-always on session close** (7→1 inode, keeps the
  record, survives failure without a success-gate).

Both honor the same principle: *clean only what is regenerable, only
after the result lands, and never destroy result-bearing data or debug
state on failure.*

## Consequences

- A completed cohort run leaves only its result-bearing + record dirs on
  GPFS; the ~59k-inode plain-arm venv is reclaimed immediately.
- Post-hoc analysis (transcripts, clew DAG, submission) is fully intact.
- Failed runs are unaffected (full runtime kept for debugging).
- Does **not** retro-clean historical runs — that was done by hand
  during the incident (freed ~777k inodes, 100% → 89%). This ADR
  prevents *recurrence*.

### Amendment consequences (2026-07-28)

- R and conda capsules become reclaimable at all — ~97% of a capsule's
  inodes on the measured sample, which the name-list never touched.
- Nothing is deleted until `CLEW_POSTRUN_CLEANUP_ARMED=1` is set, so the
  amendment lands with zero deletion blast radius.
- The launcher gains a runtime dependency on a `scitex-storage` verb
  that is not yet released. Its absence is handled as
  `could-not-look` → KEEP → logged `detector-UNAVAILABLE`, never as a
  silent no-op and never as a licence.
- Bytecode / tool-cache dirs the old list named are now kept (see "Open
  question" above).
- A latent crash was fixed along the way: the original
  `before="$(du --inodes -s "$rundir" | cut -f1)"` runs under the
  launcher's `set -euo pipefail`, so a single unreadable subdirectory
  anywhere in the run dir made `du` exit non-zero, `pipefail` propagate
  it, and the whole cleanup abort **before** the purge loop — silently,
  because the abort happened between the two log lines. All inode
  counting now goes through `_clew_inodes`, which cannot fail.

## Follow-ups

- **Plain-arm venv should build node-local** (like the scitex arm's
  `solver-venv-sif`) so the venv never touches GPFS in the first place —
  cleanup is then a safety net, not the primary defense. Tracked on
  `inode-incident-recurrence`.
- Re-verify the freed-inode log line on the next plain-arm cohort run.
- **Read one real dry-run log** (per-candidate verdict lines from a live
  cohort run, once `scitex-storage find-recipe` is on `develop`) before
  setting `CLEW_POSTRUN_CLEANUP_ARMED=1` anywhere.
- **Wire the capsule's `input/environment/Dockerfile` as a `--spec`
  hint.** `_finalize.sh` has no capsule-dir global today, so the hint is
  currently only reachable via the function's optional trailing args or
  `CLEW_CLEANUP_SPEC_HINTS`. Plumbing the capsule path into
  `clew_finalize` is a separate small change.
- **Decide the `__pycache__` / tool-cache question** with the
  scitex-storage owner rather than re-adding a name-list here.
