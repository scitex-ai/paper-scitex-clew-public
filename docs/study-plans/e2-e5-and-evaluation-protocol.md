# Study plan: E2–E5, manipulation checks, and the time-split protocol

Status: DRAFT (2026-11-16; E2 size metric, `clew slice` boundary and E5 cost form updated 2026-11-25
to record the provisional decisions of 2026-11-19; E2 size metric `DECIDED` by the researcher
2026-11-28, §2.1). Thresholds marked `PROPOSED` await the researchers' decision; items marked
`DECIDED` are settled but, like everything else, pre-registered only when frozen at date T (see §6).
E1 (capture recall/precision) has its own plan:
[`e1-capture-recall.md`](e1-capture-recall.md).

Contribution under test (see `AGENTS.md`): SciTeX records input → executable → output triplets
unconsciously, and Clew traces a claim back to a **minimal DAG** instead of piles of logs.
Benchmark capsules are development material; capsule accuracy is only a no-harm check (§5).

## 1. Units and material

- **Project**: a research code base with data, scripts and one or more claims (a capsule, a toy
  project, or a real research project).
- **Claim**: a number or statement registered with `scitex_clew.add_claim(..., source_file=...)`,
  optionally with a structured locator (JSON Pointer / CSV row+column) so its value can be re-read.
- **Run**: one agent (or human) working on one project under one arm, inside a container
  (`scripts/runner/`), with its own Postgres database and an in-container strace log.

## 2. E2 — Is the claim back-trace a minimal, sufficient DAG?

Clew levels: level-0 = run-level ancestor closure; level-1 = path-pruned slice (only runs/files on a
path to the claim); level-2 = per-output declared inputs where a tool records them.

| Measure | Definition | Instrument |
|---|---|---|
| Sufficiency | re-executing ONLY the slice (recorded argv, cwd, inputs) in a sandbox reproduces the claim's source file hash (or value within the claim's tolerance) | `clew rerun` on the slice |
| Minimality | for each node in the slice, ablating it (removing the input / skipping the run) breaks reproduction; report the fraction of nodes that are necessary | node ablation harness |
| Size | `DECIDED` (researcher, 2026-11-28): reviewer-file ratio, a file count reported descriptively with no threshold, §2.1. Also reported: nodes, edges, files, bytes of the slice vs (a) the level-0 closure, (b) the raw project material under four views | `scripts/_batch_eval/_minimality.py` (`slice_size`, `raw_material`; `minimality-table`, `minimality-size`) |

`PROPOSED` prediction: level-1 slices are sufficient for ≥ 95 % of claims and ≥ 90 % of their nodes are
necessary. Size has no prediction: it is reported descriptively (§2.1, `DECIDED` 2026-11-28); the
original bytes target is kept on record in §2.2.
Falsified if sufficiency < 80 % or the slice is not materially smaller than level-0.

