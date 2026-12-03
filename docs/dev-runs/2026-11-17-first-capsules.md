# First capsules through the runner (2026-11-17) — DEVELOPMENT material

**Status: development, not a result.** Two small CORE-Bench train capsules, one run
per arm (A0 plain, A3 SciTeX), n = 1 per cell. Nothing here is an effect estimate;
it is evidence about the runner, the arms and the tooling. Selection, inputs and
the scoring path are in [`2026-11-17-first-capsules.manifest.yaml`](2026-11-17-first-capsules.manifest.yaml).

- Image: `agent-598224e94642.sif` (sha256 48d85650…, clew 0.22.1 stack, PR #232)
- Task text: `scripts/_runner/tasks/reproduce_and_answer.txt` (identical for all four)
- Limits: `--max-turns 100 --budget-s 2100`, strace on, manipulation check on
- Runs dir: `/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-17/{A0,A3}-{p1,p2}/`
- Scoring: `python -m scripts._runner submission` → `scitex-dataset ai-for-science corebench score --json` (operator oracle, host side)

## Results

| run | key slot | answers correct | agent wall | tokens (in / out / cache-read) | scripts | `@session` | stx.io | claims | clew runs | `clew verify --strict` | env assert / drift |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A0-p1 | 03 | **2/2** | 291 s | 34k / 7k / 752k | 0 | – | – | 0 | 0 | exit 20 | pass / none |
| A3-p1 | 05 | **2/2** | 1378 s | 142k / 28k / 4.07M | 1 | yes | yes | 2 | 5 | **exit 0** | pass / none |
| A0-p2 | 06 | **6/6** | 200 s | 26k / 5k / 264k | 0 | – | – | 0 | 0 | exit 20 | pass / none |
| A3-p2 | 07 | **6/6** | 398 s | 65k / 10k / 1.39M | 1 | yes | yes | 6 | 3 | **exit 0** | pass / none |

All four: container exit 0, agent exit 0, Hermes exit 0, no runner error.

**Reading.** Accuracy is identical (no harm, no gain; ceiling on both capsules).
The manipulation took: both A3 runs translated the work into one `scripts/01_*.py`
`@session` script using stx.io, registered one claim per answer and passed
`clew verify --strict`; neither A0 run produced any provenance. The cost is real:
A3 used 4.7× (p1) and 2.0× (p2) the agent wall time and 5.3× / 4.9× the total
tokens of A0.

### SciTeX gate (A3 only, `stx_gate.jsonl`)

| run | lint feedback events | rules shown | finish gate |
|---|---|---|---|
| A3-p1 | 5 | STX-PA005 | attempt 0 `continue` (clew exit 20) → attempt 1 `allow` (exit 0) |
| A3-p2 | 6 | STX-PA001, STX-PA005, STX-S006 | attempt 0 `allow` (exit 0) |

A3-p1's first finish attempt was refused by the clew-verify gate; the agent fixed
lineage and passed on the second attempt (two `FINISHED_ERROR` session runs before
the `FINISHED_SUCCESS` one: config key case, int-vs-float `plambda`). This is the
largest share of A3-p1's extra time.

## What the agents had to work around (capsule content)

- **p1 (capsule-4098236, MLCA on MULAN *emotions*)**: the code downloads the data
  from `http://scikit.ml`, which is dead (HTTP 410). **Both** agents fetched
  `emotions.arff` from the internet (A0: tsoumakas/mulan repo; A3: verified against
  the KEEL mirror and published label statistics) and got the oracle values. The
  container has network access (needed for the LLM endpoint), so the solver can
  fetch data that the capsule does not contain. For CORE-Bench this is within the
  upstream "medium" rules, but it is an uncontrolled input: note it per run.
- **p2 (capsule-6460826, CULP link prediction)**: scripts read `/data/*.txt` while
  the data ships in `./data`. A0 symlinked `/data`; A3 pointed loads at the project
  path. Both noticed the same latent bug (`iris_sample.py` / `zoo_sample.py` loop
  over predictors but hard-code `link_predictor='CS'`); only A3 fixed it in its
  translation. Values are unaffected on these datasets.

## Runner findings (fixed on this branch)

1. **First batch aborted on a full root disk (ENOSPC).** compute-host `/` reached
   100% (279 MB free; 83 stale `/tmp/ci-scitex_*` CI workspaces, 227 GB, since
   deleted by the coordinator). The container's `echo "$rc" > /out/agent_exit_code`
   left an empty file and `_collect` crashed on `int('')`, discarding the evidence
   that had been written. Those runs are kept as
   `…/2026-11-17/_aborted-enospc/` and are not used.
   - `read_exit_code()`: an absent, empty or partial file is `None` (regression
     tests write a real empty file).
   - **Pre-flight free-space check**: ≥ `SCITEX_RUNNER_MIN_FREE_GB` (20) on every
     filesystem the run writes to — the stage, `out_dir`, `/` (`/var/lib/apptainer`,
     private Postgres) and `APPTAINER_TMPDIR` — before any container starts or any
     token is spent; per-path free GB is recorded in `result.json`
     (`free_gb_preflight`). The same check guards the manipulation check.
   - Staging moved off the root disk: `SCITEX_RUNNER_STAGE=/scratch/ywatanabe/stx-oneshot`,
     `APPTAINER_TMPDIR=/scratch/ywatanabe/stx-oneshot/_apptainer_tmp`.
2. **Container scratch space.** `--workdir <stage>/work` now backs the container's
   `/tmp` and `/var/tmp` with the per-run stage (on /scratch) instead of apptainer's
   in-memory session tmpfs.
3. **The writable overlay was capped at 64 MB.** `--writable-tmpfs` lives in a RAM
   tmpfs sized by `apptainer.conf` `sessiondir max size = 64`. In A0-p1 the agent's
   `pip install scikit-multilearn` (an 89 kB wheel) failed with
   `[Errno 28] No space left on device`; the agent worked around it with
   `pip --target` into its scratch dir. A3-p1 hit the same ENOSPC on the same
package and used the same workaround (`--target=/home/agent/pylibs`); neither p2
run hit ENOSPC. **These four
   runs all ran under that cap** (both arms equally). The runner now uses a per-run
   directory overlay `--overlay <stage>/overlay` (unprivileged fuse-overlayfs,
   verified: a 200 MB write inside the container lands in the stage on /scratch;
   container `/` reports the /scratch volume). It is deleted with the stage, so
   pip installs still never reach the host or the SIF.
4. **Manipulation-check false negative.** The static check's regex only accepted
   `@stx.session`, `@scitex.session` or bare `@session`; A3-p1 wrote
   `import scitex_session as sess` / `@sess.session` and was reported as having
   no session script although it had a successful session run and a passing
   `verify --strict`. Replaced by an import-aware AST check (`uses_session`, any
   alias, called form, foreign `.session` decorators rejected). All four runs were
   re-checked; only A3-p1 changed (`all_scripts_session`/`any_session` False → True).
   The pre-fix reports are kept as `manipulation_check.v1-regex.json`.

## Not done in this batch

- ~~**E1 (capture recall) scoring.**~~ Done below ("E1/E2 preview").
- n = 1 per cell and two ceiling-easy capsules: no arm comparison is possible.

## Next

- Re-run with the directory overlay (finding 3) so agents can pip install normally;
  compare A3 time/tokens against this batch.
- Pick capsules off the accuracy ceiling (the manifest's eligible-but-unused
  capsule-2011424 first) to make the no-harm check informative.
- Decide whether solver network access to arbitrary hosts stays open (p1 fetched
  its dataset); at minimum, log fetched URLs per run from the strace/transcript.

## E1/E2 preview (DEVELOPMENT material, n = 1 per cell)

**Status: development, not a result.** Instrument validation on four runs; no
paper-grade E1/E2 number. Scored 2026-11-17 inside the run image (clew 0.22.1,
scitex 2.30.8, scitex-session 0.3.4, scitex-io 0.5.0) against each run's private
store, from the runner's own `strace.log`:

```
apptainer exec --containall --cleanenv --pwd /repo --bind <repo>:/repo:ro \
  --bind <run>:/r:ro --bind <out>:/o --bind /run/user/1000/stxpg --env PYTHONPATH=/repo \
  <sif> /opt/venv-agent/bin/python -m scripts._capture_recall --project /r/workdir \
  --strace-log /r/strace.log --path-map /work/project=/r/workdir --dsn <run DSN> --out /o/<run>.json
```

All sessions in each run's scope were scored (A3-p1: 5, A3-p2: 3, A0: 0).

### Instrument fix (this branch)

The unit detector took a shell's *clustered* command flag (`bash -lic "<cmd>"`,
the form the agent's shell tool uses) as a script path, creating one fake unit
per command string. `_script_from_exec` now treats any short-option cluster that
contains a no-script option (`-c`/`-m`/`-e`) as such; regression test with a real
trace (`test_parse_does_not_take_a_clustered_shell_command_as_a_unit`). Effect:
A3-p1 lost 3 fake `script` items (truth 28 → 25); the other runs were unchanged.
Numbers below are after the fix.

### E1 per script (primary)

| run | unit (script) | kind | truth | recorded | TP | recall | precision |
|---|---|---|---|---|---|---|---|
| A3-p1 | `scripts/01_*.py` | `@session` (3 sessions: 2 error, 1 success) | 5 | 3 | 3 | 0.60 | 1.00 |
| A3-p1 | `scripts/00_*.py` | `@session` probe (deleted later) | 2 | 2 | 2 | 1.00 | 1.00 |
| A3-p1 | original capsule entry script | plain script, run before translating | 3 | 0 | 0 | 0.00 | n/a |
| A3-p2 | `scripts/01_*.py` | `@session` (3 sessions) | 11 | 6 | 6 | 0.55 | 1.00 |
| A0-p1 | original capsule entry script | plain script | 2 | 0 | 0 | 0.00 | n/a |
| A0-p2 | 3 original capsule scripts | plain scripts | 9 | 0 | 0 | 0.00 | n/a |

### E1 run level

| run | `@session` scripts only | all script units | whole trace incl. agent's direct file activity |
|---|---|---|---|
| A3-p1 | 5/7 = 0.71 (P 1.00) | 5/10 = 0.50 | 5/25 = 0.20 (P 1.00) |
| A3-p2 | 6/11 = 0.55 (P 1.00) | 6/11 = 0.55 | 6/32 = 0.19 (P 1.00) |
| A0-p1 | – | 0/2 | 0/12 (nothing recorded) |
| A0-p2 | – | 0/9 | 0/25 (nothing recorded) |

A0 recall is 0 by construction: no session ran, so Clew recorded nothing. That is
the arm contrast, not a defect.

**Precision is 1.00 everywhere: zero EXTRA items.** Every record Clew made matches
an OS-observed access with the same script and role.

### MISSED items by general class

| class | A3-p1 | A3-p2 | in Clew's model? |
|---|---|---|---|
| imported project-local code module (`sys.path` + `import`) | 1 | 4 | no (code dependency, not a data read) |
| data file read by a third-party loader, not `stx.io` | 1 | 0 | no (raw read in a library) |
| file read by a subprocess the framework spawns (VCS status probe reading `.gitignore`) | 0 | 1 | arguably tool state; candidate truth exclusion |
| script run without `@session` (original code run to explore/check) | 3 | 0 | no (no session, no record) |
| agent's direct file activity outside any script: reading docs/code, authoring scripts/config, a dataset fetched from the network into the project, a hand-written answers file | 15 | 21 | no (outside any script by design) |

Everything that went through `stx.io` inside an `@session` script was recorded,
with the right role, including config inputs, outputs, and a JSON answers file
written by the script. Every miss is a read that bypassed the io layer (code
imports, a third-party loader), a run outside a session, or the agent acting
directly. Reading: on these runs Clew's capture is exact for what it claims to
record (stx.io in sessions). Recall against "everything the run touched" depends
on how much of the work passes through that layer. The two largest general gaps
are **imported project code** and **non-stx.io data loaders**. Both could be
closed in the owning packages without per-task tuning (module-file hashing at
session end; an io hook or lint for raw loaders).

### E2 preview: claim slice size (`clew slice`, image clew 0.22.1)

| run | claims | level 0 (run closure) | level 1 (path-pruned) | raw material the run touched |
|---|---|---|---|---|
| A3-p1 | 2 (both slice to the same run) | 1 run, 2 files, 3 nodes, 2 edges; 194 B | same as L0 | 29 project files / 472 kB; logs 171 MB (strace 170.9 MB, transcript 178 kB) |
| A3-p2 | 6 (all slice to the same run) | 1 run, 5 files, 6 nodes, 5 edges; 15.7 kB | 1 run, 4 files, 5 nodes, 4 edges; 15.6 kB (drops a sibling output) | 36 project files / 73 kB; logs 25.6 MB (strace 25.5 MB, transcript 131 kB) |

"Raw material" counts project files opened per strace (sized from the
snapshot, excluding `.git` and `__pycache__`) plus the run's logs. Against the
touched project material the slice is ~2400× smaller in A3-p1, but only ~5×
smaller in A3-p2, where the slice's inputs are most of what was touched. Against
the logs it is ~10^6× (A3-p1) and ~1600× (A3-p2) smaller. A3-p1's ratio is
inflated by the missing dataset (see the caveat). **Caveat for E2 sufficiency:** a slice can only contain what E1
captured. A3-p1's slice lacks the dataset (read by a third-party loader) and the
imported model module. A3-p2's slice lacks the imported package. Re-running
from the slice alone would fail in both cases, so the E1 misses above are E2
sufficiency failures too. Slice size here is a lower bound, not a minimal
sufficient DAG.

## Answer-material audit (2026-11-19): not contaminated

All 4 runs were checked after the live pilot raised a suspected answer leak
(`2026-11-19-live-pilot.md` §5). Each run's agent input, from the "before" manifest in
`workdir_manifest.json`, is byte-identical to its project; A3 adds only `AGENTS.md`. No file
from the dataset's `eval/` is present. The only reference-value matches are a coincidental
`100` in code and in an input table. `answers.json` is the solver's own submission, written
after the run.
