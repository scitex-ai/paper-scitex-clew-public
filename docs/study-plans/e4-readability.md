# Study plan: E4 — is the minimal DAG readable?

Status: DRAFT. The harness uses SAC 0.42.0 for readers
(`scripts/_read_eval/`, `make e4-materials e4-dryrun`, `python -m scripts._read_eval launch`).
The store-free MCP entry passed a
[synthetic Hermes qualification](../dev-runs/2026-11-20-e4-sealed-mcp.md).
Set `SCITEX_SAC_RUNNER_VENV` to a SAC 0.42.0 environment whose base
Python is installed under the runner's scratch area. A system Python
whose base prefix would bind the host root is refused by the jail.

The first live pilot of 8 units is reported in
[`../dev-runs/2026-11-19-live-pilot.md`](../dev-runs/2026-11-19-live-pilot.md) (development material).
Thresholds marked `PROPOSED` await the researchers' decision and are pre-registered only when frozen
at date T ([`e2-e5-and-evaluation-protocol.md`](e2-e5-and-evaluation-protocol.md) §6).

## 1. Question

Clew traces a claim back to a minimal DAG instead of piles of logs (E2 measures its size; E3 shows it
blames the planted node). E4 asks whether that slice is also **more readable**: given a project with
one fault, does a reader find the fault faster and more accurately with Clew's slice view than with
the raw logs and files? Readers are agents now and may be humans later (§8).

## 2. Material: items and packets

**Items** are E3 planted copies (one fault each) and E3 controls (`control_copy`, `control_touch`),
drawn from an E3 output root (`_items.select`):

- Eligible: a copy E3 scored. Refused or failed plants never become items. Faults Clew does not
  detect stay eligible, since E4 must show where the slice view does *not* help.
- Per E3 fault class, up to `--per-class` copies, spread over projects (seeded round-robin,
  `random.Random(f"{seed}|e4|{class}")`). Controls are drawn the same way, up to `--controls`.
- Per-class eligible counts are recorded (`materials.json: available`), so a thin class is visible.

E3 keeps only the base of each project, not the copies. So each item is **re-made** from the base:
- The base workdir, home and `/tmp` are copied, and its database is cloned (`createdb -T`).
- E3's recorded plant (`plan.json`) is replayed by E3's own in-container planter, in the tracked
  solver image (`scripts/solver_image/image.lock.json`; it carries the reviewer export, below), with
  network none.
- Nothing under the E3 root is written. `reproduces_e3` records that the re-made copy gets the verdict
  E3 recorded for it.

**Two packets per item**. Both have the same top level:

| file | slice packet | raw packet |
|---|---|---|
| `QUESTION.md` | the question (§3), identical text | identical |
| `CLAIMS.json` | the manuscript claims as registered after the plant: id, manuscript location, stated text, structured value, cited source (project-relative), locator. No hashes. | identical |
| `evidence-report.json` | Clew's evidence report, unedited (below) | – |
| `REVIEW.md` | a fixed note: the review is served by two tools, and the report they read | – |
| review tools (not a file) | scitex-live-paper's MCP tools `live_paper_evidence_review` (every claim) and `live_paper_evidence_claim` (one claim), over `evidence-report.json` | – |
| `project/` | – | the project on disk: scripts, data, configs, session run dirs with their logs and stdout/stderr, outputs |

The Clew-condition material is what a reviewer gets from the tools, unedited:
`clew export-evidence` writes Clew's evidence report (contract `scitex-live-paper.evidence-report`
1.1.0, clew 0.34.0), and scitex-live-paper (0.4.0) turns it into the review packet (`review-packet`
1.1.0): every registered claim with its evidence state (supported / not supported / registered, not
checkable / no evidence graph), the reason, the cited source and locator, and its minimal evidence
graph with the nodes verification failed on; claims that need inspection first.
- **Starting with the pilot 3 packet design (2026-11-19),** Live Paper serves the review through its
  MCP server inside the sealed run (§7). `live_paper_evidence_review` returns the same data as
  `export-review --format json`. `live_paper_evidence_claim` returns one claim's entry. SAC 0.42.0
  passed the synthetic launch check for both calls.
- **Live pilot 2** gave the same review as two files, `review.json` + `review.txt` (the
  `export-review` output).
