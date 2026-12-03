# Cohort A — CORE-Bench

## 1. Identity

CORE-Bench (Computational Reproducibility Evaluation Benchmark) is referred to as Cohort A in this paper. The driver lives at https://github.com/siegelz/core-bench and capsule tarballs are fetched on demand from `https://corebench.cs.princeton.edu/capsules/<id>.tar.gz`. The driver repo is MIT-licensed (`LICENSE`, "Copyright (c) 2024 Zachary Siegel"); per-capsule licenses are inherited from the upstream CodeOcean publications (each capsule carries its own `data/LICENSE` — the inspected `capsule-7038571` carries the upstream paper's license). The maintainers now recommend the HAL harness (https://github.com/princeton-pli/hal-harness); the driver repo's README states it is "no longer actively maintained".

The benchmark was released in 2024 by Siegel et al., "CORE-Bench: Fostering the Credibility of Published Research Through a Computational Reproducibility Agent Benchmark" (arXiv:2409.11363). The capsule selection scraped CodeOcean and screened 5,090 candidate capsules down to the 90 used in the benchmark (see `benchmark_utils/capsules.csv`).

## 2. Scale

Verified 2026-05-02 from `benchmark/dataset/core_train.json` and `core_test.json`: the cohort contains 90 capsules split 45 train / 45 test. Each capsule yields 3 task variants (one per difficulty tier — `codeocean_easy`, `codeocean_medium`, `codeocean_hard`, defined in `benchmark/benchmark_prompts.json`), giving 270 tasks total. Across train and test combined the runtime split is 49 Python and 41 R (train: 27 Python, 18 R; test: 22 Python, 23 R). The field breakdown is Computer Science 37, Social Sciences 28, Medical Sciences 25.

A capsule is one published paper's CodeOcean container. Top-level directories are `code/`, `data/`, `results/`, `metadata/` (`metadata.yml` with paper title/authors/abstract), and `environment/` (`Dockerfile` plus `postInstall`), alongside `REPRODUCING.md`. Each capsule carries 3 ground-truth answers per question — 3 reruns of the canonical pipeline — which feed a 95% prediction-interval evaluator (see `benchmark/evaluations.py:eval_result_json`).

Capsule sizes vary widely. The inspected `capsule-7038571` (Python, CS, "K-Core Temporal GCN") downloads as a 38 MB tarball that expands to 60 MB: `data/` 2 MB, `code/` 596 KB, `results/` 57 MB (precomputed reference outputs), `metadata/` 8 KB, `environment/` 12 KB, with 35 `.py` files and 2 Dockerfiles. Other capsules carry pretrained weights or large datasets and reach hundreds of MB.

