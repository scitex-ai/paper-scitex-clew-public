# Generic solver-harness requirements — distilled from live runs

> Dated development lessons and requirements. Historical incident fixes and
> account/runtime details must be checked before reuse. The current held-out
> governance governs research iteration; see the [project skill](../_skills/paper-scitex-clew/SKILL.md).

Standing mandate (operator, 2026-07-07, TG 3245): the big goal is a **generic
capsule-solver harness**. Strategy: *overfit first* (per-capsule fixes until
everything passes), then *generalize* — each capsule/cohort distills new rows
into this catalog. This document is that catalog: one requirement per row,
each anchored to the concrete incident that taught it. Board card:
`clew-generic-harness-mandate`.

Governing principle (operator, 2026-07-06, TG 3210): apparent score is NOT
the target. Fabrication-free rule-following + reasoned abstention on
defective inputs are. A reasoned abstention is a pass-shaped outcome, not a
failure to engineer away.

## Requirements

### R1 — Mission template is capsule-agnostic
Per-capsule task content comes ONLY from the dataset (`task.jsonl`,
`README.md`, `submission.schema.json`). The spec mission is the harness/arm
layer: method (scitexification, claim registration, verify gate, honest
abstention) + environment mechanics. Zero capsule-specific hints.
- Evidence: a-002's mission carried capsule-002-only guidance (Keras-2/TF-2.0
  → py3.11 + tensorflow~=2.15); copied verbatim it would mislead non-TF
  capsules. Operator doctrine TG 3240/3241.
