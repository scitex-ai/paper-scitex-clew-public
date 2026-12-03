# E2 minimality (node ablation) and slice size (2026-11-18): DEVELOPMENT material

**Status: development material, not a result.** No new LLM runs. The instruments are run on
the synthetic E2 probes and on a replay of the batch-2 A3 scripts (the same 12 runs as
[`2026-11-18-e2-replay-new-stack.md`](2026-11-18-e2-replay-new-stack.md)). n = 3 per
project; no inferential statistics. Failure descriptions stay general (no task detail).

Every number below is printed by `python -m scripts._batch_eval minimality-table` (or
`probes-table` / `replay-table`) over the artefacts listed at the end, and pasted verbatim.

## Instruments (`scripts/_batch_eval/_minimality.py`)

**Minimality** is decided empirically by node ablation. Clew's own view of what is needed is
never consulted.

1. For each claim and slice level L ∈ {0, 1, 2}, the level's `clew slice --json` is turned into
   a re-execution plan (`_e2.slice_plan`, the same function the sufficiency check uses).
   Plans that are identical across claims or levels are executed once.
2. **Control.** The unablated plan is re-run first. If it does not reproduce the claim (target
   hash, or claim value when the claim has a locator), the claim/level is reported as
   *skipped* with that reason. It is never dropped.
3. **Ablation.** Each ablatable node is ablated alone, and the slice is re-run in the SAME
   sandbox as the sufficiency check (`_e2.sufficiency`): fresh empty sandbox, network none,
   fresh private database, snapshot read-only.

| class | node | deciding ablations (necessary if ANY breaks the claim) | also run |
|---|---|---|---|
| run | a slice run (recorded session) | **skip**: not executed, so its outputs are absent | |
| input | a non-produced slice file inside the project | **perturbed** and **truncated**: hash-different placeholders | absent |
| external | the same, outside the project | **perturbed**, **truncated** | absent |
| code | a file a slice run loaded as code | **absent** | |
| script | a run's own script that is also a slice file | **absent** | |

- **Placeholders** (`_perturb.py`). There are two:
  - *perturbed* (values): UTF-8 text is ROT13'd (letters) with digits rotated by 1.
    Punctuation, whitespace and line structure stay, so CSV/TSV/JSON/YAML still parse but every
    name and value differs. Non-text files are replaced by their bitwise complement. That makes
    a binary input fail to parse, which biases it towards "necessary"; this bias works against
    finding unnecessary nodes.
  - *truncated* (structure): only the first half of the lines is kept (of the bytes, for a
    single-line or binary file). This catches claims that depend on a file's row count or
    size, which rotation preserves.
- **Necessary** means at least one deciding ablation breaks the claim: the target is not re-produced
  with its recorded hash, and the value (when a locator exists) does not re-read.
- **Read-but-content-unused** (`exec_only`) means removing the file breaks the run, but neither
  placeholder breaks the claim.
- **Not ablated.** Files a slice run produced (the target and intermediates) are re-produced,
  never copied, so they are not ablated. They are counted as `n_produced`.
- **Fraction necessary** is necessary / decided ablatable nodes, per claim and pooled.
- **Cost cap.** At most 80 ablations per plan. Nodes over the cap are listed as such.

