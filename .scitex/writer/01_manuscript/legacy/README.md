# Legacy manuscript sources (not built)

Moved here on 2026-11-25 by the manuscript rewrite
(`docs/manuscript-revision-plan.md`, execution step "Skeleton"). Nothing in
this directory is `\input` by `01_manuscript/base.tex`.

- `contents/*_pre-2026-11-25.tex`: the built sections before the rewrite
  (ecosystem / tamper-detection / cohort-A framing).
- `contents/methods_infra_hardening_draft.tex`, `contents/results_cohort_a_draft.tex`:
  unregistered drafts that used to enter the build through nested `\input`.
  Their numbers were hand-typed (e.g. 44 capsules called 96.7 %, while
  44/49 = 89.8 %); they are not used by the rewritten paper.
- `contents/{bigger_picture,interactive_verification,section_6_discussion,star_methods,title}.tex`:
  files that were already outside the build.
- `contents/figures/`, `contents/tables/`: the former main-text figure and table
  captions (no media existed; `01_clew_dag` showed a hypothetical break).
