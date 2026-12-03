# Manuscript revision plan: a self-explaining paper

Status: PLAN (2026-11-25), for researcher review. No manuscript, bib, figure or claims file is changed
by this document. Paths are relative to the repository root. `W/` stands for
`.scitex/writer/01_manuscript/contents/`. Line numbers refer to `origin/develop` at `c123874`.

Goal (researcher, 2026-11-25). The paper should be self-explaining in two ways:

- **(A) Standalone text.** A reader with no SciTeX background can follow it. That means plain
  definitions, one running example, no internal jargon, and one hypothesis/experiment framing.
- **(B) The paper demonstrates itself.** Every number in it is a Clew-registered claim. The paper's
  own claim → minimal graph (`clew slice`) is the main worked example, and the reader can check
  the paper with the tool it describes.

Thesis and scope come from `docs/hypotheses.md:8-20` and `docs/study-plans/e2-e5-and-evaluation-protocol.md`:

- Generation is cheap; verification is the bottleneck.
- Researchers' existing tools record input → executable → output triplets as a by-product.
- Clew traces a claim back to a minimal graph, a "slice".
- The forward path A→B may be uncertain, provided the backward path B→A is verified
  deterministically.
- The boundary is provenance, not correctness.
- The experiments are E1–E5. Capsule accuracy is only a no-harm check (`hypotheses.md:40`).

Terminology: "slice" is the operation name, and "prune" appears only in prose.

---

## 1. Current-state audit

### 1.1 What is built

`01_manuscript/base.tex` is engine-vendored (`base.tex:2-5`: do not edit). It inputs the following:
`W/highlights` (:32), `00_shared/title` (:35), `00_shared/authors`, `W/graphical_abstract`
(fully commented out), `W/abstract` (:38), `00_shared/keywords`, `W/introduction` (:50),
`W/methods` (:55), `W/results` (:60), `W/discussion` (:65), `W/data_availability`,
`W/additional_info`, and the compiled tables and figures (:93, :103).

Two drafts enter the build through nested `\input`:
- `W/methods_infra_hardening_draft.tex`, via `methods.tex:109`;
- `W/results_cohort_a_draft.tex`, via `results.tex:122`.

These files exist but are **not built** (legacy):
- `W/bigger_picture.tex`, `W/interactive_verification.tex`, `W/section_6_discussion.tex`,
  `W/star_methods.tex`;
- `W/title.tex`. It also gives a different title from the built one (next table).

### 1.2 Section by section

