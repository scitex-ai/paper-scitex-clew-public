# ADR-0014: Scitex-arm grounding idiom + workdir-example as its teaching vehicle

- **Status**: **Accepted** (2026-07-06) — implemented + verified
- **Related PRs**: #182 (modernized workdir-example), #148/648d016 (original stage)
- **Related ADRs**: [0011](0011-claude-model-default-haiku.md) (model default)
- **Related cards**: `clew-workdir-example`, `harden-harness-one-capsule-abc`,
  `clew-source-content-verification`
- **Verified against**: scitex 2.30.5, scitex-clew 0.2.22, figrecipe 0.29.9

## Context

The scitex arm's whole thesis is that a submitted answer must
**back-propagate through a Clew DAG to a source the agent actually
produced** — otherwise it is a guess, indistinguishable from copying a
number out of the capsule's published README. Two independent runs
exposed that this is *not* something a solver reliably does from prose
instruction alone:

- **Haiku (local, capsule-001)**: produced correct metrics (24/24) but
  registered claims in a **separate, undecorated** `02_register_claims.py`
  that read the metrics back with raw `open()`. Result: `source_session=
  None`, `source_verified=None` → **NO_LINEAGE**. The strict gate
  correctly blocked it; the solver never converged on a fix.
- **Sonnet (local + Spartan, capsule-001)**: folded compute + `stx.io.save`
  + `add_claim` into **one `@stx.session` main** and passed
  `clew verify --strict` (1/1, real lineage), 24/24.

The mission prompt already contained the exact recipe verbatim. The gap
was **not** prompt firmness (my first hypothesis, retracted) — it was the
absence of a **worked, runnable example** the solver could pattern-match
against, plus weak tool-side feedback. The operator's framing: *give the
solver an example project in our research-project shape, don't rely on it
inferring the idiom.*

The original staged example (648d016) predated the current idiom: flat
`scripts/01_analysis.py`, raw `open()`/`write_text` for the source file —
i.e. it modeled the **exact NO_LINEAGE bug**.

## Decision

**1. Ship a minimal, runnable `workdir-example` in the canonical
research-project shape as the scitex-arm's teaching vehicle** (PR #182,
[the clew translation-template](../../scripts/harness/to_home/workdir-example/)):

```
workdir-example/
├── Makefile                       # solve / tutorial, clean-DAG, no SHELL:=bash
├── config/PARAMS.yaml             # magic numbers → CONFIG.<KEY>
├── input/predictions.csv          # tiny raw input
├── scripts/agent/
│   ├── 01_compute_and_claim.py    # @stx.session; load→compute→io.save→
│   │                              #   add_claim(source=computed)→verify→
│   │                              #   compose answers.json from verified only
│   └── 02_make_figure.py          # io.save(fig); figrecipe mm-sizing +
│                                  #   ax.stx_conf_mat + set_xyt (never savefig)
└── tests/scripts/agent/           # 3 e2e tests (make solve, grounded, gate)
```

**2. The two lineage rules are load-bearing and stated as such** in the
example README:
   - Write the source with `stx.io.save`, **not** `open()`/`json.dump` —
     only scitex-io's save/load notify the session tracker.
   - Do compute + save + `add_claim` in **one** `@stx.session` main.

**3. Verify examples by RUNNING them, not by inspection.** PR #182 was
gated on `make solve` exit 0 + `clew verify --strict` 1/1 + 3 green e2e
tests. This caught two skill/linter-vs-installed-runtime mismatches that
inspection missed (`stx.io.load('.csv')` returns a **DataFrame**, not
list-of-dicts; `ax.stx_bar` does not exist in figrecipe 0.29.9 — used
`ax.stx_conf_mat`). Both are filed as upstream skill/linter fixes.

## Generalization — does it work for other capsules?

**Yes — the example is a domain-agnostic teaching vehicle, and the survey
below confirms the workload it targets is the common case.**

The example teaches the *idiom* (session → tracked I/O → grounded claim →
compose-from-verified → figure-as-data), not any capsule's domain. Every
capsule applies the same idiom to its own `input/` and its own compute;
only stage-1's *extraction* differs (the scitexification playbook's four
phases: read / notebook / repro-doc / infer).

Survey of all 90 cohort-A CoreBench capsules (2026-07-06):

| Signal | Count | Implication for the idiom |
|---|---|---|
| R-language base image | 41 / 90 (46%) | classical stats/analysis — the example's `load→compute→save→claim` maps directly |
| GPU-tagged base image | 18 / 90 | inherited CodeOcean cuda images… |
| …with explicit GPU/cuda **code** calls | **0 / 90** | …but no capsule actually uses a GPU |
| TensorFlow / PyTorch base | 3 / 1 | small DL — heavier stage-1 compute, same grounding idiom |

The idiom generalizes cleanly: the dominant workload is
CPU-classical/R + a few small DL models. What varies per capsule is the
compute in stage 1 and **which source files must be signed** (see the
open per-capsule gap below), not the grounding mechanics.

Cohorts B (bixbench) and C (biomysterybench) are different domains
(bioinformatics / bio-mystery) — the idiom still applies (it is
domain-agnostic), but their capsule-set GPU/framework profile is surveyed
separately before their waves.

## Consequences

- A solver that reads the `workdir-example` first has a correct,
  runnable reference for the grounding idiom — the reactive
  "hit-the-gate-then-fix" loop (which did not converge for Haiku) is
  replaced by proactive pattern-matching.
- **CPU, not GPU, is the right Spartan allocation for cohort A** (0/90
  capsules use a GPU code path; the GPU queue is heavily contended). A
  64-core CPU node is optimal; capsule-001's TF-LSTM ran in ~12 min on
  CPU.

## Open follow-ups

1. **Wire the example into the capsule spec's `workdir-example` bind.**
   Spartan runs currently log `WARN: scitex arm but workdir-example not
   found` — the bind is not yet pointed at the shipped tree. (card
   `clew-workdir-example`.)
2. **Per-capsule source signing must include the model/weights, not just
   data.** The capsule-001 signed set had 339 anchors (282 ECG data
   files) but **`model.h5` was absent** — answers ground via the ECG
   inputs, not the trained weights, so a swapped model still passes.
   Belongs in the scitex-dataset allow-list emitter. (card
   `clew-source-content-verification` / `sign-sources-emitter`.)
3. **Tool-side NO_LINEAGE hint**: `clew.add_claim` should warn when
   `source_file` has no owning `@stx.session` (the feedback-loop doctrine
   — steer the solver via the tool, not only the prompt).