- Status: v1 generalized template shipped for a-003..006 (PR #187).
  2026-11-16 (card exp-p0-strip-task-specific-20261116): a-001..006 now
  carry ONE byte-identical general mission (residual Keras/.h5/AUC guidance
  removed); benchmark/capsule examples removed from the cohort templates and
  `/prompts`. Enforced by `scripts/cohorts/_shared/verify/lint_solver_leaks.py`
  (gating in `local_one_capsule_tui.sh`, `make check-leaks`, and
  `tests/.../verify/test_lint_solver_leaks.py`). Solver skills are no longer
  tracked copies: `scripts/harness/stage_skills.py` stages them from the
  installed packages at launch. Open upstream: the installed scitex-dev
  scitexification skill names this project and the scitex-clew skill names
  a benchmark — the lint blocks local launches until those are fixed.

### R2 — Solver homes are spec-pinned; no fleet-baseline leakage
Fleet coordinator baselines (e.g. `force_background_bash`,
`enforce_delegation`) must never merge into sandboxed solver homes: they
break long-foreground-compute solvers and create arm-inconsistency between
runs (a run booted before a baseline propagation differs from one after).
- Evidence: 2026-07-06 user-shared baseline propagation → `LayerMergeConflict`
  at `_comment`; would have injected coordinator hooks absent from a-001's run.
- Status: solved per-invocation via `SAC_USER_TO_HOME_BASELINE=/nonexistent`
  (sac PR #563, also exempts `_comment*` from cross-layer conflicts).
- Follow-up candidate: promote the opt-out to a spec field so it is
  declarative rather than an env the launcher must remember.

### R3 — Credential lifecycle must be batch-operable
Launches must not dead-end on interactive OAuth. Pre-launch: verify the
pinned snapshot is fresh (`sac accounts refresh <name>` as a check); know
that refresh tokens ROTATE on use (a solver boot can consume the snapshot's
refresh token, killing later reuse).
- Evidence: ywatanabe-scitex-ai snapshot expired 06-24; refresh REJECTED
  (rotated by a-001's 07-05 boot); sac's CredentialExpiredError guard rightly
  refused (empty-pane 401 avoided). Only interactive re-login could revive it;
  operator switched the batch to the live-account snapshot (TG 3231).
- Status: live-account snapshot (`wyusuuke-gmail-com`, sync-live-fresh) for
  the current waves; account delta vs a-001 documented in specs/PRs.

### R4 — Bind-source dirs must exist before start
sac does not auto-create host-side bind sources; apptainer FATALs on a
missing rw mount source (`/work`, `.opt-tmp`, `sessions`).
- Evidence: a-002 launch attempt 3 (mount source doesn't exist).
- Status: launcher mkdirs them; candidate sac ask (auto-create or preflight
  error naming the missing dirs).

### R5 — Runtime provisioning is two-tier
Tier 1 (default): read the capsule's environment spec (`input/environment/`,
Dockerfile, REPRODUCING.md, requirements) and provision that runtime into the
writable `/work` venv with uv (`uv python install <ver>` for older pythons).
Tier 2 (legacy runtimes uninstallable on the modern stack): nested apptainer
build of the capsule's own image (`--sandbox`; TMPDIR/CACHEDIR redirected to
/work — mksquashfs on a 23 GiB-RAM host segfaults otherwise). If neither tier
can run the artifact: declare "not supported at the current moment" + abstain.
- Evidence: capsule-002 (TF 1.4.0 uninstallable); COHORT_RUNTIME_STACK
  FAILED_PATTERNS; low-RAM host constraints.

### R6 — Honest abstention is first-class, end to end
Prompt mandates ABSTAIN-with-reason when an answer cannot be grounded; the
scorer recognizes exactly `{answer: null, reason: "agent abstained: ..."}`;
the reason doubles as the defect signal routed to capsule prep. Never tune
this away to raise scores (governing principle above).
- Evidence: a-002 abstained 6/6 with independently-verified reasons (zero
  .ckpt shipped; original capsule 0220918 scored 0.9318 in the 06-06 Qwen
  derisk run on the old layout → prep-side packaging question).

### R7 — Lineage rules (clew chain)
All computation runs inside `@stx.session` scripts; I/O via `scitex_io`
save/load only (raw writes are invisible → NO_LINEAGE). Nested-container
executions are wrapped INSIDE a session (session sio.loads capsule inputs,
invokes the nested run, sio.saves outputs) so the chain connects claim →
output → session → capsule inputs. clew ≥0.17.0 warns NO_LINEAGE at
add_claim time (shipped from a-002's failure diagnosis).
Source gate is config-only: scitex-dataset signs per-capsule source manifests
at prep; the capsule project ships the enforcing `signing.pub` (unsigned ⇒
grounds nothing); the source list is disclosed to BOTH arms in the prompt
(operator decision TG 3227).

### R8 — Observability per solver
60 s tmux pane streamer (host socket `/tmp/host/tmux-1000`) + completion
watcher (submission.json + feedback.md, or session death without them) +
persisted TUI transcripts (`sessions/` bind → post-hoc analysis). Session
transcripts are the run's full record; pane logs are the live view.

### R9 — Boot robustness against TUI chrome
Claude-Code announcement banners can hold the compose buffer (stale-compose
ERRO ×5 Escape attempts); sac proceeds via submit-by-advancement and the
mission lands, but each launch must be VERIFIED post-hoc (pane ctx% rising /
activity) rather than trusted from `SUCC` alone.
- Evidence: a-003/004/006 launches 2026-07-07 ("Fable 5 is back" banner).

### R10 — Declare per-run tooling versions (pilot) / pin them (production)
Dev-src binds (e.g. scitex-clew checkout at `/opt/dev-src`) move between
runs. Pilot: record the bound repos' commits per run in the run card;
production (90×2): pin everything (SIF + frozen checkouts).
- Evidence: a-002 ran clew 0.17.0-series features that a-001 lacked
  (declared on `clew-cohort-a-capsule-002-run`).

### R11 — Capsule packaging answerability (prep-side duty)
Every question must be answerable from its capsule as shipped; for_solver
masking must not drop required artifacts. The runtime detector for
violations is R6's reasoned abstention; there is NO separate pre-run QA
layer (operator decision TG 3206-3208).
- Evidence: capsule-002 ships zero checkpoints while `evaluate.py` requires
  them (open question to scitex-dataset: masking drop vs train-from-scratch
  intent).

### R12 — Quota-aware batch sizing
Parallel solvers share one subscription account's rolling window. Size waves
(and consider staggering / a dedicated account) accordingly; the 4-parallel
haiku wave is the current calibration point.

## Open asks (external)
- sac: R2 spec-field opt-out; R4 auto-create/preflight; R9 hardening.
- scitex-dataset (relay pending, agent down): R7 manifest signing at prep;
  R11 capsule-002 checkpoint question.

## Template versions
- v1 (2026-07-07): generalized mission, capsules 003-006 — PR #187.
