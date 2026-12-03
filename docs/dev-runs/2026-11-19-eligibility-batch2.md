# Batch-2 eligibility re-derived by scitex-dataset (2026-11-19): DEVELOPMENT material

**Status: development material, not a result.** Batch 2's capsule eligibility was
screened by hand, as recorded in
[`2026-11-18-capsule-batch2.manifest.yaml`](2026-11-18-capsule-batch2.manifest.yaml).
That screening is now a config applied by scitex-dataset.

- **Criteria:** [`config/eligibility/`](../../config/eligibility/) holds one file per recorded rule set:
  - `batch2-v1-corebench.yaml`: rule v1
  - `batch2-v2-corebench.yaml`: amendment v2
  - `batch2-v3-corebench.yaml`: amendment v3 for CORE-Bench
  - `batch2-v3-bixbench.yaml`: amendment v3 for BixBench

  The rule ids keep the manifest's numbering.
- **Call:** `make screen-batch2`. It runs `scripts/dataset/screen_eligibility.sh`, which calls
  `scitex-dataset ai-for-science <bench> screen --config <file> --fetch --out <json>`.
- **Frozen results:** [`2026-11-19-eligibility-batch2/`](2026-11-19-eligibility-batch2/). Each file lists every
  unit with its verdict, its first failing rule with the fact values, every failing rule,
  and the facts with evidence lines. It also records the config hash and the sha256 of the
  manifests screened.
- **Tool:** scitex-dataset 0.14.0 (PyPI), in its own venv
  `/scratch/ywatanabe/paper-scitex-clew-data/.venv-dataset-0140`.
- **Data:** empty roots under `/scratch/ywatanabe/paper-scitex-clew-data/screen-batch2`, filled
  only by the package's own verified selective downloads:
  - the CORE-Bench oracle manifests plus the 17 capsules the walk reached
  - BixBench.jsonl at the pinned revision plus the 8 archives the walk reached

  No file was staged by hand. The roots were filled by a first run of the release
  candidate's source with `--fetch`. The frozen results come from the released 0.14.0,
  re-run on the same roots, so nothing more had to be fetched; every verdict was identical
  in both runs. As before, no reference value was read: the CORE-Bench manifests are read
  for question keys only, BixBench for question text only.

## Result: the recorded selection is reproduced

| config | recorded (manifest) | scitex-dataset screen |
|---|---|---|
| v1, CORE-Bench | 0 eligible; 5 screened, excluded by 8, 9, 9, 8, 7 | identical: same 5 candidates, same order, same rules |
| v2, CORE-Bench | capsule-0396930 only; 17 more excluded (v1 + carried + v2) | identical: 17 candidates; capsule-0220918 out by `6_size_cap` on metadata (1,892,342,752 B, not downloaded) |
| v3, CORE-Bench | capsule-9166182, capsule-5367566 (2 of 4); 0201225 → 8, 1854976 → 8, 3272782 → 7 | identical, same order; shortfall 2 |
| v3, BixBench | bix-10, bix-6; bix-4/11/28/34 → B9, bix-54/51 → B3 | identical, same walk order (bix-4, bix-10, bix-54, bix-51, bix-11, bix-28, bix-34, bix-6) |

The v3 selection is exactly the `final_ready_set`: p1 capsule-9166182, p2 capsule-5367566,
p3 bix-10, p4 bix-6. The batch-1 verdicts that amendment v2 carried over unscreened were
re-derived here, and they agree: 0238624 → 7, 5975162 → 8, 0940461 → 9, 3894632 → 8,
5286757 → 7. The v1 side notes agree too: capsule-6460826 → `2_not_batch1`, and
capsule-3269870 / capsule-6746514 → `4_text_answers`.
`tests/test_eligibility_configs.py` checks all of this against the manifest on every PR, so
it needs no data.

## Differences, each explained (no verdict changes)

1. **Near misses list one more rule.** The manifest's v2 `near_misses` says capsule-5367566
   and capsule-9166182 fail only `9_script_entry`. The screen lists
   `[9_script_entry, 10_multi_step]` for both. A notebook-only run executes one notebook,
   and the v1/v2 multi-step rule counts executed steps. The first failing rule, which is
   the verdict, is the same.
2. **Units after the target are not screened.** The manifest says bix-8 and bix-52 were
   "inspected in the same pass: both R kernel; not needed". The screen walks them at
   positions 9 and 10 after the target of 2 was met, so they are `not_screened`. Facts are
   read only up to the target.
3. **Code-cell counts are slightly lower.** The manifest gives 38 code cells for
   capsule-9166182, 34 for bix-10 and 23 for bix-6. The screen gives 36, 32 and 22 because
   it skips empty cells. All are far above the threshold of 3.
4. **Figure questions are screened by keyword only.** BixBench B4 was a keyword screen
   followed by a manual check. The package does the keyword screen only. It finds 0 hits
   for all 8 walked capsules, the same as the record. One other capsule (bix-37, 4
   questions) is excluded by B4 at the metadata stage. CORE-Bench uses the upstream `fig`
   key marker, as recorded.

## Interpretation questions for the operator (options, recommendation first)

- **R magics in Python notebooks.** bix-10 and bix-6 have a Python kernel, but a template
  cell runs `%load_ext rpy2.ipython` and shows a `%%R` example. The screen reports
  `magic_languages: [r]` for both. B3 as recorded (Python kernel, no `.R`/`.Rmd`) does not
  look at magics, so both stay eligible.
  - (a) Keep the recorded B3. *Recommended:* the R cells are template boilerplate, and both
    projects ran in batch 2.
  - (b) Add `{fact: magic_languages, none_of: [r]}` to B3. This is stricter and would
    exclude both.
- **CPU-only.** CORE-Bench rule 7 reads the environment only (`gpu_in_environment`), as
  recorded. BixBench B7 reads code (`gpu_in_code`). `gpu_required` (either) would change no
  batch-2 verdict. Recommendation: use `gpu_required` for new batches.
- **"At least 3 code cells after data loading"** is counted as non-empty code cells in the
  entry notebook. Cutting at the first data read is not implemented. Recommendation: keep
  the count; both selected notebooks are far above 3.
- **"Answer not leaked by README"** is deliberately not an eligibility fact, because it
  needs the reference values. It stays with `prepare` and `build_solver_project`: their
  guards redact or refuse, and a refused capsule is excluded, as in amendment v3's
  `masking_guard`. The alternative is an oracle-aware stage inside the package's screen.
  This is not recommended, because screening is meant to stay oracle-free.
- **1 GB** is taken as 10^9 bytes. No batch-2 capsule lies between 10^9 and 2^30 bytes.

## BioMysteryBench

The package's adapter supplies these facts:
- one question per problem
- a keyword screen for figure questions
- size from the preview's packed `data.zip`, or from `data/<id>.zip` for the full set
- `extra.human_solvable`

Problems ship raw data only, with no code, so the code facts come out empty and any
runnable-entry rule excludes all of them. That is correct: these are not reproduction
capsules. The full set is gated and has no selective download, so `--fetch` refuses it. It
must be staged after access is granted. Found here and filed separately:
`biomysterybench.standardize` only looks for `data/<id>.zip`, so it materializes no capsule
from the preview's packed `data.zip` (scitex-ai/scitex-dataset#124).

## What remains

- Decide the interpretation questions above before batch 3, and record the decision as a
  config change.
- Answer-leak exclusion stays at prepare / solver-project time (see above).