| Section (file) | Purpose today | Problems |
|---|---|---|
| Title (`00_shared/title.tex:5`) | "SciTeX: reproducible research automation with Clew verification" | Ecosystem framing, not the claim-verification thesis. `W/title.tex:3` gives a second, unbuilt title ("cryptographic DAG verification"). The two have drifted. |
| Highlights (`W/highlights.tex:7-19`) | 7 bullets | Built on tamper detection, grouper compression, references and "five object classes". None of these is E1–E5. `:17` types "${\sim}18$ s session overhead" by hand, which contradicts E5: ~1 s per session for Clew (`docs/dev-runs/2026-11-18-e5-cost.md:380-384`). |
| Abstract (`W/abstract.tex:7`) | Gap, Clew, three validation layers | The validations are tamper (i), bibliography (ii) and CORE-Bench accuracy (iii); E1–E5 are absent. (iii) makes capsule accuracy a headline, against `hypotheses.md:40`. The final sentence says every number "is rendered at compile time from a registered session hash", which is false today: S2 = 0/68 (§1.3). The provenance-vs-correctness boundary is stated well and should be kept. |
| Introduction (`W/introduction.tex`) | Crisis → gap → hypothesis → Clew | The falsifiability opening (:7), the crisis (:10) and the generation-vs-verification positioning (:19) are reusable. The local-model paragraph (:22) argues for Qwen/apptainer, but the current solver model is Muse Spark 1.3 (`docs/dev-runs/2026-11-19-live-pilot.md:15`); it is off-thesis. The hypothesis (:25) is a single hypothesis with no E-numbering. :31 promises "tamper-detection accuracy, per-session overhead, data-style invariance". |
| Methods (`W/methods.tex`) | Concept, forward/reverse, linter, playbook, isolation | Internal jargon: "Clew Unit" (:19-30), "scitexify" (:14), SAC (:85, :90-98), "hard/soft mode" and `CLAUDE.md` (:81), A2A (:85), Spartan/GPFS/LiteLLM (:83, :96). The running case is a benchmark capsule ID (`capsule-0201225`, :30). "Verification levels L1/L2/L3" (:60) collide with slice levels 0/1/2 (`e2-e5…protocol.md:22-23`). An L3 registry is described with no evidence that it was tested. Slicing on demand is not stated; it is required by the #275 hypotheses diff. |
| Methods draft (`W/methods_infra_hardening_draft.tex`, sections at :15 and :91) | Masking layers, cohort-A hardening | Infrastructure log, not method. About 25 SAC occurrences and capsule IDs (:108-153). |
| Results (`W/results.tex`) | Six demos + cohort translation + meta-demo | The demos are tamper (EXP-02, :17), I/O and linter counts (:34-36), session patterns (:51), style invariance (EXP-06, :61-67), grouper (EXP-07, :75) and references (:83-89). None tests E1–E5. Hand-typed numbers: 1.47/1.72/1.60 s (:17), "5 repeats … 35 total" (:19), hash and "9,751 bytes" (:64), "20 patients × 3 metrics" (:75), "90 … capsules" (:97). |
| Results draft (`W/results_cohort_a_draft.tex`) | Cohort-A accuracy, "two intelligence axes" | All numbers are hand-typed (:30-37, :63-66, :75, :99-179). The arithmetic is inconsistent: 44 capsules is called 96.7 % (:30-32), but the cohort size claim renders 49 (`00_shared/claims.json`, `cohort_a_n_size`), and 44/49 = 89.8 %. Accuracy is the "headline number" (:71). The abstract's (iii) rates are a different set: on #278's branch they render 98.5/100/90 % (PR #278 body). |
| Discussion (`W/discussion.tex`) | Findings, prior work, limits, implications | :7 restates tamper and "18 s" by hand. :26 has "${\sim}18$ s". The prior-work paragraphs (:10-18) are reusable. :31 "manuscript-as-graph" is a good closing idea, but it currently over-claims. |
| Data availability (`W/data_availability.tex`) | Links | No evidence bundle, no Live Paper, no `clew` commands. |
| Figures (`W/figures/caption_and_media/`) | `01_clew_dag`, `02_figrecipe` | Both render as "Missing Figure" placeholders (PR #279 body). The `01_clew_dag` caption shows a *hypothetical* break and says "cryptographic proof of reproducibility". `methods.tex:83` cites a panel B of it for `capsule-0201225`, which the caption does not have. |
| Supplementary (`02_supplementary/contents/figures/caption_and_media/`) | 5 captions | `01_eeg_signal_comparison`, `03_ripple_distributions` and `05_case_study` come from another paper. |

### 1.3 Cross-cutting problems

1. **Numbers not from claims.** S2 = 0/68 occurrences verified; all 68 are unregistered
   (`docs/dev-runs/2026-11-25-s2-claim-coverage.md` on branch `docs/s2-claim-coverage-20261125`,
   "Summary"). Every `claims.json` entry except `bix6_*` has `session_id: null`
   (`00_shared/claims.json`). `cohort_scope/summary.json` was hand-written (PR #278, blocker b).
   The vendored writer never defined the claim macros (PR #278 "Also found"; PR #279). On engine
   2.44.1 the sanitised cites (`\vclaim{cohortansize}`) no longer resolve; real ids are needed
   (PR #279, "Interaction with #278").
2. **Undefined references.** These labels are cited but defined nowhere in `01_manuscript` or
   `02_supplementary`:
   - `fig:cohort_a_apples_to_apples` (`methods.tex:51,83,98`);
   - `fig:cohort_a_results` (`results_cohort_a_draft.tex:80`);
   - `sec:methods_sigfig_comparator` (`…draft.tex:25,56,76,107`);
   - `sec:results_cohort_a` (`introduction.tex:22`, `methods.tex:83,96`);
   - `sec:results_cohort_a_remeasure`, `sec:discussion_abstention_primitive`,
     `sec:future_cross_cohort`;
   - `sec:supp_serving_stack` (`methods.tex:96`).
3. **Hypothesis numbering differs between artefacts.**
   - Manuscript: one unnumbered hypothesis (`introduction.tex:25`). The unbuilt
     `section_6_discussion.tex:19,21` has H1/H2, which are post-hoc explanations of the June
     tie (`hypotheses.md:60-61`).
   - Docs: C1–C3 and E1–E5 (`hypotheses.md:24-38`).
   - `study-plans/h1-h2-protocol.md:8` uses H1 = translation fidelity.
   - Company decks: 仮説1–3, mapped in `hypotheses.md:52-58`.
   - S1–S4 are defined only in an untracked file (S2 report, "What S2 measures").
   - **Decision proposed here: the paper uses E1–E5 only.** C1–C3 become the contribution
     sentence. H1/H2 and 仮説 never appear.
4. **Jargon to remove or define.** SAC, "Clew Unit", scitexify/scitexification, cohort A/B/C,
   capsule IDs, Spartan, GPFS, LiteLLM, MCP "hard/soft mode", A2A, EXP-0n, and "L1/L2/L3
   verification levels" (locations in the §1.2 table).
5. **Stale framing.** The paper is currently "tamper detection + ecosystem + capsule accuracy".
   The thesis is instead "capture (E1) → minimal sufficient slice (E2) → faithful under faults
   (E3) → readable (E4) → cheap (E5)".

---

## 2. Proposed structure

### 2.1 Title options

1. *Verification, not generation, is the bottleneck: tracing each manuscript number to a minimal
   provenance graph*
2. *Clew: from a manuscript claim back to the minimal graph of code and data that produced it*
3. *Recording research as a by-product, verifying claims on demand*

### 2.2 Abstract skeleton (no numbers; every value is a claim macro)

> AI agents and humans now produce analyses faster than anyone can check them. Checking a published
> number usually means reading code, logs and files that the number never depended on. We present
> Clew. Tools that researchers already use record each step as an input → program → output
> triplet without extra effort. On demand, Clew *slices* this record into the minimal graph that
> connects one manuscript claim to its source data. Clew establishes provenance (this number came
> from this code and these data, unchanged); it does not establish scientific correctness.
> - **E1, capture.** Across agent-written projects, recording captured
>   \vclaim{e1_recall_median} of the inputs and outputs that an independent system-call trace
>   observed, at precision \vclaim{e1_precision_median}.
> - **E2, slices.** Re-running only the slice reproduced \vclaim{e2_sufficiency_frac} of claims,
>   and \vclaim{e2_minimality_frac} of slice nodes were necessary. A slice holds
>   \vclaim{e2_size_files_median} of the files a reviewer would otherwise open. It is not smaller
>   by bytes, because input data dominate.
> - **E3, planted faults.** Clew reported \vclaim{e3_reached_correct} of affected claims in the
>   correct state, with \vclaim{e3_wrong_supported} wrongly supported and
>   \vclaim{e3_controls_unchanged} unaffected claims unchanged.
> - **E5, cost.** Recording cost \vclaim{e5_delta_per_session} per session plus
>   \vclaim{e5_cost_per_input} per input, and verifying a claim took \vclaim{e5_verify_per_claim}.
> - **E4, readability.** A pre-registered test of whether slices help reviewers find faults is
>   reported as [E4: pending freeze].
>
> Every number in this paper is a registered claim. Its slice can be checked with the commands in
> Box 1 or browsed in the paper's Live Paper view.

### 2.3 Section outline (one message each)

| § | Section | Single message |
|---|---|---|
| 1 | Introduction | Checking claims, not producing them, is now the bottleneck. Existing provenance tools record everything or require extra steps. We need the *minimal* backward path from a claim, obtained without extra effort. |
| 2 | Clew in one example (Fig. 1, Box 1) | Using one claim of this paper: what is recorded, what a slice is, and what `verify` reports. |
| 3 | Design | Triplet capture through existing tools; slicing levels (run closure → path-pruned → declared inputs); the claim value-vs-source check; the outcome vocabulary. |
| 4 | Evaluation protocol | Experiments E1–E5; development vs time-split test; manipulation check; capsule accuracy as no-harm only. |
| 5.1 | E1 Capture (Fig. 2) | Recording captures nearly all real inputs and outputs without author effort. The misses fall into named classes. |
| 5.2 | E2 Minimal, sufficient slices (Fig. 3) | Slices are sufficient and mostly necessary, and much smaller in files. They are not smaller in bytes. |
| 5.3 | E3 Faithful under faults (Fig. 4) | Every affected claim is reported in the correct state; there are no false alarms. |
| 5.4 | E4 Readability | Pre-registered design; result pending (or reported after the freeze). |
| 5.5 | E5 Cost (Fig. 5) | About a second per session, milliseconds per input. Verification cost follows the slice, superlinearly. |
| 5.6 | No-harm check | Capsule accuracy with and without SciTeX is reported, not interpreted. |
| 6 | Discussion | What a slice proves and does not prove; limits (declared inputs, tool-internal reads, short sessions, same-model reviewers); the manuscript as a graph of checkable claims. |
| — | Methods (end matter) | Instruments, materials, the time-split protocol, and the sandbox described in plain words. |

---

## 3. Glossary (defined once, in §2–3)

| Term | Definition used in the paper |
|---|---|
| Claim | A number in the manuscript, registered with the file (and location in that file) it was read from. |
| Triplet | One recorded step: input files → program run → output files, each file identified by its content hash. |
| Run | One execution of a program. Its triplet is recorded automatically. |
| Lineage | The chain of runs and files recorded upstream of a file. |
| Slice | The minimal sub-graph connecting a claim to its source data. It is computed on demand. *Level 0*: every run upstream; *level 1*: only runs and files on a path to the claim; *level 2*: honours declared inputs. Only the operation is called "slice"; "prune" appears only in prose. |
| Verify | Recomputing hashes and the claimed value along the slice. The result is one outcome: supported, or a named reason (source changed, upstream changed, value differs, no lineage, …). |
| Provenance / correctness | Provenance: the number came from this code and data, unchanged. Correctness (not claimed): the analysis is right. |
| Planted fault | A deliberate change, of a known class, to a copy of a finished project. |
| Live Paper | An HTML view of the manuscript in which each claim shows its state and its slice. |

Retired from the text: Clew Unit, scitexify, cohort, SAC (say "a sandboxed container runner"),
L1/L2/L3 verification levels, EXP-0n.

---

## 4. Running example: this paper's own E3 headline claim

**Choice.** The claim `e3_reached_correct`: "Clew reported N/N planted-fault-affected claims in the
correct state". Today's development value is 476/476 (`docs/dev-runs/2026-11-19-e3-rerun-clew034.md:52`).

Why this claim:
- It is the paper's strongest thesis claim (deterministic B→A).
- The reader can reproduce *its* fault behaviour in one step (below).
- Its slice is small, while the raw material behind it is large: a 2 h run over 257 fault
  copies (`…clew034.md:22`, `:52`). That contrast is the paper's point.

The same claim id is used in §1 (motivation), §2/Box 1 (walk-through), §5.3 (value) and the
Discussion. Its value changes after the post-freeze run; the id does not.

**How the slice is produced.** All of these are to write; see §6.
1. The archived E3 per-claim summary (`claims_summary.json` in the E3 output directory,
   `…clew034.md:23-26`) is the **source data**. It is loaded with `stx.io.load` inside an
   `@stx.session` script, `scripts/paper/summarise_e3_claims.py`, and recorded as an external
   input with its hash.
2. That script saves `e3_claim_states.csv` and registers `e3_reached_correct` with a CSV
   row/column locator. A locator makes the value checkable; without one it is `VALUE_UNCHECKED`
   (scitex-clew skill `06_minimal-slice-and-claim-values.md`).
3. `clew slice e3_reached_correct --json` and `clew slice e3_reached_correct --compare` export
   the graph and the level-0/1/2 counts (scitex-clew skill `04_cli-reference.md:41-59`).
4. `scripts/paper/plot_fig1_running_example.py` (`@stx.session`) renders the slice JSON as a
   graph panel through figrecipe's Graphviz/Diagram backend (figrecipe skill `07_diagram.md`).
   It draws the counts panel from the same JSON.
5. Panels are sized in mm and composed with `fr.compose` in mm mode (figrecipe skill
   `17_composition.md`, "Mode 2"). A rendered panel is never rescaled and nothing is tiled as a
   raster. The composed figure is itself a registered output (scientific skill
   `01_figures_02_provenance-and-verification.md`, "Every figure is a Clew claim").
   - Open: the fleet's "8-point figure-design doctrine" was not found in the local skill trees
     (`~/.claude/skills/scitex`, `scitex-dev/src/scitex_dev/_skills/scientific`). The figure plan
     follows `01_figures_01_standards.md`, `01_figures_04_typography-…md` and
     `00_planning_02_paper-structure.md` until it is located.

**Option.** If the E3 aggregation (`python -m scripts._fault_eval claims`) itself runs under
`@stx.session`, the slice reaches the per-copy verdict files. That makes the slice richer but
much larger. Decide after measuring both with `--compare`.

**Box 1 "Check this paper yourself"** (main text). The reader runs these commands from a clone,
store-free:
```bash
clew bundle verify .scitex/clew/evidence-bundle.json --json   # every claim; exit 0 = all supported
clew bundle rerun  .scitex/clew/evidence-bundle.json --json   # re-execute the recorded runs
```
- The bundle is exported by `clew bundle export --sign-key …`, which signs it and ships it with
  the repository (scitex-clew skill `08_evidence-bundle.md`).
- In the authors' environment, the same check is `clew verify --strict --json` and
  `clew slice e3_reached_correct --json`.
- A one-line tamper exercise: edit one cell of `e3_claim_states.csv` and re-verify. The expected
  outcome is `12 HASH_MISMATCH` (exit table, `04_cli-reference.md:87-135`).
- **Open check before writing Box 1:** whether `clew slice` accepts a bundle. If it does not,
  the reader-side graph is the bundle's `claims[].graph` as rendered by the Live Paper.

**Live Paper.**
- The view is built with `clew export-evidence --out report.json` and then
  `scitex-live-paper render … --evidence-report report.json` (scitex-clew skill
  `07_evidence-provider.md`). The two are coupled only through the evidence-report contract.
- Untagged text gets no verdict.
- **No preprint is posted.** The view is therefore shared with reviewers only, and its URL is a
  submission-time decision.
- `W/interactive_verification.tex` (not built) holds a GitHub placeholder URL. Bring it into
  the build only once a private reviewer URL exists.

---

## 5. Figure plan

Column grid: 1 col = 89 mm, 1.5 col = 136 mm, 2 col = 183 mm. Style SCITEX: label 7 pt, tick and
legend 6 pt, title 8 pt. One claim, one figure, one Results subsection
(`00_planning_02_paper-structure.md`). Every panel reads a CSV saved by a registered run.
Producers are new verb-form scripts under `scripts/paper/`. The existing
`scripts/paper/make_apples_to_apples_figure.py` is retired from the main text.

| Fig | Message | Panels (mm, w × h) | Producer (to write) → data source |
|---|---|---|---|
| 1 (2 col) | One claim, its slice, and the material it replaces | A: schematic, forward A→B (uncertain) vs backward B→A (verified), 89×60. B: slice graph of `e3_reached_correct`, 89×60. C: files/runs at raw vs level 0 vs level 1 for this claim, 89×45. D: outcome legend with the planted-fault → outcome mapping, 89×45 | `plot_fig1_running_example.py` ← `clew slice --json/--compare` |
| 2 (1.5 col) | E1: capture is near complete; misses are classed | A: per-script recall vs precision per run, 66×55. B: missed items by general class, 66×55 | `plot_fig2_e1_capture.py` ← batch-2 `e1.json` (`2026-11-18-capsule-batch2.md:124-145`) |
| 3 (2 col) | E2: sufficient, mostly necessary, small in files, not in bytes | A: sufficiency per project (feasible / infeasible shown), 58×50. B: fraction necessary per claim, 58×50. C: slice/raw by files and by bytes, paired per claim, 58×50 | `plot_fig3_e2_slices.py` ← `minimality.json`, `replay.json` (`2026-11-18-e2-minimality-size.md:302-307`) |
| 4 (2 col) | E3: every affected claim in the correct state | A: fault class × reported outcome count matrix (per claim), 120×60. B: copy-level detection by class, with controls, 58×60. The running-example claim is marked | `plot_fig4_e3_faults.py` ← `claims_summary.json`, `summary.json` (`…clew034.md:23-26`) |
| 5 (2 col) | E5: fixed + per-input cost; verification follows the slice | A: Δ wall per session by material, 58×50. B: cost vs inputs per session, 58×50. C: verify time vs slice runs × files (log–log), 58×50 | `plot_fig5_e5_cost.py` ← `e5-cost/{overhead,verify}` (`2026-11-18-e5-cost.md:364`), plus the rebuilt-image run |
| ED1 | No-harm: accuracy A0 vs A3 per project; manipulation check | 1 col table | `summarise_noharm.py` ← batch-2 results |
| ED2 | E4 design (crossover, packets) | 2 col schematic | `plot_ed2_e4_design.py` |

Current `01_clew_dag` and `02_figrecipe` are dropped. FigRecipe's data/style separation becomes one
Methods sentence, with no figure.

---

## 6. Claims plan

Legend for blockers:
- **[STORE]**: needs the private store and role setup (PR #278 plan step 2).
- **[RERUN]**: the final value needs the post-freeze run (`e2-e5…protocol.md:78-90`).
- **[FREEZE]**: needs a researcher decision (#275, #276).
- **[ENGINE]**: needs #279 and the cite switch.

Every new claim is registered by an `@stx.session` script with a locator.

| Claim id (new unless noted) | Text it backs | Dev value and source | Producer → output | Blocked on |
|---|---|---|---|---|
| `e3_reached_correct` | running example | 476/476 (`…clew034.md:52`) | `summarise_e3_claims.py` → `e3_claim_states.csv` | STORE, RERUN |
| `e3_wrong_supported` | E3 | 0 (`…clew034.md:52`) | same | STORE, RERUN |
| `e3_value_unchanged` | E3 caveat | 4 (`…clew034.md:52`) | same | STORE, RERUN |
| `e3_controls_unchanged`, `e3_unreached_unchanged` | E3 | 138/138, 517/517 (`…clew034.md:58-59`) | same | STORE, RERUN |
| `e3_copy_detect_<class>` (9 classes) | E3 copy-level, Fig. 4B | e.g. wrong_binding 25/34 (`…clew034.md:112`) | same | STORE, RERUN |
| `e3_n_copies`, `e3_n_projects`, `e3_n_excluded` | E3 material | 257 / 23 / 2 (`…clew034.md:30,52`) | same | STORE, RERUN |
| `e1_recall_median`, `e1_precision_median` | E1, abstract | 0.92 ± 0.10 / 0.99 ± 0.03 (`2026-11-19-rebuild-clew030.md:161-162`) | `summarise_e1_capture.py` → `e1_capture.csv` | STORE, RERUN |
| `e1_n_runs`, `e1_n_projects` | E1 | 12 / 4 (`capsule-batch2.md:3`) | same | STORE |
| `e2_sufficiency_frac`, `e2_n_infeasible` | E2 | 51/51, 12 (`e2-minimality-size.md:200-205`) | `summarise_e2_slices.py` → `e2_slices.csv` | STORE, RERUN |
| `e2_minimality_frac` | E2 | 256/270 (`rebuild-clew030.md:177`) | same | STORE, RERUN |
| `e2_size_files_median` | E2 (proposed metric) | 0.167 (`rebuild-clew030.md:140`) | same | FREEZE (#275), RERUN |
| `e2_size_bytes_median` | E2, the missed target | 0.385 (`rebuild-clew030.md:189`) | same | STORE, RERUN |
| `e5_delta_per_session` | E5 | 0.73–0.78 s (`rebuild-clew031.md:69-74`) | `summarise_e5_cost.py` → `e5_cost.csv` | STORE, RERUN |
| `e5_cost_per_input` | E5 | 1.9 / 3.6 ms (`rebuild-clew031.md:77-78`); this is hand-derived, so the producer must compute it with uncertainty (PR #275, open item 4) | same | STORE, RERUN |
| `e5_overhead_pct` | E5, the missed target | 16.5–35.2 % (`rebuild-clew031.md:69-70`) | same | STORE, RERUN |
| `e5_verify_per_claim` | E5 | 0.40–0.52 s (`e5-cost.md:428-432`) | same | STORE, RERUN |
| `e5_verify_slowest` | E5 limit | 21.9 s at 101 runs / 1101 files (`e5-cost.md:469`) | same | STORE, RERUN |
| `e4_*` (primary effect, CI, n units) | E4 | none exists | `scripts/_read_eval` analysis → CSV | FREEZE (#276), RERUN |
| `noharm_acc_a0`, `noharm_acc_a3`, `manip_check_a3` | ED1 | 41/66, 39/66, 12/12 (`capsule-batch2.md:98,103,112`) | `summarise_noharm.py` | STORE, RERUN |
| `slice_example_{files,runs}_{l0,l1,raw}` | Fig. 1C, §2 | not measured | `plot_fig1_running_example.py` | STORE |
| `refs_verified`, `refs_total`, `refs_contradicted` (existing) | optional Supplementary only | 170 / 225 / 0 (`claims.json`) | `scitex_packages/exp_scholar_citations.py`; the `167M` fallback must go (PR #278) | STORE, ENGINE |
| Retire: `tamper_*`, `n_tamper_types`, `grouper_*`, `n_format_exts`…`n_linter_*`, `n_session_*`, `n_roundtrip_*`, `n_verification_levels`, `n_mcp_tools`, `cohort_*`, `corebench_*`, `bixbench_*`, `bix6_*`, `cohorta_inter_*` | no longer in the text | — | remove cites first, then entries | ENGINE |

Numbers quoted from the literature (e.g. `introduction.tex:10`) are citations, not claims. The paper
states this scope: "every number produced by this study is a registered claim". The S2 gate is
S2 = 1.0 over the built text, and it is the acceptance test of the last PR (§8).

---

## 7. Results framing for E1–E5 (development material only, stated as such)

Every value below is *development* material, from runs made while the tools were being fixed
(`e2-e5…protocol.md:78-90`). The paper's headline values come from the post-freeze run. Until then,
the text says "development" next to each value.

- **E1 Capture.**
  - Batch 2 (A3 arm): per-script recall 0.90 ± 0.13 and precision 0.95 ± 0.12 over 12 runs
    (`2026-11-18-capsule-batch2.md:126`).
  - Replayed on the current stack: 0.92 ± 0.10 / 0.99 ± 0.03 (`rebuild-clew030.md:161-162`).
  - Misses: reads made by tools for their own purposes, i.e. verification and save-time
    comparison. A diagnostic rescore that treats these as tool reads gives 17/17 and 7/7. It
    rests on an inference from syscall order, and the general scoring rule is unchanged
    (`2026-11-20-e1-read-attribution.md:9-10,25-28,43-45`).
  - Precision of 0.67 on external-input probes comes from how the instrument is defined; it is
    not a capture error (`2026-11-18-e2-probes.md:185`).
  - n = 3 per cell; no inference.
- **E2 Slices.**
  - Level-1 sufficiency 51/51; 12 claims are infeasible to replay and are counted, not dropped
    (`e2-minimality-size.md:200-205`).
  - Minimality 249/277 = 0.90 on clew 0.26 and 256/270 = 0.95 on 0.30 (`rebuild-clew030.md:176-177`).
    Unnecessary nodes fall into three named classes (`e2-minimality-size.md:266-273`).
    Single-node ablation misses jointly redundant nodes (`:295-296`).
  - Level 2 equals level 1 because nobody declared inputs (`:262-264`).
  - **Size target missed.** The pre-set "≤ 10 % of raw bytes" was not met: median 0.395, then
    0.385 (`e2-minimality-size.md:275-280`, `rebuild-clew030.md:189`), because input data
    dominate.
  - By files the slice is 0.143 of raw, or 0.167 of the reviewer view (`rebuild-clew030.md:140`).
  - The file-count metric was proposed after the miss was seen. The text must say so (PR #275).
  - The slice is computed on demand, not at registration (#275 hypotheses diff).
- **E3 Faults.**
  - Per registered claim: 476/476 in the correct state, 0 wrongly supported, 4 whose value the
    plant did not change; unreached claims unchanged 138/138 and 517/517
    (`…clew034.md:52-59`).
  - Copy-level detection under the default verify is lower for three classes: wrong_binding
    0.74, value_transcription 0.88, capture_loss 0.80 (`…clew034.md:112-115`). The reason is
    that `NO_LINEAGE` and `VALUE_UNCHECKED` are warnings unless `--strict` is set.
  - The external classes have n = 1 each, and 2 projects were excluded (`…clew034.md:30,129`).
  - Planted faults are synthetic classes, so they do not test faults that preserve hashes.
- **E4 Readability.**
  - **No observation exists.** The harness is checked: dry run (`2026-11-18-e4-dryrun.md:1-11`),
    sealed review server and live reader qualification (`2026-11-20-e4-sealed-mcp.md:22-29`),
    and null calibration on archived designs (`study-plans/e4-readability.md:213-226`).
  - The freeze proposal is open (PR #276). Its reviewers use the same model as the solvers, so
    shared model bias is not controlled (#276, §2).
  - The paper reports E4 only after freeze and run, or states it as pending. It is never
    inferred from pilots.
- **E5 Cost.**
  - Clew adds 0.95–1.16 s per session on clew 0.26 (`e5-cost.md:380-384`) and 0.73–0.78 s on
    0.31 (`rebuild-clew031.md:69-74`).
  - **% target missed.** The pre-set "≤ 10 % wall" was not met: 15.0–17.5 % (`e5-cost.md:247-250`)
    and 16.5–35.2 % on 0.31 (`rebuild-clew031.md:69-70`), because sessions are short.
  - Per input: 1.9 / 3.6 ms (`rebuild-clew031.md:77-78`).
  - Verifying a real claim takes 0.40–0.52 s (`e5-cost.md:428-432`).
  - Cost follows the slice, but superlinearly in runs × files, with a small project effect.
    The target is "partly met" (`e5-cost.md:433-464`).
  - Session start-up, not Clew, was the dominant SciTeX cost. It is fixed in packages but not
    yet in the measured image (`2026-11-18-e5-session-startup.md:1-10,103-110`).
- **No-harm.**
  - Accuracy A0 41/66 vs A3 39/66, n = 3 per cell. Only one project differs, by 2 questions
    over 3 repeats.
  - Manipulation check: 12/12 A3 runs (`capsule-batch2.md:98-117`).
  - The June cohort-A figures (`results_cohort_a_draft.tex`) predate the protocol and are dropped.

---

## 8. Ordered execution plan (small PRs; each compiles; no preprint is posted)

Every PR compiles with `make compile` against a private store DSN, never `fleet-store-host` (PR #279,
"Behaviour change"). Unfinished claims render as an explicit `[TODO claim]` plus a LaTeX warning,
as in PR #278.

| # | PR | Depends on | Content |
|---|---|---|---|
| 0 | (existing) #279 then #278 with the cite switch | — | Engine 2.44.1, real claim ids, `claims_rendered.tex`. Another agent is editing cites now; this plan does not touch them. |
| 1 | `docs/` hypotheses and terminology | researcher | Accept E1–E5 as the only numbering; retire H1/H2 and S-ids in prose; take the glossary (§3); decide #275 and #276. |
| 2 | Skeleton | 0 | New section files following §2.3. Remove the `\input` of both drafts (`methods.tex:109`, `results.tex:122`). Move unbuilt and legacy files to `W/legacy/`. Drop the other paper's supplementary captions. Each section carries one TODO line with its message. Fix the undefined labels by deletion. |
| 3 | Design + glossary text | 2 | §2–3 prose with no numbers; jargon removed (§1.3 item 4). |
| 4 | Private store and producers | 0, [STORE] | Register the §6 claims from the archived dev artefacts under `@stx.session` (#278 plan steps 1–4). |
| 5 | Fig. 1 + Box 1 + running example | 4 | Slice export, figure, `clew bundle export`; resolve the "slice on bundle" check. |
| 6–9 | Figs 2–5 + Results 5.1–5.5 | 4 | One PR per experiment: script, CSV, recipe, caption, paragraph. |
| 10 | Extended Data | 4 | No-harm table, E4 design schematic. |
| 11 | Live Paper | 5 | `clew export-evidence`, local render, a reviewer-only URL in Data availability. |
| 12 | Intro, Discussion, Abstract, Highlights, Title | 6–9 | Written last (`00_planning_02_paper-structure.md`), from the claims that hold. |
| 13 | S2 gate in CI | 12 | Fail when S2 < 1.0, when `[claim:` appears in the PDF, or when `clew verify --strict` exits non-zero. |
| 14 | Post-freeze swap | freeze T, [RERUN] | Re-run with the frozen stack. Claims update in place; the text changes only where the conclusions change. |