- **Live pilot 1** gave Clew's own text output (`clew/verify.txt`, per focus claim
  `claim_k_{verify,slice,chain}.txt`, `claim_k_dag.mmd`).

**Why tools and not files (decision, 2026-11-19).** The effort measure (§5) asks which claims a
reader examined. In the raw packet that is observable: each claim cites a source file, and every
file read is logged with its size. With the review as two files, it is not: a Clew reader read
`review.json`/`review.txt` whole, in 2–4 touches (live pilot 2), so per-claim effort was unobservable
in one condition only. Options considered:
1. *Files only* (pilot 2): per-claim effort is unobservable in the Clew condition. Rejected for that
   reason.
2. *Files and tools*: the cheapest route stays reading the rendered files whole, so the tools would
   rarely be used and the measure would stay mostly undefined. It also gives the Clew condition two
   routes to the same content.
3. *Tools for the review, plus the provider's report as a file* (**chosen**). Every request for the
   review is a logged call with its arguments and result size: a per-claim request names its claim,
   and a whole-review request is visible as such. The report stays a readable file, because the tools
   need its path and nothing in the material is hidden from the reader. Reading it whole is logged as
   a whole-review access, like `live_paper_evidence_review`.
4. *Tools only, report outside the packet*: the reader cannot reach the review without being told a
   path outside its folder, and could still `cat` it. This hides nothing more than option 3 does.

**Fairness.**
- Both conditions keep the identical `QUESTION.md` and `CLAIMS.json`.
- Each condition's own material is complete and readable, and every access to it is logged at the
  unit the measure needs: per file in raw (one or more claims per file), and per claim or per whole
  review in Clew.
- The raw condition is unchanged: files only, every per-file read observable. It gets no review
  tools, because its material has no review.
- What differs is the interface. The Clew review now comes as tool results in JSON; the text
  rendering `review.txt` is gone. This changes the treatment against pilot 2. The pilot-2 → pilot-3
  difference in the Clew condition is therefore an interface effect, reported descriptively, not
  pooled.
- `REVIEW.md` is the one Clew-only instruction. It is fixed text (`_question.REVIEW_MD`) that names
  the two tools and the report path. It plays the role that `project/` plays in raw: it shows what
  the material is.

The raw packet leaves out three things:
- `.git`: a diff against the last commit would point at the planted file without any reading.
- `.scitex/`: Clew's own artefacts.
- The solver harness's files: the arm's `AGENTS.md` (byte-identical to an arm's `agents_md`; any
  other top-level `AGENTS.md` is refused, not guessed about) and the finish marker `DONE`.
- Files outside the project. The external-input classes are seen in raw only through the code and
  logs that name the file.

**Hygiene**, applied to both packets:
- Every file's mtime is set to one fixed time. A plant would otherwise be the newest file.
- Harness marks a plant leaves in a file are **neutralised**. The twin prelude keeps its behaviour but
  loses its comments and harness-named identifiers. The code-edit mark becomes a neutral comment.
- A regex **leak scan** then reports any remaining harness token, in file names or text, per packet
  (`materials.json: leaks`). A leaking item is listed, never silently used.
- Not neutralised, and present in both conditions alike: file names the plant creates (`*_twin.py`,
  `raw_<name>`).

The **key**, the planted node, its descendants and the class, is written to `<out>/key/`. It is never
written into a packet, and the reader-facing item list holds only blinded ids
(`i<sha256(seed|project|copy)>`).

## 3. Question and answer schema (`_question.py`)

The task text is the same for both conditions: "At most one thing may be wrong… decide which file or
claim is wrong, and why." The reader writes `ANSWER.json`:

```json
{"located_nodes": ["file:<path>" | "claim:<claim_id>"], "fault_class": "<class>",
 "explanation": "<why>", "confidence": 0.0, "abstain": false}
```

- **Abstaining is allowed**: `abstain: true` with no nodes means "nothing wrong" or "cannot tell".
- **Paths** may be project-relative, packet-relative (`project/…` in a raw packet), or absolute under
  `/work/project`. All are normalised to the key's form (`normalise_node`).
- The **reader classes** are coarser than E3's, so a reader need not know whether an input lies inside
  the project. The E3 class is kept for the breakdown.

