# `_shared/spec/` — per-capsule SAC v3 spec emitter

Stamps a SAC v3 ``spec.yaml`` for one (cohort, capsule), v0.18.0-
validator-clean, ready for ``sac agents start <name>`` on the bare
host where apptainer is available.

Replaces the deprecated PR-30 SAC scaffold (removed in PR #53). This
emitter is **Model A → Model B bridge** state: minimal mount-discipline
isolation under v0.18.0/v0.20.0 today, ready to grow ACL fields when
the Phase-3 spec.comms work lands (see
``GITIGNORED/SAC_EXPERIMENTAL_VALIDITY_GAPS.md``).

## Quick start

```bash
# Generate one spec.
python scripts/cohorts/_shared/spec/generate.py \
    --cohort A --capsule capsule-7038571

# Generate + print to stdout.
python scripts/cohorts/_shared/spec/generate.py \
    --cohort B --capsule bix-01 --print

# Dry-run (render but don't write).
python scripts/cohorts/_shared/spec/generate.py \
    --cohort C --capsule problem-01 --dry-run
```

Default output: `<repo>/.scitex/agent-container/agents/clew-cohort-<x>-<id>/spec.yaml`

The fixed filename is required by SAC v0.21+ — `config/_resolve.py`
looks up `<agents-dir>/<agent-name>/spec.yaml` exclusively. The
agent-name lives in the directory name (dir-as-SSoT), not the file
name.

## Two roots: `--repo-root` vs `--host-repo-root`

The emitter draws a hard line between two project roots:

| Flag | Purpose | Inside a SAC SIF |
|---|---|---|
| `--repo-root` | Where the GENERATOR reads from (prompt template, defaults). | `/work` (SIF-visible bind mount) |
| `--host-repo-root` | Where the bare-host apptainer resolves bind sources from. | `/home/<user>/proj/paper-scitex-clew` (real path on host) |

When the two differ (the SAC-from-SAC case), the emitter uses
`--repo-root` for local reads (prompt template, spec.yaml write
target) and `--host-repo-root` for every bind source the spec
declares.

Default for `--host-repo-root`: `$PAPER_SCITEX_CLEW_HOST_ROOT` env
var, falling back to `--repo-root` (back-compat for bare-host
invocations).

Why this matters: the SAC-from-SAC inline-spec spawn path POSTs the
spec verbatim to the host's `sac listen`, which calls `apptainer exec`
against bind sources unmodified. If the bind sources contain a
SIF-local path like `/work/data/...`, the bare-host apptainer
FATALs with `bind source ... doesn't exist` and the child capsule
silently hangs pre-SDK. Verified live with `capsule-0201225` on
2026-06-03 (50-minute silent hang; diagnosed by
`proj-scitex-agent-container`). Upstream `scitex-agent-container`
has a fail-loud + auto-translate fix in flight; the
`--host-repo-root` separation here is the cohort-side mitigation.

## What gets emitted

```yaml
apiVersion: scitex-agent-container/v3
kind: Agent
metadata:
  labels: { project, cohort, capsule, benchmark, purpose }
spec:
  apptainer:
    image: <SIF path>
    binds:
      - <repo>/data/cohort_<x>/src/capsules_extracted/<id>:/capsule:ro
      - <repo>/data/cohort_<x>/src/benchmark:/questions:ro
      - <repo>/scripts/cohorts/_shared/prompts:/prompts:ro
      - <repo>/runs/cohort_<x>/<id>:/workdir
    relaxed: false       # SAC v0.15+ hardened default: containall + cleanenv
  claude:
    model: haiku         # dev-iteration default
  startup_commands:
    - command: <stamped prompt from ../prompt.tmpl>
```

## Mount discipline

Four binds, three read-only, one writable:

| Container path | Host source | Mode | Purpose |
|---|---|---|---|
| `/capsule` | `data/cohort_<x>/src/capsules_extracted/<id>/` | ro | The capsule under test |
| `/questions` | `data/cohort_<x>/src/benchmark/` | ro | Masked question manifest(s) (answer values nulled) |
| `/prompts` | `scripts/cohorts/_shared/prompts/` | ro | Cohort-agnostic playbook(s) — CLEW_EVAL_ADAPTER.md |
| `/workdir` | `runs/cohort_<x>/<id>/` | rw | Agent scratch + `submission/submission.json` |

`_guard.py` rejects any proposed bind whose host source contains any of:
`.scitex/oracles`, `/oracles/`, `/oracle/`, `score.json`, `score_summary`,
`ground_truth`, `answer_key`. The same forbidden list the host-side
verifier (`scripts/cohorts/_shared/verify/_constants.py`) uses, so the
two enforcement points stay aligned.

## What's NOT emitted yet

The Phase-3 ACL fields proposed in
``GITIGNORED/SAC_EXPERIMENTAL_VALIDITY_GAPS.md``:

```yaml
spec:
  comms:
    outbound: { siblings: deny, parent: deny }
    inbound:  { siblings: deny, parent: deny }
    a2a:      { listen: false }
  lineage:
    group: solitary
    may_spawn: false
```

These are rejected by the v0.18.0 / v0.20.0 validator (unknown keys).
Today the corresponding guarantees come from:

- **Mount discipline** (this emitter) — capsules don't see each
  other's files or the oracle.
- **Hardened apptainer defaults** (`relaxed: false`) — `--containall`
  + `--cleanenv` + `--writable-tmpfs` keep the host invisible.
- **Root-only spawn policy** (SAC `spawn_allowed`) — children cannot
  spawn at the listen server level (Gap 5 closed today, but as a
  global policy not a per-spec attribute).

The agent's prompt CONSTRAINTS block ("do not contact other agents")
is a prompt-level guardrail, not a security mechanism — Gaps 1+2 are
NOT closed at the comms layer until Phase 3 lands.

## Files

| File | Responsibility |
|---|---|
| `_config.py` | Per-cohort knowledge (slug, capsule_root, questions_dir, id-regex) |
| `_guard.py` | Mount-discipline (FORBIDDEN_HOST_SUBSTRINGS) |
| `_emit.py` | Path resolution + prompt stamping + spec-dict assembly + YAML emit |
| `generate.py` | CLI entry; defaults that "just work" from inside the SAC SIF |
| `README.md` | This file |
