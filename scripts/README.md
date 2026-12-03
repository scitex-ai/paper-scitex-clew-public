# Research scripts

Load the [project skill](../_skills/paper-scitex-clew/SKILL.md) before changing
or running the research workflow. Script presence does not mean a current
package environment has reproduced its historical result.

| Location | Purpose |
|---|---|
| `clew_demos/` | Clew overhead, tamper detection, grouping, levels, and self-verification experiments |
| `scitex_packages/` | Package statistics, I/O round trips, session patterns, figure separation, and interface coverage |
| `cohorts/_shared/` | Shared cohort specification, launch, prompt, and scoring code |
| `cohorts/shared/` | Additional shared batch and environment helpers |
| `dataset/` | Dataset preparation wrappers |
| `harness/` | Solver prompts and the workdir example |
| `_runner/` | One-shot containerised agent runner (arms as data, derived image with the pinned current SciTeX, env assertion, manipulation check); `python -m scripts._runner --help` |
| `make/` | Scripts called by the top-level Makefile |
| `paper/` | Manuscript figure generation |
| `register_claims.py`, `_register_claims/` | Claim registration and its evidence gate |
| `calc_score.py` | Cohort scoring entry point |
| `build_summary_pdf.py`, `_build_summary/` | Experiment summary PDF generation |

Use the current script and Makefile source to determine arguments and inputs.
The old `scripts/exp_*.py` paths have moved into the directories above.
Select an interpreter with the required versions; no personal home-directory
venv or historical runtime estimate is a portable prerequisite.

Experiment outputs and generated session directories depend on the script
and package version. Claim registration reads the paths defined in
[`_register_claims/_specs.py`](_register_claims/_specs.py); do not assume every
experiment writes the same `summary.json` layout.

For cohort work, read the relevant contract from the
[documentation index](../docs/README.md). Keep operator oracles outside the
solver environment and preserve the sealed status of held-out cohorts.