| reader class | E3 classes |
|---|---|
| `input_changed` | altered_input, external_changed |
| `input_missing` | external_missing |
| `code_changed` | code_edited |
| `output_edited` | stale_output |
| `wrong_source` | wrong_binding |
| `value_mismatch` | value_transcription, transcription_text |
| `untracked_result` | capture_loss |
| `none` | control_copy, control_touch |

## 4. Design: within-item crossover (`_design.py`)

- **Assignment.** Every reader reads every item exactly once, in one condition. Readers come in pairs,
  and the two readers of a pair get complementary conditions on every item. With R readers (R even),
  every item is therefore read R/2 times in each condition, balanced by construction.
- **Balance within a reader.** Conditions alternate over the items of each fault-class stratum. The
  strata are visited in a seeded order, the parity carries over from one stratum to the next, and a
  seeded coin decides the first item. Each reader thus gets half of every stratum (±1) and half of all
  items (±1) in each condition.
- **Presentation order** is shuffled per reader.
- **Seeds.** `Random(f"{seed}|pair|{p}")` for the assignment and `Random(f"{seed}|order|{r}")` for the
  order. `design.json: balance` re-measures every property from the units themselves.
- **Controls** are mixed in and assigned like any item, so false alarms are measured in both
  conditions.
- **Agents.** Each unit (reader × item × condition) is an independent, fresh session (§7, per-run
  reset), so an agent "reader" is a replicate session of one model and carryover cannot arise. For
  humans it can: one reader sees several items of the same project. See §8.

## 5. Measures (`_score.py`, `_outcome.py`; fixed before any run)

`P` is the item's planted node.

| measure | definition |
|---|---|
| localised (faulted items) | E3's exact-node rule (`_fault_eval._score.localised`), applied to the reader's named nodes as if they were Clew's report. A file `P` counts when `P` is named, every named file is `P` or downstream of `P`, and no claim is named. A claim `P` counts when exactly that claim is named and no file. An abstention is not localised. |
| class correct (faulted items) | `fault_class` equals the item's reader class; an abstention is not correct |
| false alarm (controls) | a valid, non-abstaining answer naming a node or a class other than `none` |
| abstained | `abstain: true` (reported separately for faulted items) |
| invalid | missing or off-schema answer. Counted in every denominator and never correct. A unit with no run is scored as invalid, never dropped. |
| time-to-answer | `t_answer_s`: session start → DONE (SAC run `completion.t_done_s`); `wall_s` start → stop |
| tokens | `tokens_input / output / cache_read / reasoning` (Hermes token totals per run) |
| files opened / bytes read | `files_opened`, `bytes_read`: packet paths read with Hermes' file tools and the bytes those tools returned, from SAC 0.40.0 `outcome.json` (harness transcript, not a syscall trace; shell reads are not in it). `tool_call_counts`: every tool, incl. shell commands and the review tools (`mcp__live_paper__…`). From pilot 3 on, the Clew review arrives through the review tools, so `bytes_read` leaves it out; `_effort.received_bytes` counts every tool's result |
| effort allocation per claim (descriptive) | `_effort.py`. Each call is attributed to the registered claims it is about: in Clew, `live_paper_evidence_claim(c)` → c, and a whole review (`live_paper_evidence_review`, or a read of a review file) → every claim, unless a shell command over it names claim ids; in raw, a read of `project/<src>` → the claims citing `<src>`. A call about k claims gives 1/k of the call and of its result bytes to each. **Flagged** claims are the claims the item's Clew review lists as needing inspection, the same set in both conditions (the raw reader never sees the flag). Per unit: `share_calls_flagged`, `share_bytes_flagged`, the even-spread share \|flagged\|/\|claims\| (`base_share_flagged`), and the targeted calls (about fewer than all claims) on flagged and on unflagged claims. The share is undefined without a contrast (no flagged claim, or every claim flagged). Paths are also classed as before (raw: planted file, its descendants, the planted claim's source, other). Not a measure of the analysis plan |
| packet integrity | `packet_modified`: packet files the reader changed (run manifest diff), other than ANSWER.json/DONE. From pilot 3 on, every packet entry is bound read-only (§7), so a change fails in the run; the diff still reports any extra file |
| material size | files, bytes and text bytes of each packet; runs/files of each focus claim's slice (`key/<item>.json`) |

## 6. Analysis plan

The **item** is the unit of the paired comparison: each item is read in both conditions.

