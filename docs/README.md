# Documentation

Start with the [project skill](../_skills/paper-scitex-clew/SKILL.md).
Read the references needed for the task and verify operational instructions
against current code before using them.

## Workflow and contracts

| Reference | Use |
|---|---|
| [Repository overview](../README.md) | Purpose, layout, environment limitations, and manuscript build |
| [Script map](../scripts/README.md) | Current analysis and utility locations |
| [Living platform validation](../_skills/paper-scitex-clew/platform-validation.md) | Separate hosting, Writer, researcher workflow, provenance, privacy, and interface gates |
| [Claims contract](CLAIMS_CONTRACT.md) | Solver output schema and scoring conventions |
| [Cohort layout](COHORT_LAYOUT.md) | Dataset, solver, and operator boundary design |
| [Harness example](../scripts/harness/to_home/workdir-example/README.md) | Teaching example for the historical SciTeX solver workflow |

Claims-file schema validity, Clew provenance integrity, oracle scoring,
and scientific correctness are separate checks. A successfully built PDF
or registered claim does not prove that all these checks pass.

## History and proposals

- [Architecture decisions](adr/README.md) record decisions at their stated
  dates. An Accepted status alone does not certify the current implementation.
- [Runtime stack](COHORT_RUNTIME_STACK.md) records an older Spartan setup.
  Its package pins, host paths, and deployment assumptions need revalidation.
- [Solver separation design](SETUP_SOC.md) and
  [harness requirements](HARNESS_GENERIC_REQUIREMENTS.md) record research
  plans and lessons; they do not establish that all runs met those conditions.
- `design/` contains proposals; `study-plans/` contains planned experiments.
- `benchmark_datasets/` contains dated benchmark notes, not a current dataset
  inventory. Do not inspect held-out content as part of development iteration.
- [Related benchmarks](related-benchmarks.md) and [related venues](related-venues.md)
  are dated, sourced reference lists for the manuscript's related work and the
  post-freeze test plan. They are project-side only and never solver-facing.
- `old/` is historical material and is not an active setup guide.

## Maintaining guidance

Keep executable workflow knowledge in the project skill and its linked
references. Move reusable guidance to the owning package skill. Renew or
remove stale instructions instead of copying another command catalog.
Preserve dated research evidence, and distinguish it from current setup.
