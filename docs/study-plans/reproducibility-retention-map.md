# Reproducibility and retention map — Stage A preparation (PLANNED, unverified)

Status: **planned method**. No run, result, or verified claim is reported
here. Labels: `[planned]` intended, `[recorded]` historical context,
`[verified]` independently evidenced (none yet in this file).

## What is retained, always `[planned]`

- The experiment protocol and every assigned task/native/claim identifier,
  including the full denominator with all failures and statuses.
- Immutable source revisions, file digests and sizes, dependency
  locks or stable fetch locators, code changes, and the actual runtime
  identity (spec, environment, platform).
- Approved input artifact identity and its lawful canonical location.
  A URL or hash alone is insufficient if the bytes can disappear.
- Solver-visible prompts, skills, inputs, gate configuration, visible
  outputs, tool traces, retry boundaries, and provenance observer records.
- Requested **and** effective model settings, budgets, timing, and
  error/usage records — without secrets. Backend internals are not assumed
  available or reconstructible.
- Final submissions, the separate evaluator-side scorer identity and
  results, all task statuses, and reproducibility comparisons.
- Analysis code, RNG settings, versions, platform, scientific outputs,
  figures/tables, and export/render provenance.
- An artifact index linking each retained file to its digest, purpose,
  access class, reconstruction inputs, and restore result.

## Reclaimable scratch (narrow) `[planned]`

Only newly declared agent-owned disposable runtime scratch may eventually be
reclaimed — and only after its generating command, exact retained
inputs/code/environment/seed, and downstream use are indexed, **and** a
separate fresh restore verifies the required output bytes or a predeclared
scientific equivalence. Nondeterministic or unavailable-source intermediates
stay retained; they are never relabelled reproducible to free quota.
Every cleanup needs its own receipt: exact inventory, proof no
original/canonical/other-owner data is included, retained dependencies, and
no dangling downstream references. This preparation deletes nothing.

## Fixed analysis seed `[planned, proposed, not executed]`

Freeze stable per-dataset/task/replicate identifiers first, then derive
numeric workflow seeds by documented hash of master seed and task key. The
same task seed applies to matched treatment/control. Replicates testing
same-seed exactness reuse it; stochastic sensitivity trials are separate
predeclared units. Fix only actually used RNGs (language, numeric,
statistical, device where supported) without changing the intended
algorithm; record libraries, platform, and unsupported seed paths.

## Hosted-model settings `[planned]`

Use temperature-0 and a fixed model seed for feasibility comparison **only**
when the serving backend accepts and honors them, preserving visible
rejection or unknown-support evidence. If unsupported, keep the explicit
effective default/unknown and measure repeat variation instead. Never
silently drop an unsupported flag, infer support from a generic schema, or
change model/account. Seed fixation without paired repeat measurements is
not a determinism result.

## Minimal repeat qualification `[planned, gated]`

Starts only after runtime/scorer/data-isolation admission: one small blinded
pilot task at a time, same immutable inputs/prompt/model/effective
parameters/analysis seed, fresh isolated run identity per attempt. Freeze
repeat count and resource ceiling before the first output. Record byte
agreement, blinded score/claim/provenance agreement within tolerances,
timing/usage, residual variation, and stop reasons — including unsuccessful
repeats. Same-seed reproducibility within a condition is separate from
treatment-vs-control performance; identical mistakes are not correctness.

## Claim/source/path coverage map `[planned, structure only]`

The paper-reproducibility link list per claim: analysis source, input,
output, session and claim provenance; figure/table digests with links to
the exact evaluated runset; Writer/template/compiler/PDF qualification
state. A claim/path inventory defines **paper link coverage** — it does not
substitute the H1 eligible task-pair/runset denominator.

## Out of scope for this file

Solver runs, scorer jobs, dataset fetches, dependency installs, cleanup
actions, and any publication claim. Phase-2 execution needs frozen selected
inputs, an admitted scorer and budget, and an isolated source-verified
runtime with ledger and observers.