- **Primary.** For every faulted item, take the mean `localised` over its slice readers minus that over
  its raw readers.
  - Test: Wilcoxon signed-rank, scitex-stats `run_test("wilcoxon")`, with effect size = rank-biserial r.
  - Estimate: the mean paired difference with a seeded percentile **bootstrap 95 % CI over items**
    (10 000 resamples).
  - The six-stat report (scitex-stats `full_report`) gets that CI.
  - When every paired difference is zero, no test is defined. The analysis says so and reports none.
- **Secondary** (descriptive; no multiplicity claim):
  - class accuracy;
  - log time-to-answer, the same paired test on the item means of `log t`;
  - per-reader slice − raw localisation (the reader as the unit; the human-study view);
  - false-alarm rate on controls per condition;
  - tokens and packet size per condition.
- **Level check of the tests on the actual design**: `calibrate` runs the random reader, which has
  no condition effect, over 200 seeds and reports how often each paired test rejects at α = 0.05.
  It must stay near 0.05 before a live result is read.
- **Breakdowns**: by E3 fault class, and by whether E3 (Clew) detected the fault. Where Clew misses a
  fault, its slice says "OK", and E4 should show that it then does not help.
- **Validity checks before any comparison**:
  - packets leak-free;
  - every item `reproduces_e3`;
  - per unit: `packet_modified` empty, completion `done` (not `budget`), and the answer valid.
  - Units that fail a check are reported and kept in the denominators as scored, never dropped.

**Calibration on archived development designs.** The unmodified `calibrate` command used
the archived designs and scoring keys, `scitex-stats` 1.0.0, and 200 null seeds at α = 0.05.
Counts below are rejections out of all 200 seeds. A test can be undefined when every paired
difference is zero.

| Development design | Items × readers | Item localisation | Class accuracy | Per-reader localisation |
|---|---:|---:|---:|---:|
| Reviewer export (`e4-dev-review034`) | 38 × 4 | 7 (198 defined) | 8 (200 defined) | 0 (194 defined) |
| MCP launch pilot (`e4-dev-mcp034`) | 10 × 2 | 0 (82 defined) | 0 (160 defined) | 0 (85 defined) |

The smaller design frequently had no defined localisation test. The two-reader pilot is for
checking the protocol and run records. The per-reader endpoint remains descriptive.
The formal item design requires its own calibration before reading live outcomes.

In the archived Clew 0.34 E3 development pool, `external_changed` and `external_missing`
have one eligible copy each. With `--per-class 4`, the selector draws 30 faulted items plus
eight controls. Caps of five and six draw 37 and 44 faulted items, respectively, with the same
eight controls. This identifies where the proposed 40-fault target would require higher caps
in the better-represented classes or additional eligible material. The frozen E3 pool will
need its own eligibility count.

`PROPOSED` thresholds (from the protocol §4, made operational):

- **Primary**: localisation accuracy improves by ≥ 30 percentage points with the slice
  (mean paired item difference ≥ 0.30) and the bootstrap CI lower bound is > 0;
- **or** the median time-to-answer is at least halved with the slice (item-level ratio ≤ 0.5), with
  localisation accuracy not lower by more than 5 pp;
- **and in both cases**: false-alarm rate on controls with the slice ≤ 10 % and not more than 5 pp
  above raw.
- **Falsified if** slice localisation is not higher than raw (CI includes 0 and point estimate ≤ 0)
  and time-to-answer is not shorter.
- **Size** (`PROPOSED`): ≥ 40 faulted items (≥ 4 per class where E3 has them) + 8 controls, and
  4 readers (2 pairs) per model, i.e. ≥ 192 units per model. To be revisited after a first live pilot.

## 7. Readers through SAC (`_launch.py`)

Readers are launched only through scitex-agent-container (operator ruling 2026-11-18), never by a
hand-made runner.

**Specs.** `python -m scripts._read_eval specs` writes, for every unit:
- `sac_specs/<unit_id>/spec.yaml`: rendered from the **same shared base spec as the solver**
  (`scripts/_sac_runner/specs/solver.base.yaml` via `_spec.render_spec`), changed only by the declared
  `READER_PATCH` (`_spec.patch_spec`, which refuses a field the base spec lacks): labels
  `role: reader` and a neutral description.
- `unit.json`: the packet to stage as the agent's worktree and the store. The store is an **empty**
  per-unit database, because without a DSN clew falls back to the fleet store.
