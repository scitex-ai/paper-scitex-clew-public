# Replay of batch-2 A3 scripts on the new capture stack (2026-11-18): DEVELOPMENT material

**Status: development material, not a result.** No new LLM runs. The `@session` scripts
that the 12 batch-2 A3 agents wrote (4 projects × 3 repeats; see
[`2026-11-18-capsule-batch2.md`](2026-11-18-capsule-batch2.md)) are re-executed from each
agent's final project state, once on the OLD stack and once on the NEW stack, and both
replays are scored with the same instruments. The comparison is replay-vs-replay, never
replay-vs-agent-run. n = 3 per project; no inferential statistics. Failure descriptions
stay general (no task detail, no answers).

## Stacks

| | image | sha256 | clew | session | io | dev | scitex |
|---|---|---|---|---|---|---|---|
| old | `agent-99665cb5882b.sif` (batch 2) | `bf28496166c7…` | 0.23.0 | 0.3.5 | 0.6.0 | 0.63.0 | 2.30.8 |
| new | `solver-d84b7d163fb4.sif` | `8cd8ecb302ffe303bbf59499a28401501cf0ad8a39b86b23826ff5867ae93182` | **0.24.2** | **0.3.6** | 0.6.0 | 0.63.0 | 2.30.8 |

The new image is built by `scripts/solver_image/build.sh` on the pinned SAC v0.39.3 base
(`image.lock.json`); the lock differs from batch 2's in exactly the two pins.
scitex-dataset is not part of the solver lock, so 0.11.1 is not involved. The old image
has a different base build; both have Ubuntu 24.04.4, Python 3.12.3 and strace 6.8.

## Method (`python -m scripts._batch_eval replay …`; code in `scripts/_batch_eval/_replay*.py`)

For each A3 run, on each image:

1. **Clean copy.** Copy the agent's final workdir, then remove the following:
   - session run directories (`*_out/RUNNING|FINISHED_*`);
   - the local Clew runtime (`.scitex/clew`, which holds the claim registrations);
   - symlinks into those removed directories;
   - files that an `@session` script wrote and that did not exist before the run. These
     are taken from the run's strace truth or Clew record, intersected with the workdir
     manifest's `added` list.

   The agent's code, configs, input data, agent-made symlinks and other files are kept.
   The last removal step was added after a pilot. With stale outputs still present, a
   writer skipped rewriting an unchanged file, so the trace showed no write.
2. **Environment.** The packages the agent pip-installed into its discarded run overlay
   (from `env_assert.post_drift`, with `scitex*` excluded) are reinstalled with
   `--no-deps` into a per-replay overlay. This is the only step with network access.
   No install failed, but see the limits section.
3. **Re-execution.** The original session records are executed in start order with the
   recorded argv, cwd and interpreter, each under strace with the runner's flags. The
   network is off and the store is a fresh private database. Five `python -c` sessions
   have no code in the old record. For these, the code is recovered from the agent's own
   command in the transcript (the latest `python -c` before the session started).
4. **Claims.** A claim that the replayed scripts did not register themselves is
   re-registered with the same locator and source, with session ids mapped to the
   replay's. Then `clew verify --strict` is run.
5. **E1.** `scripts._capture_recall` runs inside the image on the replay's strace logs and
   database. It reports recall and precision per `@session` script, as in batch 2.
6. **E2.** The existing `_batch_eval` slice and sufficiency check is applied unchanged,
   with two generalisations that apply equally to both stacks:
   - **External inputs.** Inputs listed in `required_not_bundled`, or any slice input
     outside `/work/project`, are placed at their recorded path from the replay's
     `/tmp`, home or a bind. They are counted separately.
   - **Run-directory targets.** A target inside a session's run directory is looked up
     under the re-executed session's id. This resolved 1 old-stack claim and 3 new-stack
     claims.

## Results (old → new, same replays)

| stack | proj | verify --strict pass | E1 session-script R / P | L1 sufficiency | claims needing externals |
|---|---|---|---|---|---|
| old | p1 | 1/3 | 0.77 ± 0.11 / 1.00 ± 0.00 | 0/6 (+12 infeasible) | 0 |
| old | p2 | 3/3 | 0.94 ± 0.01 / 1.00 ± 0.00 | 6/9 | 0 |
| old | p3 | 3/3 | 0.93 ± 0.12 / 0.96 ± 0.06 | 21/21 | 0 |
| old | p4 | 2/3 | 0.85 ± 0.27 / 0.85 ± 0.27 | 8/12 (+3 infeasible) | 0 |
| **old** | all | **9/12** | **0.87 ± 0.15 / 0.95 ± 0.13** (pooled 116/131, 116/123) | **35/48 = 0.73** | 0 |
| new | p1 | 1/3 | 0.81 ± 0.12 / 1.00 ± 0.00 | 0/6 (+12 infeasible) | 0 |
| new | p2 | 3/3 | 0.94 ± 0.01 / 1.00 ± 0.00 | 6/9 | 0 |
| new | p3 | 3/3 | 0.93 ± 0.12 / 0.96 ± 0.06 | 21/21 | 0 |
| new | p4 | 2/3 | **1.00 ± 0.00 / 1.00 ± 0.00** | **13/13** (+2 infeasible) | 0 |
| **new** | all | **9/12** | **0.92 ± 0.10 / 0.99 ± 0.03** (pooled 123/131, 123/124) | **40/49 = 0.82** | 0 |

