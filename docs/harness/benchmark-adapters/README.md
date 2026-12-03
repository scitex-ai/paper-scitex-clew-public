# Benchmark adapters (operator / scorer documentation)

**Not solver-facing.** Nothing under `docs/` is mounted into, staged for, or
copied into a solver container, and `docs/` is outside the scan set of
`make check-leaks` (`scripts/cohorts/_shared/verify/lint_solver_leaks.py`).
These pages name benchmarks, tiers and scoring rules on purpose. Do **not**
copy them into `scripts/cohorts/_shared/prompts/`, `scripts/harness/to_home/`,
`scripts/cohorts/_shared/*.tmpl` or an agent spec — that would leak
task-specific material to the solver.

## Provenance

Recovered 2026-11-17 from scitex-dev's general skill catalogue, where they
lived as `src/scitex_dev/_skills/scientific/04_clew_02_*`, `04_clew_04_*` and
`04_clew_05_*` until scitex-dev commit `2bc40b3` ("make scitexification
project-agnostic; drop benchmark chapters", PR #1032, released in
scitex-dev 0.63.0). The content below is the last version before deletion
(`git show 2bc40b3^:<path>`), with obviously stale parts marked
**[STALE 2026-11-17]** and pointed at the current implementation. The
retired skill tags were `scitex-scientific-clew-translation-playbook` and
`scitex-scientific-clew-translation-notebook-delta`.

The general, project-agnostic method now lives in the scitex-dev
`scitexification` skill (`scientific/06_scitexification/`) plus
`scientific/04_clew_01_dag-as-map-and-evidence.md` and
`scientific/04_clew_03_translation-template.md`.

| Page | Former chapter | Content |
|---|---|---|
| [01_capsule-agent-prompt-contract.md](01_capsule-agent-prompt-contract.md) | `04_clew_02_translation-playbook` | Capsule agent inputs, oracle masking, easy/notebook/medium/hard tier dispatch, Spartan docker→apptainer, `eval_mode` scoring table, `DONE`/`BLOCKER:` stdout contract |
| [02_notebook-delta.md](02_notebook-delta.md) | `04_clew_04_translation-notebook-delta` + `04_clew_05_notebook-execution-and-scoring` | Notebook-cohort (BixBench) delta: kernel / determinism / cached-API pre-flight, one claim per question, `answers.json` schema, nbconvert with 60-min cap, `str`/`range`/`llm` verifier scoring |

## Current reality (where the live contract is)

| Concern | Authoritative now |
|---|---|
| Agent runner | `scripts/_runner/` (one-shot Hermes agent in apptainer; `python -m scripts._runner --help`) |
| Solver-facing harness contract | `scripts/cohorts/_shared/prompts/CLEW_EVAL_ADAPTER.md` |
| Submission schema | [`docs/CLAIMS_CONTRACT.md`](../../CLAIMS_CONTRACT.md) and the "Submission contract" / "Self-check" sections of `CLEW_EVAL_ADAPTER.md` |
| Scoring | `scripts/cohorts/_shared/verify/` (`verify.py`, `_score_a.py`, `_score_b.py`, `_score_c.py`, `_sigfig.py`) |
| Leak lint | `make check-leaks` |
