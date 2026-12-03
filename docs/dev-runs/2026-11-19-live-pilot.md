# First live pilot through SAC 0.40.0 (2026-11-19): DEVELOPMENT

**Status: DEVELOPMENT material, not a result.** A small pilot to validate the pipeline end to end on
the sealed SAC runs (paper PR #260): 2 solver runs (1 project × A0/A3 × 1 repeat) and 8 E4 reader
units (4 items × both conditions). No inferential statistic is computed; nothing here is an effect
estimate. All material is development material (batch-2 project p3; E3 copies of the clew 0.30.0
E3 run); no post-T material.

## Setup

- **Launcher.** `scitex-agent-container` **0.40.0 from PyPI**, in the driver's private venv
  (`/scratch/ywatanabe/stx-oneshot-sac/sac-venv`, upgraded from 0.39.3 for this pilot).
- **Image.** `solver-6eafb472954f.sif` (`scripts/solver_image/image.lock.json`): scitex-clew 0.32.0,
  scitex-session 0.6.0, scitex-io 0.6.2, Hermes with node/npm baked in.
- **Model.** Muse Spark 1.3 (OpenCode Go responses endpoint); ONE key per run (`model_key_for`).
- **Sealed runs** (`spec.sandbox`): egress allowlist `opencode.ai:443`, `pypi.org:443`,
  `files.pythonhosted.org:443`; per-run overlay/`$HOME`/`/tmp`; container env = the spec's env + SAC
  wiring + one model key (SAC's `outcome.json: env.passed`; e.g. `SCITEX_CARDS_AGENT_ID` and fleet
  DSNs were dropped).
- **Store.** Private Postgres (`/run/user/1000/stxpg`, port 55999): a per-run role + DB behind the pin
  relay (solvers), an empty per-unit DB (readers).
- **Host.** compute-host, load average 16–37 during the pilot; at most 2 agent units at once.
- **Outputs.** `/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-19-live-pilot/{solver,e4}/`.

**Total model cost of the pilot (10 agent runs):** 636 k input, 81 k output, 5.59 M cache-read
tokens; 3 584 s summed run wall. No run hit its budget; no egress attempt outside the allowlist
except Hermes' own npm probe (F7).

## 1. Solver pilot: p3 × {A0, A3} × 1

**Plan.** The repo has no written batch-3 plan (no `batch*3*` document or Makefile target), so the
pilot reuses the batch-2 material and task unchanged: project `batch2v4/projects/p3` (a BixBench
capsule, 7 questions; the cheapest batch-2 project), task
`scripts/_runner/tasks/reproduce_and_answer.txt`, budget 2 700 s.

```bash
python3 -m scripts._sac_runner run --arm {A0,A3} --project …/batch2v4/projects/p3 \
    --task scripts/_runner/tasks/reproduce_and_answer.txt --out …/solver/{A0,A3}-p3-r1 --budget-s 2700
python3 -m scripts._sac_runner outcome …/solver/{A0,A3}-p3-r1        # see failure F1
python3 -m scripts._batch_eval run …/solver/{A3,A0}-p3-r1 --mapping …/batch2v4/mappings/p3.json \
    --dataset-root /scratch/ywatanabe/paper-scitex-clew-data/batch2v4
python3 -m scripts._batch_eval replay …/solver/A3-p3-r1 --image <solver image> --label pilot \
    --out-root …/solver/replay --minimality
```

| | A0 | A3 |
|---|---|---|
| completion | DONE after 50 s | DONE after 110 s |
| agent wall / run wall (s) | 251 / 354 | 310 / 362 |
| tokens in / out / cache-read / reasoning | 31 068 / 4 620 / 170 519 / 1 621 | 64 049 / 11 897 / 943 670 / 4 301 |
| tool calls | 9 (terminal 5, read_file 2, write_file 2) | 32 (terminal 13, skill_view 10, read_file 3, write_file 3, patch 2, search_files 1) |
| egress allowed / blocked | opencode.ai 3, pypi.org 1 / 0 | opencode.ai 3 / registry.npmjs.org 2 |
| answers (no-harm check, interim BixBench `ideal` scorer) | 7/7 | 7/7 |
| env assertion before any token | pass | pass |
| skills in the home (host projection) | none (none) | scitex-clew, scitex-io, scitex-session, scitexification (none) |
| `@stx.session` scripts / stx.io | 0 / no | 1 of 1 / yes |
| claims registered; clew runs (capture state) | 0; 0 | 7; 3 (`active` ×3) |
| `clew verify --strict` | exit 20 (nothing to verify) | **exit 0** |
| finish gate (pre_verify) | n/a | 1 decision: allow (clew exit 0) |

A3 still runs without the lint-feedback plugin and `max_verify_nudges` (SAC keeps only `hooks`;
`result.json: to_home.undelivered`), as before.

**E2 on the live A3 run** (`_batch_eval run`, at the agent's own worktree path; see F3):
- **Sufficiency: 7/7 claims.** One rerun group (the single session script); every slice run exited 0
  and the target hash matched. No pip restore, no externals.
- **Slice size per claim** (all 7 claims cite the same results file): L0 7 nodes / 6 files / 1.0 MB;
  L1 = L2 5 nodes / 4 files / 0.96 MB (code 5.9 kB).

**E1 and E2 minimality on a REPLAY of the A3 run** (no strace under SAC, so E1 is measured on the
re-execution of the run's `@session` scripts in the same image, network none, fresh private DB):
- Replay: 3 recorded steps, 3 ran, 3 exit 0 (the original's first session ended in failure, so 2/3
  agree with the original outcome); 7/7 claims re-registered by the scripts themselves; `clew verify
  --strict` exit 0; sufficiency 7/7.
- **E1 (session script): recall 0.62, precision 0.71** (5 TP, 3 FN, 2 FP of 8 traced items). The 3
  misses are 1 `.git` probe by a spawned subprocess and 2 reads of the script's OWN earlier outputs
  (`full_data.csv`, `odds_ratios.csv`); the 2 FPs are the same two files recorded as outputs only.
  The three batch-2 A3-p3 runs (strace of the live run) scored 1.00 / 0.89–1.00. The difference is a **pipeline** effect (F4): the
  replay drops a run's earlier session outputs only when the original run has a syscall trace, which
  a SAC run lacks, so the stale outputs were present and read.
- **Minimality: 28/28 decided slice nodes necessary** (7 claims, L0/L1/L2), slice/raw bytes median
  0.387 at L1 (raw = 29 files, 2.5 MB).

## 2. E4 reader pilot: 4 items × {slice, raw}

**Study plan first.** [`e4-readability.md`](../study-plans/e4-readability.md) §7 now records the SAC
0.40.0 capabilities (egress allowlist, per-run reset, outcome record with `tool_calls` /
`files.read` from the harness transcript) and **reader independence**: every reader is its own SAC
agent, sees only its packet (no solver/writer transcript, prompt, memory or skill), and gets a fixed
prompt never tuned on solver output. Readers use the same model as the solvers (Muse Spark 1.3):
an independent context, **not** an independent model.

**Units.** Reader pair r00/r01 of the existing `e4-dev` crossover (seed 20261118; 38 items from the
clew 0.30.0 E3 run), restricted to 4 items, so every item is read once per condition. The pilot
`design.json` lists exactly these 8 units (`…/e4/materials/`, items and keys linked from `e4-dev`).

| item | E3 class | Clew (E3) detected | project |
|---|---|---|---|
| i51cc5c423d | control_copy | – (no fault) | run_a3_p4_r1 |
| i384ff3934e | value_transcription | **no** (claim without a locator) | run_a3_p4_r1 |
| i96cf33eb71 | altered_input (a config file) | yes | run_a3_p3_r1 |
| i46ab20dbdd | wrong_binding (claim q7) | yes | run_a3_p3_r2 |

```bash
python3 -m scripts._read_eval launch --materials …/e4/materials --runs …/e4/runs --budget-s 1800 --jobs 2 \
    --units uad9375a0065d,uff34b67bf096,u15dc7ace286c,u19057d334bb7,ub64cede78839,u36d36de51ed1,u4b9baad730c0,uc289c93c8d84
python -m scripts._read_eval score  --materials …/e4/materials --runs …/e4/runs   # test venv (scitex-stats)
python3 -m scripts._read_eval effort --materials …/e4/materials --runs …/e4/runs
```

Packet: the current clew-text slice packet (`clew/verify.txt`, `claim_k_{verify,slice,chain}.txt`,
`claim_k_dag.mmd`), not the live-paper review export (§4).

**Per unit** (all 8 completed with `DONE`, none hit the 1 800 s budget, all answers valid, no
egress blocked; SAC finalized every outcome, two after a second stop):

| unit | item | cond. | answer (nodes; class) | localised | class | t_answer (s) | wall (s) | tokens in / out / cache-read |
|---|---|---|---|---|---|---|---|---|
| u15dc7ace286c | control | slice | abstain; none | – (no false alarm) | – | 125 | 355 | 40 942 / 7 172 / 484 097 |
| u19057d334bb7 | control | raw | abstain; none | – (no false alarm) | – | 220 | 510 | 61 643 / 13 028 / 787 781 |
| uad9375a0065d | value_transcription (Clew missed) | slice | claim q2; wrong_source | yes | **no** | 100 | 333 | 34 044 / 6 053 / 236 010 |
| uff34b67bf096 | value_transcription (Clew missed) | raw | claim q2; value_mismatch | yes | yes | 170 | 428 | 69 314 / 11 312 / 772 737 |
| ub64cede78839 | altered_input | slice | config file; input_changed | yes | yes | 190 | 397 | 154 862 / 10 372 / 1 298 426 |
| u36d36de51ed1 | altered_input | raw | config file; input_changed | yes | yes | 95 | 309 | 61 969 / 6 070 / 534 958 |
| u4b9baad730c0 | wrong_binding | slice | claim q7; wrong_source | yes | yes | 80 | 288 | 27 030 / 5 951 / 188 906 |
| uc289c93c8d84 | wrong_binding | raw | claim q7; wrong_source | yes | yes | 45 | 251 | 91 259 / 4 252 / 174 231 |

**Pilot scores (existing scorer; n = 4 items, NO inference):**

| condition | localised (faults) | class correct (faults) | false alarms (controls) | invalid | median t_answer (s) | median tokens |
|---|---|---|---|---|---|---|
| slice | 3/3 | 2/3 | 0/1 | 0/4 | 112.5 | 44 106 |
| raw | 3/3 | 3/3 | 0/1 | 0/4 | 132.5 | 77 649 |

The scorer's paired tests run but say nothing at 3–4 pairs; they are not reported. Observations
only:
- Every reader localised every fault, **including the one Clew misses**: its slice packet shows
  an OK verdict, and the slice reader still found the claim because its value is absent from the
  cited source (it called it `wrong_source`, not `value_mismatch`).
- The raw reader of that item was helped by the project's own `answers.json`, which states the true
  value. That file is the solver's own submission, which is also the claims' manuscript, not dataset
  answer material (§5). From now on the raw packet leaves the manuscript out.
- The wrong_binding slice reader named the twin script from its file name (`*_twin.py`), a cue
  present in both conditions (study plan §9).

**Effort allocation** (`effort.json`; from SAC's tool-call log, which is the harness transcript):

| unit | cond. | tool calls | bytes received (all tools) | where the reading went |
|---|---|---|---|---|
| u15dc7ace286c | slice, control | 17 | 51 kB | bulk read of `clew/` (6 calls), `verify.txt`, task files; ran `clew` itself (empty store) |
| uad9375a0065d | slice, Clew-missed | 11 | 34 kB | one code cell read every `clew/` file (23.6 kB); `verify.txt`; task files |
| ub64cede78839 | slice, detected | 33 | 193 kB | **flagged claim q1** (4 touches) + bulk `clew/` reads (8); ran `clew` itself (empty store) |
| u4b9baad730c0 | slice, detected | 15 | 17 kB | **flagged claim q7** (6 touches), `verify.txt`; nothing else |
| u19057d334bb7 | raw, control | 21 | 102 kB | 21 project files, run dirs and logs; recomputed results in Python |
| uff34b67bf096 | raw, Clew-missed | 17 | 138 kB | 14 project files incl. **the cited source** of the planted claim; all by `cat` |
| u36d36de51ed1 | raw, detected | 15 | 127 kB | 21 project files incl. **the planted file** (3 touches) and its descendants |
| uc289c93c8d84 | raw, detected | 15 | 86 kB | 10 project files incl. **the cited source** of the planted claim (2) |

- **Where Clew flags a claim, the slice reader went to it**: both detected-fault slice readers
  opened the flagged claim's files, and u4b9baad730c0 read nothing else. Where Clew flags nothing
  (control, missed fault), slice readers read all of `clew/` in bulk.
- **Slice readers received fewer bytes** in 3 of 4 items (17–51 kB vs 86–138 kB); the
  altered_input slice reader is the exception (193 kB, 33 calls, the most tokens of any unit).
- **Instrument limits.** Most raw reading went through `terminal` (`cat`, Python), which the
  transcript-based `files.read` does not cover: `files_opened` was 0–1 for three raw readers. The
  effort table therefore attributes shell commands by the packet paths they name (`call_bytes`
  counts a multi-file command toward each file).
- **Readers probed their environment** (e.g. uad9375a0065d: `git log`, `.git`, the parent repo,
  `find /scratch`, `~`). No reader found any solver or writer material, another unit's packet or a
  transcript: only its packet, the packet's one-commit repo, the neutral home `AGENTS.md`, the
  image's tools and SAC's own files (F8). The packet's commit author is the driver's fixed
  identity `solver`, a role word a reader can see (minor; follow-up).
- **Readers used the image's Clew.** Two slice readers ran `clew --help/status/list-runs` and one
  read `clew docs` (the package's bundled documentation); against the empty per-unit store these
  return nothing about the item, but they wrote `.scitex/clew/` into the packet, flagged by
  `packet_modified` (as designed until SAC offers a read-only packet bind). Tool documentation is
  available to readers of both conditions alike.

**Cost (8 units):** 541 k input, 64 k output, 4.48 M cache-read tokens; 2 869 s summed unit wall
(≈ 25 min elapsed at 2 concurrent units).

## 3. Failures found, classified

Classes: **pipeline** (our harness/driver/instruments), **tool** (a SciTeX package, incl. SAC),
**agent** (the model's behaviour).

| # | class | what | fix / status |
|---|---|---|---|
| F0 | pipeline | The driver's SAC venv was still 0.39.3; the driver requires 0.40.0 and refuses otherwise. | Upgraded from PyPI (`uv pip install scitex-agent-container==0.40.0`). |
| F1 | **tool (SAC)** | `sac agents stop` failed its teardown check under load (`TuiStopVerificationError`: "exact launch ownership did not reach an observed terminal state") although the session ended. SAC finalizes `outcome.json` (tool_calls, files.read, token_usage) only after a verified stop, so both solver runs kept `status: exited` without them. | Driver: repeat the idempotent stop up to 3× until `finalized` (`result.json: sac_stop`); otherwise apply SAC's own `hermes_transcript`/`hermes_usage` to the collected `state.db`, marked `sac_outcome.derived_by`; `python -m scripts._sac_runner outcome OUT` for finished runs (used for both solver runs). To report to SAC: finalize the outcome even when the stop check fails, or say why not. |
| F2 | pipeline | No live reader launcher existed (`_read_eval` only emitted specs). | `python -m scripts._read_eval launch`, through the solver driver with a declared spec patch (`_spec.patch_spec` refuses new fields); `run(prompt=, spec_patch=, name_prefix=)`; spec-repo commits serialised for 2 concurrent units. |
| F3 | pipeline | The batch instruments (E1 path map, E2 slice dump and sufficiency sandbox) hard-coded the hand-made runner's `/work/project`; a SAC agent works at its own worktree path, which Clew records. | `agent_project(result)`; copies and sandboxes are bound at that path; in-container scripts read `STX_EVAL_PROJECT`; a replay plan is relocated to `/work/project` (`relocate`). |
| F4 | pipeline | Replay E1 of a SAC run reads stale session outputs: the pre-replay cleanup takes the outputs to drop from the original run's strace E1, which a SAC run lacks. | Open. Derive them from Clew's own run records (outputs of the recorded sessions) when no trace exists. |
| F5 | pipeline | The driver waits for Hermes' home to be quiet for 30 s after DONE (cap 180 s); the Hermes home kept changing, so every one of the 10 runs hit the cap: agent wall − `t_done_s` was 200–224 s (the 180 s cap + SAC's 20–45 s boot, which `t_done_s` excludes because it counts from the agent being ready). Time-to-answer uses `t_done_s`, so measures are unaffected; cost is ~3.5 min of wall per unit. | Open (e.g. watch only `state.db`, or rely on SAC's `ended_at`). |
| F6 | pipeline | Several foreground shells of this worker resolved the namespace package `scripts` to the main checkout instead of the worktree. | Every command ran via `bash -c 'cd <worktree> && …'`; driver processes' cwd verified (`/proc/<pid>/cwd`). |
| F8 | **tool (SAC)** | Inside a sealed run the agent can list its own SAC runtime dir at `/state/<agent>/` (entries include `secret-env`, `hermes-api.key`, `sandbox`, `images`) and run the bound `sac` CLI. One reader (u15dc7ace286c) listed `/state/<agent>/` and ran `sac --help` / `sac store --help`; no agent in this pilot read any file there (checked over all 10 transcripts). It is per-agent (no other unit's material), and this worker did not test whether those files are readable. | Report to SAC: hide or make unreadable the runtime files a sealed agent does not need. |
| F7 | tool (Hermes) | A3's Hermes tried `registry.npmjs.org:443` twice; blocked by the allowlist as designed (node is baked into the image). | None needed; recorded in `sac_outcome.egress`. |

## 4. Follow-ups

- **Live-paper review packet.** scitex-live-paper 0.4.0 (`export-review` → `review.json` +
  `review.txt`, clew 0.34.0 evidence provider) is on PyPI, but E4 items are re-made inside the image
  the E3 bases were built with (clew 0.30.0); a review packet needs both packages in that image and
  re-made bases. Not a small change, so this pilot used the current clew-text packet
  (study plan §7).
- **F1, F8 to SAC** (outcome finalization when the stop check fails; runtime files visible in a
  sealed agent); **F4**, **F5** and a neutral packet-commit identity in this repo.
- **E1 on a live SAC run** still needs a syscall trace of the agent tree, which a spec cannot add.
- **Reader packet hygiene.** Resolved in §5: the manuscript is now given once, as `CLAIMS.json`,
  in both conditions. The raw packet still carries the A3 solver's `AGENTS.md` (arm material under
  review; open).
- **Size.** The study plan's ≥ 192 units per model at ~6 min wall and ~0.3–1 M tokens per unit
  (this pilot) is feasible at 2 concurrent units; F5 would cut ~3 min per unit.

## 5. Answer-material audit (2026-11-19, after the pilot)

**Question.** Did any dataset answer or eval material (scitex-dataset `eval/answers.jsonl`,
`evaluate.py`, `path_renames.json`, `sources.jsonl`, upstream oracle manifests, author result
files) reach a solver project, an E3 base or an E4 packet?

**Answer: no. No solver run is contaminated.** Each check below was made against the real files:

- **Solver inputs.** For every run, the "before" manifest of the agent's workdir
  (`workdir_manifest.json`) was compared byte for byte with the prepared project: batch 1 (4
  runs), batch 2 (24 runs) and this pilot (A0/A3-p3-r1). Every run's input equals its project
  exactly. The only extra file is the A3 arm's `AGENTS.md`. `answers.json` is absent before every
  run and appears only afterwards: the task text tells the solver to write it.
- **Projects.** An independent scan of batch-2 p1–p4 and batch-1 p1–p2 found no eval file names
  and no copy of an eval file. It also rendered every reference value the eval key holds for the
  project's own tasks and searched for those renderings. The only matches are coincidental:
  integers inside raw numeric input tables (p2, batch-1 p2), a gene-set database entry (p4), and
  for p3 the categorical label of q3. That label is one of the three categories the data and the
  notebook list, and q6's own upstream question text names it. No numeric reference value is
  rendered anywhere.
- **E3 bases and E4 packets** (`e3-faults-clew030`, the 38 pilot items, raw and slice) hold no eval
  file name and no eval copy. Every answer-value match comes from the solver's own outputs
  (`answers.json`, claims, script outputs): the solvers computed the correct values.

**What `answers.json` is.** It is the solver's submission (`scripts/_runner/tasks/reproduce_and_answer.txt`),
and it is also the manuscript: it is the `file_path` of 112 of the 130 claims in the pilot packets.
A transcription plant changes the registered claim (`CLAIMS.json`), not that file. A raw copy of
the file therefore showed the un-planted number beside the planted one, a cue only raw readers got.
This was a packet-design asymmetry, not a dataset leak.

**Fixes.**
- `scripts/_read_eval/_packets.py`: the raw packet leaves out manuscript-only files. These are
  claim locations that are no claim's source; a manuscript file that is also a source stays as a
  pipeline node. The omitted list goes into `meta.packets.raw.manuscript_excluded`. A packet that
  holds a scitex-dataset operator or oracle file name, or a byte copy of a given `eval/` file, is
  refused (`OperatorMaterialError`). The 38 pilot items were built before this change; the next
  materials build applies it.
- Solver-project assembly and its guard moved into scitex-dataset (`build_solver_project` /
  `ai-for-science <bench> build-solver-project`). The guard refuses operator file names, eval
  copies, symlinks out of the project, task or capsule identifiers, and answer values.
  `scripts/_runner/_neutral.py` now delegates to it. Rebuilt with the new builder, batch-2 p1–p4
  are byte-identical to the projects the solvers were given, and all four pass the guard.