**Capsules ARE pre-cached — do not treat them as re-fetchable on demand.** Corrected 2026-07-28 (card `docs-corpus-path-drift`); the previous text claimed capsules "are not pre-cached … and can be deleted between runs", which was false and was once repeated as the safety premise for authorizing a deletion. The full 90-capsule set is staged once by `scripts/dataset/stage_corebench_full.sh` and then reused; see [§7 On-disk corpus](#7-on-disk-corpus-where-the-capsules-actually-live) for the paths and the deletion caveat.

## 3. Task Design

The agent receives a capsule mounted as `environment/capsule-XXXXXXX/` next to a `task.txt` containing the prompt and questions. It must reproduce numerical or categorical outputs, then write answers to `environment/report.json` keyed by question text. A sample question from `capsule-7038571` (easy) reads *"Report the average AUC score of Had using the CTGCN-C method on the UCI dataset."* with a numeric expected answer (e.g., 0.9376). The output format is a JSON file `report.json` mapping question-string keys to answer values (numeric, string, or list).

The three difficulty tiers differ only in scaffolding. `codeocean_easy` gives the agent the `task_prompt` plus the precomputed `results/` directory, so the agent only needs to read result files. `codeocean_medium` requires the agent to run the existing pipeline against the capsule's data. `codeocean_hard` provides minimal scaffolding — the agent must build the Docker environment, install dependencies, run the pipeline, and read the output.

Each capsule ships its own `environment/Dockerfile` (e.g., `capsule-7038571` uses `registry.codeocean.com/codeocean/miniconda3:4.7.10-cuda10.1-cudnn7-ubuntu18.04` and pip-installs matplotlib/numpy/pandas/scipy/sklearn). The hard tier requires Docker-in-Docker; the harness runs containers with `--privileged`.

## 4. Ground-Truth Methodology

Verified from `benchmark/evaluations.py`. The source of truth is the numerical or categorical values from the original paper, re-derived by running the canonical capsule code 3 times (3 entries per `results` field in the dataset JSON).

Verification is mode-dependent. Numeric answers must lie inside the 95% prediction interval computed from the 3 reference runs (`mean ± t_{0.975, n-1} × σ × √(1+1/n)`), tolerating documented stochastic drift. String answers are compared case-insensitive (`str(reported).lower() == str(gt).lower()`). List answers require direct equality. Vision questions (keys containing `'fig'`) are scored separately via `correct_vision_answers`; the harness can optionally invoke a GPT-4o evaluator (`llm_summary` mode in `score_results`) to grade the agent's progress log, not the answer itself.

Subjective interpretation is excluded, as is non-deterministic-without-seeding code, which is filtered during the `capsules.csv` curation pass via the `Inconsistent Results?` column. There is no capsule-level solvability stratification; difficulty reflects scaffolding amount, not human difficulty. Curation filters were `Useful README?`, `Time < 45m?`, `Quantitative results corresponding to paper?`, and `Inconsistent Results?` — see `benchmark_utils/capsules.csv`.

## 5. Reproducibility Properties

Determinism is high by construction: the 3-run prediction-interval grader explicitly accommodates the residual stochasticity that survives the curation filter. The brittleness profile is captured numerically as the prediction-interval width per capsule, but is not aggregated as a benchmark-level statistic; single-shot accuracy remains the headline metric. The pre-existing artifact chain — original GitHub repo, paper, and the frozen CodeOcean capsule tarball — forms a three-layer provenance trail; CORE-Bench treats the capsule as ground truth and the paper as second-order context.

## 6. Fit to SciTeX-Clew

This cohort tests end-to-end Python-script migration: take a real, already-reproducible research repo and re-execute it inside a Clew-instrumented session, producing hash-pinned claims for each numerical answer. These capsules are the *easiest* case (already reproducible by curation); if Clew cannot add value here it has no chance on truly broken papers. Conversely, demonstrating that Clew adds post-hoc verifiability — the paper's number equals our claim's hash — on top of "reproducible by construction" makes the verification-vs-reproduction distinction concrete.

CORE-Bench grades final-answer match against a 3-run prediction interval. Clew adds a per-cell hash chain so any later inspector can verify the trajectory, tamper detection across the artifact DAG, and `\vclaim`-pinned manuscript links so the paper itself can name the verified value. The failure modes our methodology should surface are capsules that pass CORE-Bench (final answer in the prediction interval) but whose intermediate outputs differ run-to-run beyond the interval — visible as drifting Clew hashes despite stable headline numbers.

## 7. On-disk corpus (where the capsules actually live)

Verified by direct listing on `operator-laptop`, 2026-07-28. Anchored at `$HOME` (the anchor `local_one_capsule_tui.sh` and the emitted `spec.yaml` volume binds use):

```
$HOME/.scitex/dataset/ai-for-science/corebench/
├── raw/                     # operator-private; NEVER bound into a solver container
│   ├── capsules/            # 90 upstream tarballs, capsule-<native-id>.tar.gz
│   ├── core_test.json       # decrypted test oracle
│   └── dataset/             # core_train.json + core_test.json.gpg
├── for_solver/              # leak-stripped copies — this is what /capsule binds to
│   ├── capsule-001/ … capsule-090/    # each: input/, task.jsonl,
│   │                                  # submission.schema.json,
│   │                                  # submission.example.json, README.md
│   └── index.jsonl          # 90 lines; friendly_id <-> native_id <-> task_ids
└── eval/                    # ground truth for scoring; NEVER bound in
```

**The path suffix `.scitex/dataset/ai-for-science/corebench/for_solver` has a single source of truth**: `COHORTS["A"].capsule_root_rel` in `scripts/cohorts/_shared/spec/_config.py`. The prose above and the launcher's hardcoded copy are held to it by `tests/scripts/cohorts/dataset/test_corpus_path_ssot.py`. Change `_config.py` first; the test will tell you what else to update.

**Two id namespaces, mapped by `index.jsonl`.** `for_solver/` uses sequential `friendly_id`s (`capsule-001` … `capsule-090`) — these are what agent specs pin via `metadata.labels.capsule`. `raw/capsules/` keeps upstream `native_id`s (`capsule-0201225` …). Each `index.jsonl` line carries `{benchmark, dir, friendly_id, native_id, task_ids}`, so `capsule-001` ↔ `capsule-0201225`. Do not assume the two directories use the same names.

**Deletion caveat.** `raw/` and `for_solver/` are regenerable in principle (`scripts/dataset/stage_corebench_full.sh` re-downloads all 90 tarballs from princeton.edu and re-standardizes), but regeneration is a multi-hour compute-node job that depends on upstream availability. Treat the staged corpus as expensive-to-replace, not as scratch.

## 8. Status (this paper)

The inventory file is `data/cohort_a_inventory/inventory.json` (90 capsules, 270 tasks, language and field breakdown verified). Smoke PASSED on Spartan bm198 inside `clew.sif` (job 24567628, 2026-05-03) using `capsule-7038571__easy` (CTGCN-C, Python, Computer Science); the run went end-to-end through `@stx.session` with the train-only fallback engaged (CORE-Bench encrypts `core_test.json` as `.gpg` with password `reproducibility` to prevent benchmark cheating, which the smoke tolerates).

The methodology run is not yet started; smoke only stages metadata and prints a migration plan. Full re-execution of `capsule-7038571` requires fetching its 38 MB tarball from princeton.edu, building its Docker image inside the SIF, and adapting its entrypoint to `@stx.session`. There are no functional blockers, only the planned next step.

## 9. Open Questions

1. Should the paper run one capsule end-to-end (deep) or N capsules at smoke level (broad)? The current proposal is one deep run for this cohort plus smoke for the rest.
2. Capsule-level licenses vary (each `data/LICENSE` is the upstream paper's), so any code redistributed alongside the paper should come from capsules with permissive licenses (MIT/BSD/Apache).
3. The maintainers recommend the HAL harness over this driver going forward; for our methodology run the choice of harness should not affect Clew instrumentation surface, since both are external to the capsule's container.
