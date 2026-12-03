# ADR-0011: Claude model default = haiku for development iteration

- **Status**: **Pending re-status** (2026-05-24) — original decision was
  tied to ADR-0007's `claude --model` CLI flag in the bare-apptainer
  runner. ADR-0007 is now Superseded and the runner is removed. The
  *intent* (default to the smallest viable model during dev iteration,
  override per cohort manifest) carries over to the SAC-from-SAC
  mechanism, but the implementation surface (env var → cohort.yaml →
  hardcoded fallback) needs to be re-described once that mechanism
  publishes its spec.
- **Originally Accepted**: 2026-05-23
- **Related PRs**: PR-MODEL-HAIKU (the bare-apptainer wiring, removed
  with ADR-0007)
- **Related ADRs**: ADR-0007 (Superseded)

## Context

PR #48 (ADR-0007) shipped the bare-apptainer + sbatch fleet runner with
a literal `claude --dangerously-skip-permissions --print < prompt`
invocation — no `--model` flag, so the agent ran under whatever default
the installed claude code CLI selected (currently a Sonnet-class
model). This was fine for shipping the scaffold but is the wrong
production default for the development phase the project is in right
now:

- Cohort A is 49 capsules, cohort B 205, cohort C 5-99 (preview vs
  full). Iterating the runner end-to-end on Sonnet is expensive in
  both wall-time and tokens.
- The development cycle right now is *operational* (does the runner
  produce a well-shaped `claims.json`?), not *scientific* (what's the
  model-quality number?). Wall-time + cost are the binding constraints,
  not absolute capability.
- The deprecated SAC scaffold (PR #30) had `model: sonnet` hardcoded
  in `_shared/sac/spec.yaml.tmpl` line 42; the new runner had no
  equivalent setting at all. Both stale defaults are confusing.
- The v2 pilot recorded in `data/cohort_b_bixbench/src/v2_pilot_bix06/summary.json`
  used `claude-haiku-4-5` and produced usable shape/coverage signal —
  haiku is sufficient for the operational iteration loop.

The paper's eventual quality numbers will be from a re-run with whatever
production model is chosen at that point (sonnet or higher). The
development default should not be locked to that production model.

## Decision

- **Default Claude model** for all cohort agent runs is
  **`claude-haiku-4-5`** (matches the v2 pilot's recorded alias).
- **Resolution order** (highest priority first):
  1. `$CLAUDE_MODEL` env var pre-set at submit time
     (e.g. `CLAUDE_MODEL=claude-sonnet-4-5 make submit-smoke COHORT=A CAPSULE=X`).
  2. The `claude_model:` scalar in the cohort's
     `scripts/cohorts/<x>/sac/cohort.yaml`.
  3. Hardcoded fallback in `sbatch_wrapper.sh`: `claude-haiku-4-5`.
- The resolved value is exported into the apptainer exec environment;
  `runner.sh` appends `--model "$CLAUDE_MODEL"` to its `claude`
  invocation when the variable is non-empty (omitted when empty, so
  the CLI's own default applies as a final safety net).
- The deprecated SAC scaffold's `spec.yaml.tmpl` is updated to the
  same default for consistency (it doesn't run, but stale defaults
  are confusing).

## Alternatives considered

- **Keep Sonnet as the default (no `--model` flag)**: rejected — too
  slow + costly for the operational iteration phase the project is in.
  Per-capsule wall-time on Sonnet is several-fold higher than haiku,
  and aggregate token spend for cohort B's 205 capsules at Sonnet rates
  is substantial. The marginal scientific signal at this stage is
  shape/coverage, not absolute capability.
- **Hardcode the alias in `runner.sh`**: rejected — would force a code
  edit to switch models. ADR-0007 deliberately keeps cohort-specific
  parameters in the manifest; the model alias is the same kind of
  parameter.
- **Make it cohort-internal only (no env override)**: rejected — the
  operator needs a one-line knob to A/B test models for a single smoke
  without committing a manifest edit (and reverting it).
- **Make it env-only (no cohort.yaml field)**: rejected — the
  manifest should record the production-intent default so that running
  without any env override produces a reproducible result.

## Consequences

**Positive.**

- Per-capsule wall-time and token cost during dev iteration drop
  substantially (haiku vs sonnet).
- The override path is a one-line env var, so the operator can flip
  back to Sonnet for any single smoke or whole-cohort re-run without a
  manifest edit + commit.
- The cohort manifest now records the model the cohort was run under,
  so reproducibility is documented at the manifest level rather than
  buried in the runner script.

**Negative.**

- The quality numbers that go into the paper will NOT come from this
  default. They will come from a separate re-run under whichever
  production model the project commits to. That re-run is paper-scope
  work, not runner-scope.
- Two separate model-quality regimes during the project's lifetime
  (haiku for dev, production model for paper). Mitigated by recording
  the model in `claims.json`-adjacent log lines
  (`[runner ...] claude_model=...`) and in `_summary.json` (follow-up).

## Notes

- Test coverage:
  `tests/scripts/cohorts/_shared/runner/test_sbatch_wrapper.py` covers
  the resolution-order ladder: cohort.yaml default, env override,
  hardcoded fallback when neither set, and that `runner.sh` emits
  `--model "$CLAUDE_MODEL"` when set + omits the flag when empty.
- The fallback alias `claude-haiku-4-5` matches the v2 pilot's
  recorded `model` field in
  `data/cohort_b_bixbench/src/v2_pilot_bix06/summary.json` — using the
  same alias keeps cross-checks against the v2 pilot meaningful.
- The deprecated SAC scaffold (`scripts/cohorts/_shared/sac/`) is
  also updated to `claude-haiku-4-5` for consistency, even though it
  is not the active launch path (ADR-0007).
- Switching the project to a production model later is one change:
  set `CLAUDE_MODEL=<alias>` in the submit env, or edit the three
  `cohort.yaml` files. No code change required.