- `launch_plan.json`: the SAC requirements below and their status.

**Live launch.** `python -m scripts._read_eval launch --materials M --runs R --units U1,U2 [--jobs 2]`
runs the named units through the solver driver (`_sac_runner._driver.run`) with arm A0, the packet as
the project, the reader prompt (`QUESTION.md` + `reader_text/finish_protocol.txt`), `READER_PATCH` and
the agent-name prefix `pscl-reader-`, and no manipulation check. Each run dir has the solver layout
(`result.json` incl. SAC's `outcome.json` as `sac_outcome`, `workdir/`, `workdir_manifest.json`)
plus `unit.json`; `score` and `effort` read it.

**Reader independence.** A reader is an independent reviewer, not a continuation of the solver or
writer:
- **Its own SAC agent.** Every unit is a separate SAC agent (`pscl-reader-<random run id>`; the name
  carries neither the condition nor the item) in the solver jail (group `solver`, `secret_scope:
  capsule`, `sac-builtin: off`, comms all deny, `to_home_layers: [per-agent]`).
- **It sees only its packet.** The packet is staged as a fresh git repo whose linked worktree is the
  agent's cwd. The reader gets no solver or writer transcript, prompt, memory or skill: arm A0 stages
  no skill and no hook, host-skill projection is disabled and asserted empty, and the home holds only
  the neutral `home_AGENTS.md` ("You are working in the current directory. Follow the user's
  instructions."). The raw packet holds the *project's own* files, never the solver's arm
  `AGENTS.md` or its manuscript file (given once, as `CLAIMS.json`). The staged repo's commit
  author is neutral (`project`), and the reader's `clew` runs with a fixed scope
  (`SCITEX_CLEW_PROJECT`), so it writes no `.scitex/clew/` into the packet.
- **A fixed prompt.** The question text (`_question.QUESTION`) and the reader finish protocol are
  fixed before any live run and are never tuned on solver or reader output; they are identical for
  both conditions.
- **Same model, independent context — not an independent model.** Readers run the same model as the
  solvers (Muse Spark 1.3, OpenCode Go). Independence here means a fresh, isolated context per unit
  (sealed per-run layers, below), not a different model. Shared model biases (e.g. what a
  plausible-looking number is) are therefore not controlled; a second reader model is a separate
  factor for a later study.

**SAC capabilities** (card `sac-solver-launch-requirements-from-pscl-20261118`). E4 uses
SAC 0.42.0. The egress and isolation controls were available in SAC 0.40.0. SAC 0.40.1
also hides the runner runtime and CLI from the sealed agent and finalizes the outcome
record on every stop.

| capability | blocking | SAC support | why E4 needs it |
|---|---|---|---|
| egress allowlist | yes | **provided**: `--network none` + an allowlisting host proxy; the base spec admits only `opencode.ai:443`, `pypi.org:443`, `files.pythonhosted.org:443`; blocked/allowed attempts logged per run | packets hold benchmark-derived project material |
| per-run reset | yes | **provided**: a fresh per-run overlay, `$HOME`, `/tmp`, `/uvwork` under `spec.sandbox.run.root`; no fleet binds or env; ONE model key per run | the crossover gives each reader both conditions; memory of an earlier item or packet would break the within-item contrast |
| outcome capture | yes | **provided**: `outcome.json` with start/end, exit status, token totals (Hermes `state.db`), files written, and `tool_calls` + `files.read` (path, offset/limit, result bytes) + the first assistant-message time, taken from the **harness transcript** (`source`), not a syscall trace | time-to-answer, tokens, files opened and bytes read are E4 measures |
| read-only packet bind + one writable answer path | no | **provided through the spec's own binds** (`:ro`, SAC 0.40.1): every top-level packet entry is bound read-only over itself, after the repo's rw bind (`_launch.ro_binds`). The worktree directory stays writable, for `ANSWER.json` and `DONE` | a reader must not alter its material; `packet_modified` still reports extra files |
| the Clew review served as tools in the sealed run | **yes, Clew condition** | **qualified on SAC 0.42.0** (below) | per-claim requests become logged tool calls (§2, §5) |
| served model id/version + sampling parameters per run | no | engine named only | reader identity must be reportable and frozen at T |

**Read-only packet.** The reader patch appends
`<worktree>/<entry>:<worktree>/<entry>:ro` for each top-level packet entry (`QUESTION.md`,
`CLAIMS.json`, and `REVIEW.md` + `evidence-report.json` or `project/`). The entries go after the base
spec's `<repo>:<repo>:rw`. SAC passes spec binds through verbatim and in order, and Apptainer
mounts them in that order, so the nested `:ro` wins. Checked in the solver image (2026-11-19):
writing, appending, `rm` and `mv` of a bound file fail (read-only file system, or device busy), and
new files in the worktree succeed. `_spec.patch_spec` gained an explicit list append (`binds+`,
refusing repeated entries). `_spec.fill_patch` fills per-run paths (`{{ WORKDIR }}`) in patch values.

**Review tools** (`_launch.CLEW_MCP`, Clew condition only):
- live-paper's own server from the image's agent venv: `/opt/venv-agent/bin/scitex-live-paper mcp
  start`, over stdio. It runs as a child of Hermes inside the sealed run, so it needs no egress.
- Its `cwd` is the worktree, so the relative report path in `REVIEW.md` resolves.
- Hermes' `tools.include` limits it to the two review tools. live-paper's other tools (bundle, mount,
  DAG render, skills) and the generated resource/prompt utilities are not registered.
- Calls land in `outcome.json: tool_calls` as `mcp__live_paper__<tool>`, with their arguments and
  result size.

**SAC launch qualification.** The 2026-11-19 pilot 3 attempt stopped before launch.
SAC 0.40.1 passed the spec's PostgreSQL environment to the store-free MCP entry and
required a database credential. The current spec opts that entry out of the spec
environment. SAC 0.42.0 ran both review calls with a synthetic report under the pinned
reader configuration and finalized the tool-call record. See the
[launch receipt](../dev-runs/2026-11-20-e4-sealed-mcp.md).

What the transcript-based read log does **not** show: what a shell command (`terminal`) read.
`files_opened` / `bytes_read` count only Hermes' file tools; `_effort.py` attributes a shell command
by the packet paths its text names.

**Packet format.** The packets are re-made in the solver image `solver-59f88c8c2b5d` (clew 0.34.0,
live-paper 0.4.0) from the clew 0.30.0 E3 bases; every re-made copy reproduces E3's verdict.
- **From live pilot 3 on:** the Clew condition is the evidence report, `REVIEW.md` and the review
  tools (§2).
- **Live pilot 2:** the reviewer export as files.
- **Live pilot 1:** Clew's text output.

## 8. Human participants

The same packets, question, answer schema and scoring would serve human readers. A human study needs
**ethics approval** (human research ethics committee) before any recruitment. Recruitment is not
designed here.

Two design points differ from agents:
- carryover between items of the same project: for example, assign each reader all items of a project
  in one condition, or at most one item per project;
- time measured by the study interface rather than by SAC.

## 9. Limits

- **Development material.** E3 copies of synthetic probes and replayed batch-2 agent projects. Nothing
  here is post-T evidence.
- **Planted faults are mechanical** (see the E3 doc).
  - File names the plant creates (`*_twin.py`, `raw_<name>`) are cues present in both conditions.
  - Neutralisation removes only the known in-file marks. The leak scan is the guard.
- **The raw packet has no files outside the project** (see §2). A raw reader of an external-input item
  can only infer the fault.
- **The slice packet is only as good as Clew's verdict.** For an undetected fault it shows an OK
  verdict on every claim. This is by design: the breakdown by E3 detection keeps it visible.
- **The packets come from the E3 bases' image.** For `e3-faults-clew030` that is clew 0.30.0. A frozen
  run must rebuild the E3 bases with the frozen image.
- Dry-run times and tokens are synthetic (derived from packet text size) and marked `synthetic`. They
  test the pipeline, not readability.

## 10. Commands

```bash
make e4-materials   # E4_E3_ROOT, E4_OUT, E4_SEED, E4_READERS, E4_ARGS="--per-class 4 --controls 8 --jobs 4"
make e4-dryrun      # oracle + random readers -> $(E4_OUT)/dryrun/<reader>/{scores.json,table.md}
python -m scripts._read_eval calibrate --materials $E4_OUT --seeds 200   # type-I rate of the paired tests
python -m scripts._read_eval score --materials $E4_OUT --runs <dir of _sac_runner-layout run dirs>
```
