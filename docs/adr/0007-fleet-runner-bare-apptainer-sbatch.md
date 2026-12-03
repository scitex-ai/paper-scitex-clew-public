# ADR-0007: Fleet runner — bare apptainer + sbatch wrapper (B2 design)

- **Status**: **Superseded** (2026-05-24) by the forthcoming SAC-from-SAC
  mechanism. The bare-apptainer + sbatch runner shipped by PR #48 has
  been removed from the tree per operator direction; this ADR is kept
  as the paper-trail entry for the design that was tried.
- **Related PRs**: #30 (original SAC-native attempt), #48 (RUNNER-V1, removed)
- **Superseded by**: pending — the new mechanism (operator pivot
  2026-05-24) spawns SAC capsules from SAC, with the parent SAC's
  SIF + lock files used as the per-capsule pinning source. ADR to be
  filed when that mechanism lands. See also: scitex-agent-container#194.
- **Supersedes**: the SAC-mediated launch path from #30 is functionally
  superseded; the SAC scaffold (`scripts/cohorts/_shared/sac/`) and
  the bare-apptainer runner are both removed in this commit's cleanup.

## Context

PR #30 built a SAC-native (scitex-agent-container v3) scaffold to launch
the cohort-A fleet. PR-FLEET-A-SMOKE (a follow-up validation pass)
revealed that PRs #30-#32 were authored against a SAC API that does not
exist in the installed `v0.18.0`:

- No `runtimes/_slurm_runtime.py` — only `_apptainer_runtime.py`.
- `spec.runtime: slurm`, top-level `spec.model`, `multiplexer`,
  `spec.slurm:` block, and `spec.hosts: <node>` are all v3-rejected.
- Inside the SAC SIF, `sbatch`, `squeue`, `module` are not on `$PATH`.

Two design paths emerged:

- **B1**: SAC nested inside a SLURM allocation (apptainer-inside-SLURM-
  inside-apptainer). Complex; debugging two layers of containers; SAC's
  v0.18 limitations propagate.
- **B2**: Bypass SAC entirely. `sbatch` from the bare host, then a
  thin wrapper that calls `apptainer exec` directly with the exact
  bind set the SAC scaffold previously assembled.

## Decision

Option **B2** is the runner. `scripts/cohorts/_shared/runner/` contains:

| File | Role |
|---|---|
| `prompt.tmpl` | cohort-agnostic agent prompt |
| `runner.sh` | inside-SIF entrypoint (calls `claude code`) |
| `sbatch_wrapper.sh` | bare-host: enforces mount discipline, then `apptainer exec` |
| `submit_all.sh` | bare-host: per-capsule `sbatch` driver |
| `generate_invocation.py` | stdlib dry-run / debug helper |
| `README.md` | usage |

Key properties:

- **Mount-clean by construction**: exactly five binds —
  `/capsule`, `/questions`, `/playbook/CLEW_EVAL_ADAPTER.md`,
  `/workdir`, `/root/.claude` (read-only OAuth bind for `claude code`
  auth).
- **The 4-bind mount-discipline guard** (`FORBIDDEN_HOST_SUBSTRINGS`)
  from the SAC scaffold is re-implemented in `sbatch_wrapper.sh`
  *before* any `apptainer exec` call. Mount discipline (ADR-0002)
  survives the SAC-to-bare-apptainer migration.
- **Per-capsule sbatch, not array job** — cleaner per-capsule retry
  semantics; no need to invent an array-index → capsule-id lookup table
  (capsule IDs are heterogeneous across cohorts).
- **Cross-cohort identical orchestration** — `submit_all.sh --cohort
  {A,B,C}` reads the same `cohort.yaml` schema from ADR-0001. The
  same sbatch wrapper handles all three.
- **OAuth bind**: `$HOME/.claude:/root/.claude:ro`. Override via
  `OAUTH_BIND` env at submit time if the SIF runs as non-root.
- **SAC scaffold marked Deprecated** (one-line banner in
  `_shared/sac/README.md`); not deleted yet — left as a paper trail
  until B2 is verified end-to-end.

## Cross-cohort generalization

This is paper-meaningful: one orchestration mechanism (`submit_all.sh`)
+ one wrapper (`sbatch_wrapper.sh`) + one prompt template
(`prompt.tmpl`) handles all 3 cohorts. The methodology section can
state "agents are launched via identical sbatch + apptainer
invocations; cohort-specific differences are confined to the
manifest's path declarations."

## Alternatives considered

- **B1 — SAC nested inside SLURM allocation**: rejected — apptainer
  inside apptainer; debugging surface; SAC's v0.18 SLURM gaps don't go
  away.
- **(A) Sequential foreground execution**: rejected — ~24 h per cohort
  serially; doesn't use the available bm043 parallelism.
- **(C) Separate-allocation array job**: rejected — out of scope on
  bm043 (single-node interactive allocation pattern); also re-introduces
  the array-index → capsule-id problem.
- **Fix SAC v0.18 upstream**: rejected for this PR — too long a tail
  for the upcoming fleet kick; B2 is local and bounded.

## Consequences

**Positive.**

- Simpler than B1 (nested SAC-inside-SLURM).
- More idiomatic HPC workflow: standard `sbatch` + `apptainer`, no
  SAC-specific knowledge required to operate.
- Same mount-discipline guarantee as the SAC scaffold, re-implemented
  in the bare wrapper.

**Negative.**

- The SAC scaffold investment from #30-#32 is functionally retired
  (kept as Deprecated for trail). About one week of work mainly serves
  as design documentation.
- Two parallel codepaths exist transiently (`_shared/sac/` and
  `_shared/runner/`) until the SAC dir is deleted in a follow-up.

## Notes

- Operator prerequisite recorded: `claude login` to refresh OAuth so
  the `/root/.claude` bind works at submit time.
- Test coverage:
  `tests/scripts/cohorts/_shared/runner/test_sbatch_wrapper.py` (16
  cases) — covers mount-discipline guard, 5-bind enforcement, dry-run
  invocation, SIF path resolution.
- End-to-end on-host smoke (`make submit-smoke COHORT=A
  CAPSULE=capsule-7038571`) is the next gate; it cannot be run inside
  the SAC SIF (where this PR was authored).