The replayed step outcomes are identical on both stacks: 41/53 steps exit 0, and the
same steps fail. Slice sizes are also unchanged: L0/L1/L2 nodes average 6.8/5.4/5.4, and
L2 equals L1 because nobody declared `derived_from`. 22 of the 53 steps differ from the
original outcome, mostly attempts that originally failed and now run on the final code.

**E1, what changed.**

- **Misses.** Outputs recorded at the transient `RUNNING/<sid>` path drop from 6 to 0
  (session relocation).
- **Extras.** Old-stack extras from `python -c` sessions (32 extras attributed to the
  session library's own start module) drop to 0: the session now has no script path.
  The run-dir extras drop from 6 to 0.
- **What remains on new.** 6 misses where a VCS subprocess probes `.gitignore` (one per
  CORE-Bench run) and 2 output-read-back role mismatches. These are instrument and
  model-boundary cases, not capture gaps.

**E2, what changed.** All 10 old-stack failures where an imported third-party package was
absent from the record are gone. The new record lists the packages, and the sufficiency
step restores them from PyPI. Of those 10 claims:

- 4 now reproduce (p4).
- 6 (one p1 run) move on to the next failure: a path reached through an in-project
  symlink.

On p4, the run-directory twin resolution and relocated outputs give 13/13. The
denominators differ, 48 old vs 49 new, because which claims have a producing run in
their slice changes with relocation (see infeasible below).

## Remaining failures (general classes)

| class | old | new |
|---|---|---|
| third-party package imported but absent from the record | 10 | **0** |
| input reached through an agent-made symlink INSIDE the project; the slice holds only the resolved path (filed: scitex-ai/scitex-clew#192) | 3 | 9 |
| **infeasible:** replay itself cannot re-run (see limits) | 12 | 12 |
| **infeasible:** claim source at a session run-dir path the record does not hold | 3 (old record holds the RUNNING path; claim registered later at the FINISHED path) | 2 (claim registered in-session at the RUNNING path; relocation rewrites file records but not claims — filed: scitex-ai/scitex-clew#191) |

Read+exec code capture (a batch-2 class with 6 claims) could not be measured. The only run
that loaded code this way is one that the replay cannot re-run.

**Externals.** No replayable claim needed an external input on either stack. The only
outside-project state in batch 2 is a hand-made scratch directory under `/tmp` (one p1
run). It was created by an agent shell command outside any session, so the replay never
recreates it. The `EXTERNAL_MISSING` path of 0.24.2 was therefore not exercised by this
material.

## What replay cannot reproduce (affects both stacks equally)

- **Hand-made state outside the project.** In one p1 run (6 claims), a scratch directory
  and symlink were made under `/tmp` by a shell command. Every session fails without it.
- **Packages built locally from modified source.** In one p1 run (6 claims), the agent
  patched and rebuilt a dependency in its overlay. The overlay is discarded after a run,
  and the PyPI version of the same release raises at import-time use. Batch-2 overlays
  were not kept; keeping them, or recording locally built distributions, would be needed.
- **Deleted scripts.** In one p2 run, 4 probe sessions reference scripts the agent later
  deleted. They are re-executed and fail, and no claim depends on them.
- **Final code, not historical code.** The replay re-runs the agent's final version of
  each script, so originally failing attempts now often succeed. Step outcomes are
  identical across stacks, so this does not bias the comparison.
- **`python -c` code** for 5 sessions comes from the transcript, not the record (old
  record). These are probe sessions with no claim.
- **Nondeterminism.** None was observed. Every re-produced target that ran matched its
  recorded hash, including the 13 p4 claims (statistics on fixed data).
- **Network.** The replay steps ran without network. Only the package restore (replay
  step 2, and the sufficiency pip step) used PyPI.

## Reading (development observations)

On identical material, the new stack raises per-script E1 recall from 0.87 to 0.92 and
precision from 0.95 to 0.99. L1 sufficiency rises from 0.73 to 0.82. The package-record
class (10 claims) is closed. The run-dir/relocation class shrinks from 3 to 2 infeasible
claims, but only for outputs: claims registered in-session still point at the transient
path (#191). In-project symlink indirection (#192) is now the largest remaining class
(9 claims), followed by states the replay itself cannot reconstruct. Both of those are
outside any session record.

Artefacts: `/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-18-e2-replay/runs/<label>-<cell>/evaluation/`
(`summary.json`, `replay.json`, `e1.json`, `slices.json`, `rerun_*.json`); the table above
is `python -m scripts._batch_eval replay-table …/runs --labels old new`.
