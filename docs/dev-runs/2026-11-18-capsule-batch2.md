# Capsule batch 2 through the runner (2026-11-18): DEVELOPMENT material

**Status: development material, not a result.** 4 projects × {A0 plain, A3 SciTeX} ×
3 repeats = 24 runs, so n = 3 per cell. Every A3–A0 difference below is a
development observation about the tools, runner and instruments. Nothing here
is an effect estimate, and no inferential statistics are computed. Project
selection and preparation are recorded in
[`2026-11-18-capsule-batch2.manifest.yaml`](2026-11-18-capsule-batch2.manifest.yaml)
(`final_ready_set`: p1 and p2 are notebook-entry CORE-Bench capsules; p3 and p4 are BixBench capsules).
This report keeps failure descriptions general. It contains no task-specific
detail and no answers.

## Setup

- **Image:** `agent-99665cb5882b.sif` (sha256 bf28496166c7…). Stack: clew 0.23.0 (audit-hook
  capture), scitex-session 0.3.5, scitex-io 0.6.0, scitex-dev 0.63.0, scitex 2.30.8.
- **Runner:** `scripts/_runner` (origin/develop a036771). Agents use one-shot Hermes inside
  apptainer with `--trace --check`. Egress is the allowlist default (model endpoint + PyPI);
  each run has its own Postgres role and DB behind the pin relay; the overlay, workdir and
  stage live on /scratch.
- **Task text:** `scripts/_runner/tasks/reproduce_and_answer.txt`, identical for all 24 runs.
- **Limits:** `--max-turns 150 --budget-s 2700` (45 min of agent wall time). The runner
  kills a run at budget + 300 s.
- **Driver:** [`2026-11-18-capsule-batch2.driver.py`](2026-11-18-capsule-batch2.driver.py).
  The 24 cells are shuffled with `random.Random(20261118)`, and at most 3 runs execute at
  once. Before every launch the driver re-probes the keys and takes an alive slot that is
  not in use, round-robin. It also checks for ≥ 50 GB free on `/` and `/scratch`; the
  runner's own pre-flight uses the same threshold. Progress is resumable through
  `state.json`, which lists finished runs, attempts and every key probe.
- **Key liveness before launch** (2026-11-17T08:23Z): `OPENCODE_GO_API_KEY_03`…`_08` were
  all alive (HTTP 200). No slot went dead during the batch.
- **Free space before launch:** 211 GB on `/` and 1.2 TB on `/scratch`. Host load was
  about 6 on 32 cores.
- **Outputs:** `/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-18-batch2/<arm>-<proj>-r<k>/`.
  Each run's evaluation is in `<run>/evaluation/`; the aggregate tables are in `tables.md`.

**Completion: 24/24 finished, 0 retries, 0 missing, no quota stop.** Three runs hit the
45-minute budget and were killed by the runner (exit 124): A0-p4-r1, A0-p4-r2 and
A3-p4-r1. They are kept and scored as they stand. A3-p4-r1 left no final transcript
event, so its tokens are missing; its token means are over the other 11 A3 runs.
Every run passed the environment assertion. Post-run probes show only the agent's own
pip installs into the per-run overlay (0–36 packages added or changed per run, similar
between arms within a project), and the login python never changed.

## Evaluation (`scripts/_batch_eval`, operator side)

Per run, everything is written to `<run>/evaluation/`:

- env assertion
- manipulation check, including `clew_capture_states`
- `clew verify --strict` and the claim count
- answer correctness against the operator oracle (secondary; a no-harm check only)
- tokens and agent wall time
- egress audit
- **E1:** `python -m scripts._capture_recall --strace-log … --path-map /work/project=… --dsn …
  --session …`, run inside the image against a CLONE of the run DB (`createdb -T`).
  Scores are per unit (script); "session" scripts are those decorated with `@session`
  under the import-aware check. Every missed item is put into a general class.
- **E2:** for every claim, `clew slice --compare` and `--level 0/1/2` are run inside the
  image, then the slice's file bytes are compared with the raw material: project files
  the run touched according to strace, plus the logs.