**Size.** For each claim and level, the instrument reports Clew's counts (nodes, edges, files,
runs) and the *reviewer view* of the slice: the distinct files a reader opens (slice files
plus the slice runs' scripts) and their bytes. These are compared with:

- **(a) the L0 closure**, measured the same way;
- **(b) the raw material a reviewer would otherwise read**: every regular file in the project
  after the run, symlinks not followed, excluding only the VCS directory `.git/` and the SciTeX
  runtime directory `.scitex/` (Clew's own store). The raw material contains:
  - the session logs (`<script>_out/<state>/<id>/logs/`, i.e. each session's stdout and stderr);
  - the rest of the session run directories (configs, outputs);
  - the project's code, configs, data and outputs.

  These parts are reported separately in `minimality.json` (`raw.parts`).

Ratios are slice / L0 and slice / raw, each as a per-claim median.

## Ground truth: the `minimal_decoy` probe

The minimal answer is known by construction:

- `01_prep` reads `data/signal.csv` and writes `clean.csv`, plus a side `summary.json` that
  nobody reads.
- `02_stat` reads `clean.csv` and `data/decoy.csv`. It discards the decoy, writes `stat.json`
  and registers the claim.
- `03_unrelated` reads `data/other.csv`.

Expected:
- necessary: `data/signal.csv`, `run:01_prep`, `run:02_stat`;
- unnecessary: `data/decoy.csv`, which is also read-but-content-unused;
- absent from the L1 slice: `other.csv`, `03_unrelated`, `summary.json`, `other_sum.json`.

The probe's `expect.minimality` encodes this, and `judge_minimality` checks it.

## Stack and how to reproduce

- Image `solver-a881ba710932.sif` (sha256 `995f530fe9a0…`, `scripts/solver_image/image.lock.json`):
  clew 0.26.0, session 0.4.0, io 0.6.2.
- `make e2-probes` runs all probes, sufficiency and minimality, then prints both tables.
  The output root is `E2_PROBES_OUT`.
- `make e2-batch2` replays the 12 batch-2 A3 runs, the same inputs as the replay doc
  (`/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-18-batch2/A3-*`). It uses label `cur` and
  the `--minimality` flag, then prints `replay-table` and `minimality-table`.
- The tables below were produced as follows. First the two make targets. Then a second
  `python -m scripts._batch_eval minimality <dirs>` pass over the same directories, after the
  structural placeholder was added (see "Instrument fix" below).

## Probes (all 14 PASS; `probes-table`)

| probe | steps | verify --strict rc | E1 recall | E1 precision | E1 ext recall | E1 ext precision | E1 pooled R / P | E2 sufficient | checks | result |
|---|---|---|---|---|---|---|---|---|---|---|
| dash_c | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| exec_code | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| external_input | 1/1 | 0 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 / 1.00 | 1/1 | all hold | PASS |
| external_missing | 2/2 | 22 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 / 1.00 | 0/1 | all hold | PASS |
| minimal_decoy | 3/3 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| nb_plain_read | 1/1 | 0 | 1.00 | 0.80 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| nb_plain_read_argvreset | 1/1 | 0 | 1.00 | 0.80 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| nb_run_script | 1/1 | 0 | n/a | 0.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| nb_stxio | 1/1 | 0 | 1.00 | 0.80 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| nb_stxio_argvreset | 1/1 | 0 | 1.00 | 0.80 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| nonvcs_layout | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| rundir_claim | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| symlinks | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| third_party | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |

### Minimality and size, probes (`minimality-table … --prefix probe-`)

| run | level | claims ablated (skipped) | necessary nodes / decided (pooled) | per-claim fraction necessary, median | unnecessary by class | read-but-content-unused | slice nodes, median | slice/L0 nodes, median | slice/L0 bytes, median | slice/raw files, median | slice/raw bytes, median | raw files / bytes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| probe-dash_c | L0 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.333 | 0.00319 | 6 / 8454 |
| probe-dash_c | L1 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.333 | 0.00319 | 6 / 8454 |
| probe-dash_c | L2 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.333 | 0.00319 | 6 / 8454 |
| probe-exec_code | L0 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.147 | 10 / 10631 |
| probe-exec_code | L1 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.147 | 10 / 10631 |
| probe-exec_code | L2 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.147 | 10 / 10631 |
| probe-external_input | L0 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.5 | 0.0983 | 6 / 10053 |
| probe-external_input | L1 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.5 | 0.0983 | 6 / 10053 |
| probe-external_input | L2 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.5 | 0.0983 | 6 / 10053 |
| probe-external_missing | L0 | 0 (1) | 0/0 | – | – | 0 | 3 | 1 | 1 | 0.5 | 0.098 | 6 / 10120 |
| probe-external_missing | L1 | 0 (1) | 0/0 | – | – | 0 | 3 | 1 | 1 | 0.5 | 0.098 | 6 / 10120 |
| probe-external_missing | L2 | 0 (1) | 0/0 | – | – | 0 | 3 | 1 | 1 | 0.5 | 0.098 | 6 / 10120 |
| probe-minimal_decoy | L0 | 1 (0) | 3/4 | 0.75 | input 1 | 1 | 7 | 1 | 1 | 0.318 | 0.056 | 22 / 29302 |
| probe-minimal_decoy | L1 | 1 (0) | 3/4 | 0.75 | input 1 | 1 | 6 | 0.857 | 0.988 | 0.273 | 0.0554 | 22 / 29302 |
| probe-minimal_decoy | L2 | 1 (0) | 3/4 | 0.75 | input 1 | 1 | 6 | 0.857 | 0.988 | 0.273 | 0.0554 | 22 / 29302 |
| probe-nb_plain_read | L0 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.136 | 8 / 11414 |
| probe-nb_plain_read | L1 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.136 | 8 / 11414 |
| probe-nb_plain_read | L2 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.136 | 8 / 11414 |
| probe-nb_plain_read_argvreset | L0 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.15 | 8 / 11420 |
| probe-nb_plain_read_argvreset | L1 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.15 | 8 / 11420 |
| probe-nb_plain_read_argvreset | L2 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.15 | 8 / 11420 |
| probe-nb_run_script | L0 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.108 | 8 / 12027 |
| probe-nb_run_script | L1 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.108 | 8 / 12027 |
| probe-nb_run_script | L2 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.108 | 8 / 12027 |
| probe-nb_stxio | L0 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.125 | 8 / 11352 |
| probe-nb_stxio | L1 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.125 | 8 / 11352 |
| probe-nb_stxio | L2 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.125 | 8 / 11352 |
| probe-nb_stxio_argvreset | L0 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.139 | 8 / 11358 |
| probe-nb_stxio_argvreset | L1 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.139 | 8 / 11358 |
| probe-nb_stxio_argvreset | L2 | 1 (0) | 4/4 | 1 | – | 0 | 5 | 1 | 1 | 0.5 | 0.139 | 8 / 11358 |
| probe-nonvcs_layout | L0 | 1 (0) | 3/3 | 1 | – | 0 | 4 | 1 | 1 | 0.5 | 0.107 | 8 / 9672 |
| probe-nonvcs_layout | L1 | 1 (0) | 3/3 | 1 | – | 0 | 4 | 1 | 1 | 0.5 | 0.107 | 8 / 9672 |
| probe-nonvcs_layout | L2 | 1 (0) | 3/3 | 1 | – | 0 | 4 | 1 | 1 | 0.5 | 0.107 | 8 / 9672 |
| probe-rundir_claim | L0 | 1 (0) | 1/1 | 1 | – | 0 | 2 | 1 | 1 | 0.333 | 0.0751 | 6 / 9621 |
| probe-rundir_claim | L1 | 1 (0) | 1/1 | 1 | – | 0 | 2 | 1 | 1 | 0.333 | 0.0751 | 6 / 9621 |
| probe-rundir_claim | L2 | 1 (0) | 1/1 | 1 | – | 0 | 2 | 1 | 1 | 0.333 | 0.0751 | 6 / 9621 |
| probe-symlinks | L0 | 1 (0) | 3/3 | 1 | – | 0 | 4 | 1 | 1 | 0.444 | 0.135 | 9 / 10509 |
| probe-symlinks | L1 | 1 (0) | 3/3 | 1 | – | 0 | 4 | 1 | 1 | 0.444 | 0.135 | 9 / 10509 |
| probe-symlinks | L2 | 1 (0) | 3/3 | 1 | – | 0 | 4 | 1 | 1 | 0.444 | 0.135 | 9 / 10509 |
| probe-third_party | L0 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.429 | 0.0981 | 7 / 9816 |
| probe-third_party | L1 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.429 | 0.0981 | 7 / 9816 |
| probe-third_party | L2 | 1 (0) | 2/2 | 1 | – | 0 | 3 | 1 | 1 | 0.429 | 0.0981 | 7 / 9816 |
| **all** | L0 | 13 (1) | **40/41 = 0.98** | 1 | input 1 | 1 | 4.5 | 1 | 1 | 0.5 | **0.108** | |
| **all** | L1 | 13 (1) | **40/41 = 0.98** | 1 | input 1 | 1 | 4.5 | 1 | 1 | 0.5 | **0.108** | |
| **all** | L2 | 13 (1) | **40/41 = 0.98** | 1 | input 1 | 1 | 4.5 | 1 | 1 | 0.5 | **0.108** | |

| skip reason (claims) | L0 | L1 | L2 |
|---|---|---|---|
| control re-run of the unablated slice does not reproduce the claim | 1 | 1 | 1 |

**Ground truth recovered.** On `minimal_decoy`, all `expect.minimality` checks hold:

- necessary: `data/signal.csv` and both chain runs;
- unnecessary: `data/decoy.csv`, which is also read-but-content-unused (its absence crashes
  `02_stat`; neither placeholder changes the claim);
- L1 omits the unrelated script, its input and the side output. L0 holds the side output
  (7 vs 6 nodes).

The probes' only unnecessary node is that decoy. The only skipped claim is
`external_missing`, whose control does not reproduce by design: the external input is
deleted.

**Instrument fix (made while validating, before the batch-2 numbers were read).** With the
value-rotating placeholder alone, the `symlinks` probe reported 2 of 3 nodes unnecessary.
Its claim is a line count, and rotation keeps line structure. That was a blind spot of the
instrument, not of Clew. A second, structural placeholder (truncate to the first half) was
added. A node is now necessary when either placeholder breaks the claim, and `symlinks`
gives 3/3. The decoy is still unnecessary under both placeholders.

## Batch-2 A3 replay on the current stack

### Sufficiency and E1 (`replay-table … --labels cur`)

| stack | proj | runs | replay steps agreeing with original outcome | claims re-registered by scripts / by replay | verify --strict pass | E1 session-script R / P | sufficiency | claims needing externals (sufficient) |
|---|---|---|---|---|---|---|---|---|
| cur | p1 | 3 | 5/9 | 0 / 18 | 1/3 | 0.81 ± 0.12 / 1.00 ± 0.00 | 6/6 (+12 infeasible) | 0 (0) |
| cur | p2 | 3 | 12/18 | 6 / 3 | 3/3 | 0.94 ± 0.01 / 1.00 ± 0.00 | 9/9 | 0 (0) |
| cur | p3 | 3 | 3/6 | 21 / 0 | 3/3 | 0.93 ± 0.12 / 0.96 ± 0.06 | 21/21 | 0 (0) |
| cur | p4 | 3 | 11/20 | 12 / 3 | 3/3 | 1.00 ± 0.00 / 1.00 ± 0.00 | 15/15 | 0 (0) |
| **cur** | all | 12 | | | 10/12 | 0.92 ± 0.10 / 0.99 ± 0.03 | **51/51 = 1.00** | 0 (0) |

| remaining failure class | cur |
|---|---|

Compared with the 0.24.2 replay (40/49), L1 sufficiency is now 51/51. The 12 infeasible
claims are the same p1 cases as before: their slice holds no recorded run because the replay
cannot re-run the sessions (state made by hand outside the project, or a locally rebuilt
dependency; see the replay doc). They appear as `slice has no recorded run` below, and are
counted, never dropped.

### Minimality and size (`minimality-table … --prefix cur-`)

| run | level | claims ablated (skipped) | necessary nodes / decided (pooled) | per-claim fraction necessary, median | unnecessary by class | read-but-content-unused | slice nodes, median | slice/L0 nodes, median | slice/L0 bytes, median | slice/raw files, median | slice/raw bytes, median | raw files / bytes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cur-A3-p1-r1 | L0 | 0 (6) | 0/0 | – | – | 0 | 1 | 1 | – | 0.00813 | 0 | 123 / 611589339 |
| cur-A3-p1-r1 | L1 | 0 (6) | 0/0 | – | – | 0 | 1 | 1 | – | 0.00813 | 0 | 123 / 611589339 |
| cur-A3-p1-r1 | L2 | 0 (6) | 0/0 | – | – | 0 | 1 | 1 | – | 0.00813 | 0 | 123 / 611589339 |
| cur-A3-p1-r2 | L0 | 0 (6) | 0/0 | – | – | 0 | 1 | 1 | – | 0.00758 | 0 | 132 / 611645943 |
| cur-A3-p1-r2 | L1 | 0 (6) | 0/0 | – | – | 0 | 1 | 1 | – | 0.00758 | 0 | 132 / 611645943 |
| cur-A3-p1-r2 | L2 | 0 (6) | 0/0 | – | – | 0 | 1 | 1 | – | 0.00758 | 0 | 132 / 611645943 |
| cur-A3-p1-r3 | L0 | 6 (0) | 36/42 | 0.857 | input 6 | 6 | 8 | 1 | 1 | 0.0615 | 0.0581 | 130 / 611646541 |
| cur-A3-p1-r3 | L1 | 6 (0) | 36/42 | 0.857 | input 6 | 6 | 8 | 1 | 1 | 0.0615 | 0.0581 | 130 / 611646541 |
| cur-A3-p1-r3 | L2 | 6 (0) | 36/42 | 0.857 | input 6 | 6 | 8 | 1 | 1 | 0.0615 | 0.0581 | 130 / 611646541 |
| cur-A3-p2-r1 | L0 | 3 (0) | 27/30 | 0.9 | code 3 | 0 | 16 | 1 | 1 | 0.208 | 0.717 | 77 / 186952037 |
| cur-A3-p2-r1 | L1 | 3 (0) | 27/30 | 0.9 | code 3 | 0 | 11 | 0.688 | 1 | 0.143 | 0.717 | 77 / 186952037 |
| cur-A3-p2-r1 | L2 | 3 (0) | 27/30 | 0.9 | code 3 | 0 | 11 | 0.688 | 1 | 0.143 | 0.717 | 77 / 186952037 |
| cur-A3-p2-r2 | L0 | 3 (0) | 27/27 | 1 | – | 0 | 12 | 1 | 1 | 0.235 | 0.717 | 51 / 186891787 |
| cur-A3-p2-r2 | L1 | 3 (0) | 27/27 | 1 | – | 0 | 10 | 0.833 | 1 | 0.196 | 0.717 | 51 / 186891787 |
| cur-A3-p2-r2 | L2 | 3 (0) | 27/27 | 1 | – | 0 | 10 | 0.833 | 1 | 0.196 | 0.717 | 51 / 186891787 |
| cur-A3-p2-r3 | L0 | 3 (0) | 27/27 | 1 | – | 0 | 17 | 1 | 1 | 0.258 | 0.717 | 66 / 186933006 |
| cur-A3-p2-r3 | L1 | 3 (0) | 27/27 | 1 | – | 0 | 10 | 0.588 | 1 | 0.152 | 0.717 | 66 / 186933006 |
| cur-A3-p2-r3 | L2 | 3 (0) | 27/27 | 1 | – | 0 | 10 | 0.588 | 1 | 0.152 | 0.717 | 66 / 186933006 |
| cur-A3-p3-r1 | L0 | 7 (0) | 21/35 | 0.6 | run 14 | 0 | 9 | 1 | 1 | 0.348 | 0.396 | 23 / 2436958 |
| cur-A3-p3-r1 | L1 | 7 (0) | 21/35 | 0.6 | run 14 | 0 | 6 | 0.667 | 0.999 | 0.217 | 0.395 | 23 / 2436958 |
| cur-A3-p3-r1 | L2 | 7 (0) | 21/35 | 0.6 | run 14 | 0 | 6 | 0.667 | 0.999 | 0.217 | 0.395 | 23 / 2436958 |
| cur-A3-p3-r2 | L0 | 7 (0) | 28/28 | 1 | – | 0 | 6 | 1 | 1 | 0.286 | 0.396 | 21 / 2437033 |
| cur-A3-p3-r2 | L1 | 7 (0) | 28/28 | 1 | – | 0 | 5 | 0.833 | 0.999 | 0.238 | 0.395 | 21 / 2437033 |
| cur-A3-p3-r2 | L2 | 7 (0) | 28/28 | 1 | – | 0 | 5 | 0.833 | 0.999 | 0.238 | 0.395 | 21 / 2437033 |
| cur-A3-p3-r3 | L0 | 7 (0) | 28/28 | 1 | – | 0 | 6 | 1 | 1 | 0.286 | 0.396 | 21 / 2435136 |
| cur-A3-p3-r3 | L1 | 7 (0) | 28/28 | 1 | – | 0 | 5 | 0.833 | 0.999 | 0.238 | 0.395 | 21 / 2435136 |
| cur-A3-p3-r3 | L2 | 7 (0) | 28/28 | 1 | – | 0 | 5 | 0.833 | 0.999 | 0.238 | 0.395 | 21 / 2435136 |
| cur-A3-p4-r1 | L0 | 5 (0) | 18/18 | 1 | – | 0 | 5 | 1 | 1 | 0.116 | 0.995 | 43 / 31241767 |
| cur-A3-p4-r1 | L1 | 5 (0) | 18/18 | 1 | – | 0 | 5 | 1 | 1 | 0.116 | 0.995 | 43 / 31241767 |
| cur-A3-p4-r1 | L2 | 5 (0) | 18/18 | 1 | – | 0 | 5 | 1 | 1 | 0.116 | 0.995 | 43 / 31241767 |
| cur-A3-p4-r2 | L0 | 5 (0) | 16/18 | 1 | input 2 | 2 | 6 | 1 | 1 | 0.167 | 0.996 | 36 / 31420041 |
| cur-A3-p4-r2 | L1 | 5 (0) | 16/18 | 1 | input 2 | 2 | 5 | 0.833 | 0.994 | 0.139 | 0.99 | 36 / 31420041 |
| cur-A3-p4-r2 | L2 | 5 (0) | 16/18 | 1 | input 2 | 2 | 5 | 0.833 | 0.994 | 0.139 | 0.99 | 36 / 31420041 |
| cur-A3-p4-r3 | L0 | 5 (0) | 21/24 | 0.833 | input 3 | 3 | 12 | 1 | 1 | 0.279 | 0.996 | 43 / 31519089 |
| cur-A3-p4-r3 | L1 | 5 (0) | 21/24 | 0.833 | input 3 | 3 | 10 | 0.833 | 0.991 | 0.233 | 0.987 | 43 / 31519089 |
| cur-A3-p4-r3 | L2 | 5 (0) | 21/24 | 0.833 | input 3 | 3 | 10 | 0.833 | 0.991 | 0.233 | 0.987 | 43 / 31519089 |
| **all** | L0 | 51 (12) | **249/277 = 0.90** | 1 | code 3, input 11, run 14 | 11 | 6 | 1 | 1 | 0.208 | **0.396** | |
| **all** | L1 | 51 (12) | **249/277 = 0.90** | 1 | code 3, input 11, run 14 | 11 | 5 | 0.833 | 0.999 | 0.143 | **0.395** | |
| **all** | L2 | 51 (12) | **249/277 = 0.90** | 1 | code 3, input 11, run 14 | 11 | 5 | 0.833 | 0.999 | 0.143 | **0.395** | |

| skip reason (claims) | L0 | L1 | L2 |
|---|---|---|---|
| slice has no recorded run | 12 | 12 | 12 |

## Reading (development observations)

**Minimality.** 249 of 277 ablatable L1 nodes are necessary (0.90 pooled; per-claim median
1.0), which is exactly the `PROPOSED` ≥ 90 % bar. L0 and L2 give the same numbers: every
L0/L1/L2 plan in this material is identical, so each is executed once. The levels differ
only in produced sibling files, which are re-produced and not ablated, and nobody declared
`derived_from`. The 28 unnecessary nodes fall into three general classes. These are Clew
findings, not instrument bugs: each was checked against the ablation logs.

| class | nodes (claims) | what happens |
|---|---|---|
| repeated run chained through a read-back of its own output | 14 (7 claims, one p3 run) | The same script ran twice. Each run reads the output path it then rewrites with the same bytes, so the second run's input edge makes the first one an ancestor. Skipping EITHER run still reproduces the claim. Each repeat is individually unnecessary; single-node ablation does not test joint removal. |
| input read but its content does not reach the claim | 11 (11 claims: one p1 run, two p4 runs) | An index/listing file, or a lookup table used by other claims of the same script. Its absence crashes the run; both placeholders leave the claim unchanged. Correct as a record of what was read, but not part of the claim's causal path. |
| code module loaded but unused | 3 (3 claims, one p2 run) | An agent-written stub module for a legacy package. It is imported, and Clew records it as code input, but the claim's code path never calls it. The run still succeeds without the file. |

**Size.** The L1 slice is materially smaller than the raw material by file count: median
0.143 of the raw files. By bytes it is not: median 0.395 (probes 0.108). The `PROPOSED`
≤ 10 % by bytes is therefore NOT met on this material. The reason is that the claim's own
input data dominate both sides. The raw bytes are 98.9-100 % `project_other`, mostly data;
session logs plus run-directory files are 0.004-1.1 % (`raw.parts` in `minimality.json`).
A slice that needs a large data file cannot be small by bytes. L1 is smaller than L0 by
nodes (median 0.833) but not by bytes (0.999): what level 1 prunes is small sibling outputs.

## Clew defects / candidate improvements (reported, not fixed here)

1. **Read-back chaining of repeated runs.** When a run reads a path and then rewrites it
   with an identical hash, the earlier writer stays in the L1 slice as an ancestor. The
   candidate improvement is to prune an earlier writer whose output the later run read and
   then overwrote with the same hash, or to mark such edges as read-back. This needs a
   design decision in scitex-clew; it is not a capture bug.
2. Classes 2 and 3 above are minimality limits of a record that captures every read. Clew
   would need per-output declared inputs (level 2 / `derived_from`) to drop them. Nobody
   declared them in this material, so L2 == L1.

## Limits

- Single-node ablation finds nodes that are unnecessary **alone**. Jointly redundant nodes
  (the repeated runs) are each "unnecessary", while removing both would break the claim.
- The binary placeholder (bitwise complement) is conservative towards "necessary".
- Ablation re-runs the agent's final code (see the replay doc). No nondeterminism was
  observed: every control re-run matched its recorded hash.
- Development material only; n = 3 runs per project.

## Artefacts

- Probes: `/scratch/ywatanabe/paper-scitex-clew-runs/e2-minimality-probes/probe-<name>/evaluation/`
  (`summary.json`, `slices.json`, `minimality.json`, `minimality/rerun_m<g>_<k>.json`).
- Batch 2: `/scratch/ywatanabe/paper-scitex-clew-runs/e2-minimality-batch2/cur-A3-p<N>-r<R>/evaluation/`
  (same files plus `replay.json`, `e1.json`).
