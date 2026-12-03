# Manuscript rewrite log — 2026-11-25

Running record of the manuscript rewrite that follows
[`docs/manuscript-revision-plan.md`](../manuscript-revision-plan.md) (PR #280). One section per
merged PR. Every number in the manuscript is a `\vclaim{<id>}`; this log names the producer of
each new claim and every judgement made on the way.

Defaults set for this rewrite (from the researcher's brief of 2026-11-25):

1. All E1–E5 numbers are development results, labelled "development" in the text and
   replaceable by post-freeze values under the same claim ids.
2. E4: the protocol is described and the results are stated as pending. No runs.
3. Cohort-A capsule accuracy appears only in a short no-harm paragraph. The cohort-size numbers
   that depend on the hand-written `data/cohort_scope/summary.json` are left out. The
   unregistered drafts are removed from the build.
4. The paper is Clew-centred; SciTeX tools are the producers that feed Clew. E1–E5 is the only
   numbering. The operation is called "slice" ("prune" only in prose).
5. E2 size: the file-count metric (#275), labelled provisional, with the missed bytes target
   stated alongside. E5: a fixed per-run cost plus a per-input cost, with the missed % target.
6. Running example: the claim `e3_reached_correct` (provisional).
7. No preprint is posted.

Compile: `env -u BASH_ENV make -C <repo> compile`, against the private store only (the
Makefile's store guard), with scitex-writer 2.44.1 on `PATH`
(`/scratch/ywatanabe/paper-scitex-clew-runs/writer-venv-2.44.1`, scitex-writer 2.44.1 +
scitex-clew 0.36.4). The user interpreter has scitex-writer 2.24.1, whose missing
`check_claim_values` fails the compile's "Claim Value-vs-Source Check".

## PR 1 — skeleton, structure, title, drafts out of the build

- New title (plan §2.1, option 2) and keywords; abstract and highlights reduced to the
  no-number skeleton of plan §2.2.
- Section layout of plan §2.3. `base.tex` is engine-vendored, so the files map to sections as
  follows: `introduction.tex` §1; `methods.tex` §2 "Clew in one example", §3 "Design",
  §4 "Evaluation protocol"; `results.tex` §5 (E1–E5, no-harm); `discussion.tex` §6 and the
  Methods end matter.
- Out of the build, into `01_manuscript/legacy/contents/`: the two unregistered drafts
  (`methods_infra_hardening_draft.tex`, `results_cohort_a_draft.tex`, which carried the
  "44 capsules = 96.7 %" error), the files that were already unbuilt, the old main-text figure
  and table captions, and a copy of each rewritten section (`*_pre-2026-11-25.tex`).
- Supplementary: the ecosystem material and the captions copied from another paper moved to
  `02_supplementary/legacy/`; a stub for the two Extended Data items remains.
- Undefined labels: all 8 cited-but-undefined labels lived in removed text; none remains.
- Introduction: paragraphs 1–4b kept (citations, no numbers of ours); the local-model paragraph
  (Qwen/apptainer) dropped as off-thesis; the rest is a TODO written last.
- Discussion: the prior-work paragraphs kept, stripped of the L3 registry, the "five object
  classes / three verification levels / AST linter" list and the notebook-compilation paragraph.
- `config/DEV_RUNS.yaml` (archived development run directories) and `config/TARGETS.yaml`
  (the study plan's PROPOSED thresholds) added for the producers of PR 3.

## PR 2 — "Clew in one example", Design, Evaluation protocol, glossary

- §2 walks the running example `e3_reached_correct` through record → claim → slice / verify /
  rerun, and states what the slice does not show. Fig. 1 and Box 1 are TODOs for step 4.
- §3 Design: recording through four mechanisms (session boundaries, `stx.io`, the audit hook
  on `open`, external inputs) with the two blind spots (compiled code bypassing `open`,
  spawned subprocesses); slices on demand at levels 0/1/2; the value-versus-source check; the
  outcome vocabulary (names only, no exit codes); a glossary (§3.5) from plan §3.
- §4 Evaluation protocol: E1–E5 as the only numbering, the material (agent arms A0/A3,
  probes), the manipulation check, the no-harm check, and development versus the time-split
  test. No number is typed; sections 2–4 state no results.
- Retired from the text, per plan §3: Clew Unit, scitexify, cohort, SAC (now "a sandboxed
  container runner"), L1/L2/L3 verification levels, EXP-0n.

## PR 3 — Results E1–E5 with claims, Methods

- Four producers under `scripts/paper/` (each an `@stx.session` script that reads one archived
  development run named in `config/DEV_RUNS.yaml` with `stx.io.load`, calls the project's own
  instrument code, and saves `data/paper_*/summary.json` plus a per-unit CSV):
  `summarise_e1_e2_slices.py`, `summarise_e3_claims.py` (the running example's producer),
  `summarise_e5_cost.py`, `summarise_noharm.py`. Their claim specs are
  `scripts/_register_claims/_specs_{e1_e2,e3,e5,noharm}.py`; the record types moved to
  `_spec_types.py` to avoid an import cycle.
- `register_claims.py --only <spec> ...` mints only the named specs, so the new claims were
  registered without re-minting the older ones (whose evidence predates the current scripts).
  It ran with scitex-writer 2.44.1 against the private store. Writer 2.44 rewrites
  `claims.json` as a derived export of the store; the committed file keeps the legacy format
  with the 83 new entries added verbatim from that export (0 existing values changed).
- 83 claims; every value equals its dev-run record, except the E5 per-input cost (item 6).
- `config/TARGETS.yaml` thresholds are echoed into the summaries, so the text cites the missed
  targets as claims too. The E5 producer also records the bootstrap coverage and the payload
  sizes, so no unit size or interval level is typed.
- Results §5.1–5.6 and the Methods end matter are written; the abstract and highlights wait
  for step 5.

## PR 4 — Fig. 1 (the running example's slice) and Box 1

Interpreters: producers ran with the pinned test venv (scitex 2.30.8, scitex-clew 0.34.0,
figrecipe 0.44.7); registration, every `clew` command and the compile used
`writer-venv-2.44.1` (scitex-writer 2.44.1, scitex-clew 0.36.4). Private store only.

- **`e3_reached_correct` is now a located, lineage-bearing claim.** The E3 producer was re-run
  in this worktree (its outputs are byte-identical to the committed ones), and the claim moved
  from `summary.json` (no locator) to `e3_claim_states.csv` with a row/column locator for both
  numbers (`{"row": {"group": "all fault classes"}, "column": "correct_excl_value_unchanged" /
  "judged_excl_value_unchanged"}`). It is minted by the new spec `paper_e3_faults_states`
  (`_specs_e3.py`); `ClaimSpec` gained an optional `source_keys`, which `Registrar.add` passes to
  `sw.claim.add` (a located claim that writer refuses now raises). Writer type `value` with a
  `{correct}/{judged}` template: only `value` claims render a dict through its template.
- **Coexistence with the writer-migrated claim.** Writer 2.44 stores its claims IN clew (one row
  per id); there is no second, clew-native claim. Re-registering through the registrar replaces
  that one row, so the writer view (`\vclaim`, claims.json) and the clew view (`clew verify`,
  `clew slice`) are the same claim with the same locator and source run. A clew-native
  `add_claim` under the same id would have been treated as "not a writer claim" and re-imported
  over by the next writer sync, so it was not used.
- **Fig. 1 evidence and figure in two sessions.** `summarise_fig1_slice.py` reads the slice through
  `scitex_clew.slice` / `compare_levels` and counts the archived E3 run directory with
  `os.scandir`/`stat` (no file opened), writing `data/paper_fig1/slice_l1.json` and
  `slice_counts.csv`; the ten `slice_example_*` claims (`_specs_fig1.py`) carry row/column
  locators into that CSV. `plot_fig1_running_example.py` draws the figure from those two files.
  One session doing both was tried first: clew 0.34.0 records files that the same run wrote and
  then read back (fr.compose reading its panels, `stx.io.load` of a panel) as run inputs. In the
  project they were linked to earlier runs that had written the same bytes (`STALE_LINEAGE`);
  in a temporary directory they became external inputs that no longer exist
  (`EXTERNAL_MISSING`). Splitting keeps the claims' lineage to one small run; the figure run
  still carries that capture artefact. The clew-side fix (a write-then-read in one run is an
  intermediate, also for the `stx.io.load` hook and for temp files the run created) is open.
- **Box 1** lists only commands run on this worktree: `clew slice`, `clew slice --compare`,
  `clew verify --strict --json`, a one-cell tamper (`sed` on the row label → `HASH_MISMATCH`),
  the `git checkout` restore (→ `OK`), and `clew bundle verify` on an unsigned bundle exported by
  `clew bundle export` and committed at `.scitex/clew/evidence-bundle.json`. `clew slice` does not
  read a bundle (a bundle path is treated as a plain file: no runs).
- The figure media is committed: `.scitex/writer/.gitignore` now un-ignores
  `01_manuscript/contents/figures/caption_and_media/[0-9]*.png`.
## PR 5 — Introduction, Discussion, Abstract, Highlights (written last)

- Introduction paragraphs 5–8: the minimal backward path, the contribution (capture, on-demand
  slice, value-versus-source check), the five questions, and the paper as its own example.
- Discussion: what a verified slice establishes and does not; the limits (inside a run, tool
  reads, blind spots, size and cost, reviewers sharing the model, development material); the
  manuscript as a graph of checkable claims, stated as a proposal.
- Abstract and highlights rebuilt from the claims that hold; every value is labelled
  development, the missed bytes and % targets are stated, E4 is "designed, not yet frozen,
  results pending".
- Scope sentence: "every number this study produced is a registered claim"; numbers quoted
  from the literature in the Introduction are citations, not claims.

## Uncertain — needs researcher

Each item below was resolved with the most conservative wording and is recorded here instead
of being decided silently.

1. **Title.** Plan §2.1 option 2 was chosen because it names Clew and the claim → minimal graph
   thesis without a claim of correctness. Options 1 and 3 remain open.
   *Reverted by the researcher*: the title is the one built before PR #281 ("SciTeX:
   reproducible research automation with Clew verification", `00_shared/title.tex` restored
   verbatim from bbf5489). No running or short title is defined.
2. **Supplementary scope.** The whole former supplementary (EXP-01/02 tamper and overhead data,
   FigRecipe, I/O formats, L1–L3 levels, round-trip I/O, prompts) is out of the build because
   none of it tests E1–E5. If any of it should return, its numbers need producers; the
   round-trip section must be rewritten from `data/exp_round_trip_io/summary.json` (27
   both-direction formats, 20 tested, 19 passed, 1 error, 7 skipped; the producing run exited 1),
   not from the old "Nineteen of the 20 … remaining 8" sentence.
3. **Claims no longer cited** (`tamper_*`, `grouper_*`, `n_format_exts` … `n_linter_*`,
   `n_session_*`, `n_roundtrip_*`, `n_verification_levels`, `n_mcp_tools`, `cohort_*`,
   `corebench_*`, `bixbench_*`, `bix6_*`, `cohorta_inter_*`, `refs_*`, `crossref_n_records`)
   stay in `claims.json` for now. Retiring them is plan step "Retire" and changes the registrar's
   specs; it is left for a separate PR.
   *Resolved in the claim-retirement PR*: all 65 claims that no built `\vclaim` cites
   (manuscript or supplementary) are retired. The records are in
   `docs/dev-runs/2026-11-25-retired-claims.json`, and the evidence files are kept. The claims
   were retired through writer (`register_claims.py --retire-undeclared`, clew
   `supersede_claim`), after their 13 legacy specs and 19 uncited E-series claim specs were
   removed. 74 claims remain, all cited.
4. **"Not supported" for warning outcomes.** §3.4 counts `NO_LINEAGE` and `VALUE_UNCHECKED`
   (warnings under the default `clew verify`) as "not supported". E3 scores them as the correct
   state for a reached claim, so the wording follows E3; a reader might expect "not supported" to
   mean "fails the default check".
5. **Running-example locator.** The registrar mints claims from the evidence file and its hash,
   without a row/column locator, so §2 says a claim *can* name the location rather than that
   `e3_reached_correct` does. Registering it with a locator belongs to step 4.
   *Resolved in PR 4* (row/column locator into `e3_claim_states.csv`).
6. **E5 per-input cost.** The dev-run record derived 1.9 ms (small) and 3.6 ms (1 MiB) by hand
   from four medians. The producer fits all runs (least squares, stratified bootstrap) and gets
   4.2 ms (interval −1.7 to 12.1 ms) and 4.3 ms (2.7 to 6.0 ms). The text reports the fit and
   says the small-input cost cannot be told apart from zero in these runs. Which estimator is
   primary must be fixed before the freeze.
7. **E2 size medians include the infeasible claims** (63 claims pooled at level 1), as the
   instrument's `minimality-table` does. Whether infeasible claims belong in the size median is
   not settled.
8. **Manipulation-check rule.** The run records hold only the parts of the check; the no-harm
   producer codes the rule (code under `scripts/`, a successful session run, `stx.io` used,
   capture active) and gives A3 12/12, A0 0/12. It does not include `clew verify --strict`.
   The rule should be frozen with the protocol.
9. **E5 verification material.** The dev-run record says 9 agent projects; the data hold 10
   (23 projects and 43 claims with the probes). The reported range is unaffected.
10. **E1 statistic.** The instrument reports mean ± s.d. over scripts; the plan named a median.
    The text reports mean ± s.d. as measured.
11. **E3 "correct state"** includes the 16 claims reported `VALUE_UNCHECKED` (no locator),
    as the instrument scores them; see item 4.
12. **No-harm wording.** The text gives the two counts and the number of differing projects and
    does not say "no harm"; whether to say so is a researcher call.
13. **Whole-paper `clew verify --strict`** does not pass: the uncited legacy claims of item 3 give
    `SOURCE_MISSING` (15) and `NO_LINEAGE`, so the paper-level outcome is `SOURCE_MISSING`. Box 1
    therefore names the outcome of the running-example claim's own entry. Retiring the legacy
    claims would let the box state the paper-level outcome.
    *After the retirement* (74 claims): every claim's source is present and its hash matches, and
    no value disagrees (63 value matches, 11 ambiguous without a locator). Still all 74 are
    `NO_LINEAGE` (exit 13): the producing sessions the claims name (e3 `…17h34m30s_0max`,
    Fig. 1 `…17h59m21s_TfED`, e5 `…17h26m21s_qPWR`) have no run records in the private store
    (`get_file_hashes` returns 0 files), and no run in it wrote any evidence file at this
    checkout's paths (`find_session_by_file` is empty; runs are keyed by absolute path). The
    producers' lineage was recorded somewhere else. Re-running the `scripts/paper/summarise_*`
    producers under `@stx.session` against the private store, then re-registering, is the way to
    earn `OK`. Verify was not weakened.
    *Resolved in the lineage PR* (`make paper-evidence`, `make verify-paper`). The five producers
    and the Fig. 1 plot were re-run against the private store, and every claim was re-registered.
    Every claim now has a locator: a JSON pointer, or one pointer per count of an `n/N`. The
    producers write the ms / KiB / MiB / percent values that the text states. Whole-paper
    `clew verify --strict` reports 74/74 `OK`, and every value is checked at its location (none
    by search).
    Fig. 1's slice now counts 7 configuration files, not 4, because the session loads every
    `config/*.yaml` and three were added after the first run. Its claims and the figure follow.
    Box 1 states the prerequisite for a fresh checkout (`make paper-evidence`). clew scopes its
    record by `.scitex/clew/project-id`, which is not committed, and keys files by absolute path.
14. **Evidence bundle unsigned.** The committed `.scitex/clew/evidence-bundle.json` carries no
    signature, since the key policy is not decided; Box 1 says so.
15. **Fig. 1 sizes.** The composed figure is narrower than the 2-column width (panel A trimmed to
    its boxes); it is placed at its rendered size, never rescaled.
    *Resolved in the Fig. 1 font-size PR*: the writer includes every figure at
    `width=0.9\textwidth` (= 351 pt = 123.36 mm in this elsarticle preprint template), so the
    170.6 mm figure was shrunk to 72 % and its 6–7 pt text printed at 4.3–5.1 pt. The figure is
    now composed at exactly 123.36 mm (`config/FIG1.yaml` `FIGURE_WIDTH_MM`; panel A above
    panel B), the producer fails on any other width, and the compiled PDF places it at scale
    1.0001: the smallest text prints at 6.0 pt (tick labels 7 pt, box titles 7 pt).
16. **Headline selection.** The abstract and highlights carry E1 mean recall/precision, E2
    sufficiency/minimality/bytes, E3 reached-correct and E5 fixed cost. Choosing which claims
    are headlines (and leaving out the per-copy E3 detection and the per-input cost) is an
    editorial judgement for the researcher.
17. **Title / framing of the Introduction's opening.** Paragraphs 1–4b (falsifiability,
    replication crisis, prior tools) were kept from the previous version; they frame the paper
    as a reproducibility paper before narrowing to claim verification.