Development status (not results): on the batch-2 A3 replay with clew 0.30.0, L1 sufficiency is
51/51 = 1.00 (+12 infeasible, counted) and L1 minimality is 256/270 = 0.95 necessary
([`2026-11-19-rebuild-clew030.md`](../dev-runs/2026-11-19-rebuild-clew030.md), "E1 / E2 on the batch-2
A3 replay"). On clew 0.26.0 minimality was 249/277 = 0.90
([`2026-11-18-e2-minimality-size.md`](../dev-runs/2026-11-18-e2-minimality-size.md)).

**The minimal graph is produced on demand, not automatically.** Recording the triplets is automatic
(a side effect of `@stx.session`, `stx.io` and the other tools). The claim's minimal graph is not: it
is computed from that record only when the `clew slice` verb is called
(`clew slice <claim> --level {0,1,2} --json`). The E2 instrument calls it explicitly for every claim
and level (`scripts/_batch_eval/_inner.py`, `_clew_json(["slice", cid, "--level", lvl])`, which
appends `--json`). The paper text must say so: "unconscious" applies to recording, not to slicing.
(Recorded as a researcher note, 2026-11-19.)

### 2.1 Size metric — `DECIDED` (2026-11-28, researcher): file count, no threshold

Adopted provisionally on 2026-11-19 ("size = the slice compared with the reviewer view, i.e. the files
a reviewer would actually need to open"). **Decided by the researcher on 2026-11-28: "File count, no
threshold".** The primary E2 size metric is the file-count reviewer-view ratio defined below, reported
as the per-claim median at L1 **descriptively, with an uncertainty interval and no pass/fail
threshold**. Bytes and the other views are reported alongside. This metric was defined **after** the
original bytes target was seen to be missed (§2.2), on development material; the paper must say so.
Like everything else, it is frozen only at T (§6).

**Definition.** For a claim *c* at slice level L (primary: L1),

    size(c) = |S(c) \ X| / |P \ X|

- **S(c), the slice's reviewer files**: the distinct paths in `clew slice <c> --level L --json`
  (`files[].path`) plus the recorded script of every run in the slice (`runs[] → script_path`).
  Instrument: `slice_size()`, field `reviewer_files`. (The instrument's docstring calls this set the
  "reviewer view" of the slice. Below, "reviewer view" always means the comparator P \ X, to avoid
  that name clash.)
- **P, the project material**: every regular file in the project after the run, symlinks not
  followed, excluding only `.git/` and `.scitex/` (Clew's own store). Instrument: `raw_material()`.
- **X, files a reviewer does not open to check the logic**, removed from BOTH sides (the
  instrument's `neither` view):
  - session run directories `<script>_out/<RUNNING|FINISHED_*>/<id>/` (logs, `CONFIGS/`, the rest);
    their size depends on the scitex-session version, not on the slice;
  - the project's input data: files inside the project and outside the run directories that the
    **independent strace truth** (`evaluation/e1.json`, items `RECORDED`/`MISSED`, scope `project`)
    saw a run read as `input`, and that no traced run wrote (`input_data()`).
- **The reviewer view** (comparator) is therefore P \ X: the code, configs, outputs and documents a
  reviewer would open without Clew. Instrument: `raw.views.neither`; ratio `files_vs_raw_neither`.
- **Unit**: a count of files; the ratio is dimensionless. Reported as the per-claim median at L1,
  with L0/L2 alongside. Bytes under the same view (`bytes_vs_raw_neither`) and all four views
  (`all`, `no_run_dirs`, `no_inputs`, `neither`) are reported next to it, never instead of it.
- **Uncertainty**: a 95 % percentile-bootstrap interval for the L1 median, resampling claims with
  replacement (10 000 resamples, fixed seed). This is the bootstrap scitex-stats uses for its CIs
  (`scipy.stats.bootstrap(..., method="percentile")` with a seeded `numpy.random.default_rng`,
  `scitex_stats.reporting._ci`), and the same form `scripts/paper/summarise_e5_cost.py` already uses
  for E5. Not computed yet (open item 3 below).
- External slice files (outside the project) count in S(c) but in no project view, so a ratio can
  exceed 1.

**Threshold: none (`DECIDED` 2026-11-28).** The file ratio is reported descriptively, with its
interval; it is not a pass/fail test, and no "met / not met" verdict is attached to it. The original
≤ 10 % applied to bytes against the `all` view (§2.2) and is not carried over to the file ratio. It
stays on record, with its miss, as the historical target.

**Development values (not results)**, per-claim medians, all / no run dirs / no inputs / neither
([`2026-11-19-rebuild-clew031.md`](../dev-runs/2026-11-19-rebuild-clew031.md), "E2 size against raw
views"; printed by `minimality-table`):

| material | level | slice/raw files | slice/raw bytes |
|---|---|---|---|
| batch-2 A3 replay, clew 0.30.0 (12 dirs) | L1 / L2 | 0.143 / 0.333 / 0.05 / **0.167** | 0.385 / 0.4 / 0.00276 / 0.00293 |
| synthetic probes, clew 0.31.0 (15 dirs) | L0 / L1 / L2 | 0.5 / 1 / 0.333 / **1** | 0.0284 / 1 / 0.0272 / 1 |

The probes' `neither` value of 1 is expected, not a failure: outside its run directory a one-session
probe holds only its slice. Probes test the instrument, not size.

**Open items (the instrument does not yet compute the metric as worded):**

1. **The comparator is a proxy.** The 2026-11-19 wording is "the files a reviewer would actually need
   to open". The instrument computes a project-wide structural set (the `neither` view), the same for
   every claim of a project. It does not determine, per claim, which files a reviewer would need to open
   to check that claim without Clew. E4's raw-log condition is the natural place to measure that, but
   no such per-claim baseline is computed today. Not implemented here.
2. **The comparator needs the strace truth.** The `no_inputs` and `neither` views are `None` when the
   directory has no `e1.json`. On material without a syscall trace (for example, real post-T
   projects not run under the runner), the primary metric cannot be computed as defined. A definition
   of "input data" that does not need the trace, or a requirement that every E2 unit is traced, must be
   decided before T.
3. **The uncertainty interval is not computed.** `scripts/paper/summarise_e1_e2_slices.py` reports
   the L1 median only (`e2_size_files_median`, `statistics.median`). The bootstrap interval above
   must be added, through scitex-stats rather than raw scipy. scitex-stats 1.0.0 has no public
   function for a CI of a median (its percentile bootstrap is internal to `reporting._ci`), so a
   public helper belongs in scitex-stats first.

Settled on 2026-11-28 and no longer open: the primary view is `neither` (the reviewer view P \ X), the
unit is a file count, and there is no threshold.

### 2.2 Historical: the original size target and its miss (kept on record)

The 2026-11-16 draft of this plan predicted: "slice size is ≤ 10 % of the raw-log material by bytes",
where the raw material is every file in the project (session logs, run directories, code, configs,
data, outputs; today's `all` view). That target was **not met**:

- L1 slice/raw bytes, per-claim median: **0.395** on the batch-2 A3 replay with clew 0.26.0 (probes
  0.108) ([`2026-11-18-e2-minimality-size.md`](../dev-runs/2026-11-18-e2-minimality-size.md),
  "Minimality and size"), and **0.385** with clew 0.30.0
  ([`2026-11-19-rebuild-clew030.md`](../dev-runs/2026-11-19-rebuild-clew030.md)).
- **Why.** The claims' own input data dominate both sides. The raw bytes are 98.9–100 %
  `project_other`, mostly data; session logs plus run-directory files are 0.004–1.1 %
  (`raw.parts`, 2026-11-18 doc). A slice that needs a large data file cannot be small by bytes.
  Without input data, the L1 bytes ratio is 0.00276
  ([`2026-11-19-rebuild-clew031.md`](../dev-runs/2026-11-19-rebuild-clew031.md)).
- **Bytes are also unstable across tool versions.** The probes' bytes ratio moved 0.108 → 0.028 with
  unchanged slices, because scitex-session 0.5.x grew the run directories (2026-11-19-rebuild-clew030,
  findings 2 and 3).

The redefinition in §2.1 was made **after** this miss was seen, on development material, and was
decided by the researcher on 2026-11-28 with that miss in view. The paper must
say so: it reports the original target, its miss and the reason, and keeps reporting the bytes ratios
next to the file ratio.

## 3. E3 — Is the trace faithful under faults?

Planted faults, one per copy of a completed project, assigned at random:

| Fault | Plant | Expected Clew outcome |
|---|---|---|
| Altered input | change bytes of an upstream data file after the run | claim verify fails (STALE_LINEAGE / HASH_MISMATCH) and the changed node is identified |
| Stale output | edit the claim's source file by hand | HASH_MISMATCH at the source |
| Wrong-script binding | register the claim against a file produced by a different (broken-twin) script | lineage points at the twin; value check fails if a locator exists |
| Value transcription | change the claimed number in the manuscript only | value-vs-source check fails |
| Silent capture loss | write a result with raw I/O (bypassing stx.io) | claim has no lineage (NO_LINEAGE) in strict mode; lint flags the raw call |

Measures: detection rate, localisation accuracy (is the reported failed node the planted one), false
alarm rate on unmodified copies. `PROPOSED`: detection ≥ 95 %, localisation ≥ 90 %, false alarms ≤ 2 %.

## 4. E4 — Is the minimal DAG readable? E5 — Is it cheap?

**E4** (humans and agents): same planted-fault projects, two conditions — (a) the Clew slice view
(mermaid/hub), (b) the raw logs and files — within-subject crossover, fault assignment randomised.
Measures: time to locate the fault, accuracy, false alarms. `PROPOSED`: accuracy +30 pp or median time
halved with the slice. Human participants may need ethics approval — decide before recruiting.
Detailed plan and harness: [`e4-readability.md`](e4-readability.md).

**E5**: per-session overhead (wall time, CPU, storage) of recording vs the same scripts without SciTeX;
verification cost per claim as a function of slice size vs project size. `PROPOSED`: verification
cost scales with slice size, not project size.

**E5 recording-cost reporting form — `PROPOSED`, provisional (2026-11-19), pending the researchers'
confirmation.** Recording cost is reported as an absolute **fixed cost per run** (Clew-on minus
Clew-off wall and CPU time per session; the cost table's "Δ wall per step") **plus a cost per recorded
input** (ms per input, for small and for 1 MiB inputs), not as a % overhead. A % overhead divides the
same absolute cost by the session's own length, so on short sessions it measures session length rather
than Clew. % overhead is still reported, as secondary. No threshold is proposed for the new form.

- Development values (not results), clew 0.31.0
  ([`2026-11-19-rebuild-clew031.md`](../dev-runs/2026-11-19-rebuild-clew031.md), "E5 overhead on
  0.31.0"): Δ wall per session 0.78 / 0.73 / 0.76 s (synthetic / probe / agent-project material); per
  recorded input ≈ 1.9 ms (small) and ≈ 3.6 ms (1 MiB).
- **Historical, kept on record:** the 2026-11-16 draft predicted "overhead ≤ 10 % wall time on typical
  runs". It was **not met**: median Clew wall overhead 35.2 / 16.5 / 18.3 % on the same material, with
  Clew-off sessions of only 2.50 / 3.78 / 4.66 s (same doc). The form was changed after this was seen.
- **Open item:** the cost instrument (`scripts/_cost_eval`, `table`) prints the per-step Δ, but it
  does not compute the per-input cost. That number is derived by hand from table medians, as
  (Δ at N = 1000 − Δ at N = 10) / 990 (2026-11-19-rebuild-clew030, "E5 cost"), with no uncertainty
  attached. Since then, the paper summariser `scripts/paper/summarise_e5_cost.py` fits the per-input
  slope over every repeat with a 95 % percentile-bootstrap interval, but the cost instrument itself
  still does not, and the form above is still `PROPOSED`. Not implemented here.

## 5. Agent arms and the manipulation check

Arms are data (`scripts/runner/arms/*.yaml`), identical task text across arms:
A0 plain · A1 placebo (instruction of matched length, no SciTeX) · A2 SciTeX without Clew skills/tools ·
A3 full SciTeX (general project rule + preloaded skills).

**Manipulation check (mandatory before comparing arms)** — per run, from the workdir and store:
research code written as scripts? `@stx.session` used? data I/O through `stx.io`? claims registered?
`clew verify --strict` passes? Also the **environment assertion**: the agent-side `which python` and
package versions match the lock. Runs failing the environment assertion are invalid, not "worse".
Observed in hands-on tests: passive skills alone changed nothing; a short general project rule plus
preloaded skills switched the agent to SciTeX form — so arm contrasts are only interpretable after this
check.

Capsule answer accuracy is reported per arm as a no-harm check only.

## 6. Evaluation protocol: co-develop, then time-split

1. **Develop.** Use any capsules, toy and real projects to find failures. Every fix is general and
   dataset-blind, lands in the owning SciTeX package with its own tests, and is released.
2. **Freeze at T.** Release and pin all SciTeX package versions, skills, the solver project rule, the
   runner, arms, metrics and thresholds; record the lock file and its hash with a timestamp. This is the
   pre-registration; nothing above changes after T.
3. **Post-T test set.** Only material that did not exist at T: capsules/papers/datasets published after
   T, and real research projects started after T. Enumerate eligible units before running anything;
   missing or failed units are counted, never dropped.
4. **Run once** with the frozen stack (≥ 3 repeats per unit and arm for agent runs).
5. **Report** dev-set vs post-T results and their gap, with the release trajectory (version → failure
   class fixed) as supplementary data.

## 7. Privacy and data handling

The hosted solver model's contributor tier allows the provider to train on prompts. Use only public
material with it, except for the manuscript reviewers below. Private datasets never go to hosted
models. Experiments use private Postgres stores, never the fleet store.

The solver engine is `muse-spark-1.3-contributor` on OpenCode Go
(`scripts/_sac_runner/specs/solver.base.yaml`). OpenCode's Go documentation lists it as not
zero-data-retention, and it is discounted "in exchange for permission to use your prompts and
completions to train future Meta models" (read 2026-12-03). E4 readers use the same engine. Their packets
hold public, benchmark-derived material only.

**Manuscript reviewers (decision 2B, operator, 2026-12-02 22:03Z, verified reply uid 174).** The
in-house reviewer agents stay on the current engine, `muse-spark-1.3-contributor` via OpenCode Go,
with the same spec and key pool as the solvers. The operator explicitly accepts that the provider may
train on the unpublished manuscript the reviewers read. This supersedes the earlier reply choosing a
non-training tier (2A, uid 171).

The manuscript still goes to that model provider only, and never to an external review service
(decision 1A: 2026-12-02 21:26Z, confirmed 21:41Z, verified reply uid 168).