- **E2 sufficiency** is checked inside the image in a fresh, empty `/work/project`. Only
  the level-1 slice is copied in:
  - the slice's input files
  - the slice runs' recorded `script_path`
  - the code modules Clew recorded (`capture.code_inputs`)
  - the parent directories of the outputs those runs recorded

  The slice runs are then executed in recorded order, with the recorded argv, cwd and
  interpreter. Network is off and the store is a fresh private DB. Any distribution in
  the run's recorded `packages` that differs from the image is pip-restored first, in a
  separate network-on step. A claim counts as sufficient when every slice run exits 0
  and the target file's sha256 equals the slice's recorded hash (or the value re-read
  through the claim's JSON pointer matches).

Two instrument notes:

- **BixBench scoring.** scitex-dataset 0.11.0 `bixbench score` compares against the oracle
  payload's boolean `answer` flag instead of `ideal`, so every BixBench task scores `wrong`.
  Filed as scitex-ai/scitex-dataset#115. Until a release fixes it, p3 and p4 are re-scored
  by `scripts/_batch_eval/_bix_ideal.py`, which uses the package's own comparators on
  `ideal`: `(lo,hi)` is treated as an interval, numbers use the sig-fig policy, and strings
  use `score_string`. p1 and p2 use the unmodified `corebench score` CLI.
- **Output directories in the sandbox.** The first sufficiency pass did not recreate the
  directories that the recorded outputs live in. Two p2 runs then failed only because the
  original code writes into a pre-existing directory. The protocol was fixed before the
  numbers below (parent directories of recorded outputs are created), and every A3 run
  was re-evaluated under it.

## Results per arm × project (mean ± SD over 3 repeats)

| arm | proj | accuracy | verify pass | claims | E1 session-script R / P | L1 slice nodes | L1 slice MB | sufficiency (claims) | tokens (M) | agent wall (s) |
|---|---|---|---|---|---|---|---|---|---|---|
| A0 | p1 | 0.00 ± 0.00 | 0/3 | 0 | – | – | – | – | 2.93 ± 1.79 | 1056 ± 372 |
| A0 | p2 | 1.00 ± 0.00 | 0/3 | 0 | – | – | – | – | 2.03 ± 0.60 | 300 ± 34 |
| A0 | p3 | 1.00 ± 0.00 | 0/3 | 0 | – | – | – | – | 0.22 ± 0.04 | 190 ± 193 |
| A0 | p4 | 0.61 ± 0.10 | 0/3 | 0 | – | – | – | – | 8.35 ± 0.68 | 2590 ± 710 |
| **A0** | all | **0.65 ± 0.43** (41/66) | **0/12** | 0 | – (records 0 by construction) | – | – | – | **3.38 ± 3.28** | **1034 ± 1061** |
| A3 | p1 | 0.00 ± 0.00 | 3/3 | 6 | 0.82 ± 0.08 / 1.00 ± 0.00 | 7.3 ± 0.6 | 35.5 | 0/18 | 5.81 ± 1.80 | 1064 ± 517 |
| A3 | p2 | 1.00 ± 0.00 | 3/3 | 3 | 0.94 ± 0.02 / 0.97 ± 0.05 | 10.3 ± 0.6 | 134.1 | 6/9 | 6.33 ± 3.85 | 558 ± 160 |
| A3 | p3 | 1.00 ± 0.00 | 3/3 | 7 | 1.00 ± 0.00 / 0.96 ± 0.06 | 5.0 ± 0.0 | 0.96 | 21/21 | 0.75 ± 0.06 | 259 ± 169 |
| A3 | p4 | 0.50 ± 0.17 | 2/3 | 5 | 0.86 ± 0.24 / 0.86 ± 0.24 | 4.9 ± 2.6 | 24.6 ± 10.7 | 7/12 feasible (+3 infeasible) | 9.50 ± 2.54 | 2492 ± 481 |
| **A3** | all | **0.62 ± 0.44** (39/66) | **11/12** | **5.2 ± 1.5** | **0.90 ± 0.13 / 0.95 ± 0.12** | **6.9 ± 2.6** | – | **34/60 = 0.57** (per-run mean 0.53 ± 0.50) | **5.24 ± 3.79** | **1093 ± 950** |

**Reading (development observations, n = 3):**

- **No-harm check.** Accuracy is identical on p1 (0/6 in all six runs; neither arm reproduced
  this capsule in this environment), p2 (all correct) and p3 (all correct). On p4, A3
  answered 9/18 and A0 answered 11/18. Both arms had one budget-killed run on p4, and A3
  left one question unanswered in each p4 run. The A3 p4 deficit is 2 questions over 3
  repeats, and it is the only non-identical cell.
- **Manipulation took in every A3 run.** In 12/12 A3 runs, research code was written as
  `scripts/*.py`, at least one `@session` script succeeded, stx.io was used, and every
  recorded session has `clew_capture_states = {active: …}` (the audit hook was installed).
  Each A3 run registered one claim per answered question (p4: 5 claims for 6 questions). 11/12 passed `clew verify --strict`. The
  exception is A3-p4-r1: it was killed at the budget after the finish gate had returned
  `continue` (clew exit 11). A0 recorded nothing in 12/12 runs (verify exit 20, no store
  content). The A3 finish gate refused a first finish attempt once (A3-p1-r2, exit 20 →
  fixed → exit 0).
- **Cost.** A3/A0 ratios of mean tokens are p1 2.0×, p2 3.1×, p3 3.4× and p4 1.1×. Ratios
  of mean wall time are p1 1.0×, p2 1.9×, p3 1.4× and p4 1.0×. On the two long BixBench
  projects, cost is dominated by the analysis, not by the SciTeX work.

## E1: capture per `@session` script (scored inside the image)

The A3 per-script recall over all 12 runs is 0.90 ± 0.13 and precision is 0.95 ± 0.12.
Recall was 1.00 in 6/12 runs. Recall over the whole trace, including the agent's direct
file activity, is 0.22–0.56: most of what a run touches happens outside any script, by
design. A0 is 0 by construction because no session ran (truth sets of 5–113 items per
run, none recorded).

**MISSED items by general class** (all 24 runs):

| class | A0 | A3 | in Clew's model? |
|---|---|---|---|
| agent's direct file activity outside any script | 306 | 223 | no (by design) |
| script run without `@session` | 76 | 10 | no (no session, no record) |
| notebook executed or edited outside any session | 13 | 13 | no |
| VCS/tool probe by a spawned subprocess (`.gitignore` read) | 0 | 6 | candidate truth exclusion |
| output recorded at the transient `RUNNING/<sid>` path (directory renamed at close) | 0 | 5 | **yes: capture gap** |
| project code module read but not recorded (code executed via read+exec, not import) | 0 | 1 | gap (import-time capture only) |
| data file read but not recorded | 0 | 1 | gap (mechanism not established) |
| output written but not recorded | 0 | 1 | gap (mechanism not established) |

**EXTRA records** (precision < 1) fall into three general classes:

- **A session started from `python -c`** is attributed to the session library's own
  `_lifecycle/_start.py`, with the library's modules recorded as code inputs. This
  accounts for 32 of the 40 extras and happened in 4 runs.
- **Outputs recorded at the transient `RUNNING/<sid>` path** (5 extras). The OS sees the
  final path, so each such output is scored both MISSED and EXTRA.
- **An output read back as an input** (3 extras).

Compared with batch 1 (clew 0.22.1), the audit hook now records imported project-local
modules and non-stx.io reads that batch 1 missed: one miss of each class remains,
against batch 1's two largest gaps.

## E2: claim slices and sufficiency (A3, 63 claims)

**Slice size**, as the mean over the claims of each run:

- **Nodes, L0 / L1 / L2:** p1 8–10 / 7–8 / 7–8; p2 12–17 / 10–11 / 10–11; p3 6–8 / 5 / 5;
  p4 2–9 / 2–8 / 2–8.
- **L2 never pruned further than L1**, because no tool recorded `derived_from`.
- **Slice bytes:** in 10 of 12 runs, the project material the run touched is only
  1.00–1.05× the size of the level-1 slice's files. The slice inputs are most of the
  touched bytes, so the slice is not small in bytes. The other two runs (one p3, one p4)
  give 1.9× and 2.5×.
- **Against the logs** (strace + transcript), the L1 slice is 0.3–15× smaller.

The byte saving is therefore not where the slice helps on these projects. The slice
names 5–11 nodes out of tens of touched files and hundreds of MB of logs.

**Sufficiency:**

- 60 claims had a level-1 slice with at least one run. **34/60 (0.57)** reproduced their
  recorded hash when only the slice was re-executed: p3 21/21, p2 6/9, p4 7/12 and p1 0/18.
- 3 claims were infeasible: they come from the budget-killed run, and their slice holds
  no run.

The 26 failures fall into these general classes:

| class | claims | in the record? |
|---|---|---|
| third-party package imported by the script is absent from the recorded `packages` (only the scitex dependency closure is recorded) | 10 | no: scitex-ai/scitex-session#64 |
| project code loaded by read+exec instead of import, so not in `code_inputs` | 6 | no |
| state outside the project created by hand (a pre-made scratch directory under `/tmp`) | 6 | no (outside any project record) |
| path indirection created by the agent (a symlink that lets the script find its config from another cwd) | 3 | no (Clew records the resolved path) |
| claim bound to an output at the transient `RUNNING/<sid>` path, so re-execution never produces that path | 1 | wrong path: scitex-ai/scitex-session#66 |

E1 misses become E2 failures: a slice can contain only what was captured.

The two largest sufficiency classes are general environment and code-identity gaps
(packages and exec'd code), not data gaps. p3, the one project where scripts imported
only image-provided packages and read data directly, reproduced 21/21.

## Egress audit (egress_blocked.jsonl; allowlist mode in all 24 runs)

The allowed tunnels across the batch went to the model endpoint and PyPI only: `pypi.org`
756, `files.pythonhosted.org` 167, `opencode.ai` 251. Blocked attempts are listed below
by general host class. "Agent phase" means after the first tool call. Each run's single
start-up attempt comes from the agent runtime itself and is counted separately.

| blocked (agent phase) | A0 | A3 |
|---|---|---|
| biological annotation service/database | 71 | 93 |
| web/AI search | 69 | 9 |
| data/paper repository, DOI or web archive | 24 | 12 |
| OS package repository | 24 | 2 |
| package index (not allowlisted) | 17 | 24 |
| code hosting or code mirror | 13 | 16 |
| agent-runtime self-update / tool bootstrap | 2 | 12 |
| other | 2 | 3 |
| refused DNS lookups | 20 | 36 |
| runtime start-up (before the first tool call) | 12 | 12 |
| agent tool calls containing a network fetch (non-PyPI) | 71 | 77 |
| runs with ≥ 1 blocked agent-phase attempt | 6 | 12 |

**Attempts to reach published material** (code hosting, paper or data repositories and
DOIs, web search) totalled 106 for A0 and 37 for A3. All of them were blocked; no
non-allowlisted host was reached. These attempts are concentrated in the BixBench
projects, where agents tried to fetch annotation databases the analysis needs. CORE-Bench runs made
1–5 blocked attempts each; in one of them the agent searched a code-hosting site for the
original repository, and the search was blocked. The batch-1
caveat (solvers fetching data from the open internet) does not apply to this batch.

## General failure classes (for the owning packages)

1. **Recorded environment omits imported third-party packages**, which blocks re-execution
   from the record. (scitex-session#64)
2. **A session started without a script (`python -c`) is attributed to library code**,
   which produces spurious records. (scitex-session#65)
3. **Outputs written into the session's run directory are recorded at the pre-rename
   `RUNNING/` path.** This causes E1 misses and extras and a claim that points at a
   transient path. (scitex-session#66)
4. **Code identity is captured at import time only.** Project code executed via read+exec,
   and helper state (scratch directories, symlinks) made by the agent outside a session,
   are not in the record.
5. **A budget-killed run leaves sessions and claims without a finished run.** The claims
   are unverifiable and their slices are empty. This is a runner/budget issue, not a
   capture issue.
6. **Instrument:** the BixBench oracle scorer reads the wrong field (scitex-dataset#115).
   An interim re-score against `ideal` is used here.

## Not done / next

- The no-harm signal is weak: two projects are at the ceiling in both arms, and one is at
  zero in both arms. p4 is the only informative project, with n = 3.
- E2 minimality (node ablation) was not run. L2 equals L1 everywhere because no
  `derived_from` was declared.
- Re-run sufficiency after scitex-session#64 and #66 are released. Those two classes
  account for 11 of the 26 failures.

## Answer-material audit (2026-11-19): not contaminated

All 24 runs were audited after the live pilot raised a suspected answer leak
(`2026-11-19-live-pilot.md` §5). Each run's agent input, from the "before" manifest in
`workdir_manifest.json`, is byte-identical to its prepared project; A3 adds only `AGENTS.md`.
No file name and no copy from the dataset's `eval/` (`answers.jsonl`, `evaluate.py`,
`path_renames.json`, `sources.jsonl`) is present in any project.

Every reference value of a project's own tasks was rendered and searched for. The only matches
are coincidental: integers inside raw input tables (p2), a gene-set database entry (p4), and
p3's categorical q3 label, which appears as an input category and in another upstream
question's text. No numeric reference value appears.

`answers.json` is the solver's own submission, written after the run. The results above stand.
Rebuilt with scitex-dataset's guarded `build_solver_project`, p1–p4 come out byte-identical to
these projects and pass its guard.
