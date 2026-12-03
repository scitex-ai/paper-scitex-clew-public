# `_shared/launcher/` — cohort fleet launchers

Two launch paths, by environment:

| Path | When to use | Files |
|---|---|---|
| **REST POST** (host-listen) | Inside a SAC SIF on the same machine as `sac listen` (small fleets, smoke). Default for operator-laptop-style dev iteration. | `launch_cohort.py` |
| **SLURM array** (Spartan) | HPC reservation, 49+ capsules. The canonical path per operator charter ("heavy compute → Spartan SLURM"). | `spartan_preamble.sh`, `spartan_one_capsule.sh`, `spartan_array.sbatch`, `spartan_aggregate.py` |

Both paths reuse `../spec/generate.py` and the same 4-bind isolation
contract (`/capsule:ro`, `/questions:ro`, `/prompts:ro`, `/workdir:rw`).

---

## REST POST path — `launch_cohort.py`

`launch_cohort.py` is the host-listen launcher for the SAC-from-SAC
fleet: for each capsule in `scripts/cohorts/<x>/capsules.txt` it
renders a per-capsule SAC v3 spec and POSTs it inline to the host's
`sac listen` `/agents` endpoint. The host runs `check_spawn` (ACL) +
`record_lineage` and shells `sac agent start <name>` on the bare host,
which boots the child SAC capsule via apptainer (sibling SIF — never
nested).

**Known limit (2026-06-03)**: validated for N=1 (smoke); bulk-POST at
N=49 silent-failed past the first capsule on operator-laptop. Root
cause (per lead's diagnostic POST after the listen restart): missing
per-capsule workdir bind sources on the bare host → apptainer
`bind_unresolvable`. The launcher now `mkdir -p`s each capsule's
workdir bind source on the host before its POST (see
`_extract_workdir_bind` + the call site in `launch_cohort()`), which
closes that silent-fail class for any future operator-laptop burst.
The Spartan SLURM-array path below is still the canonical path for
any production-size fleet.

This is the SAC-from-SAC replacement for the v0.18-era bare-apptainer
+ sbatch fleet runner (PR-RUNNER-V1, removed in commit 086eba6
"clean slate for SAC-from-SAC pivot"). The 4-bind isolation contract
(/capsule:ro, /questions:ro, /prompts:ro, /workdir) is unchanged —
the spec emitter (`../spec/`) and the mount-discipline guard
(`../spec/_guard.py`) own that surface; this script is only the
launcher glue.

## Quick start

```bash
# Smoke (one capsule, real POST):
/opt/venv-agent/bin/python scripts/cohorts/_shared/launcher/launch_cohort.py \
    --cohort A --limit 1

# Dry-run (render every spec, do not POST — spec-validation pass):
/opt/venv-agent/bin/python scripts/cohorts/_shared/launcher/launch_cohort.py \
    --cohort A --dry-run

# Full fleet:
/opt/venv-agent/bin/python scripts/cohorts/_shared/launcher/launch_cohort.py \
    --cohort A
```

Writes a per-cohort summary to
`<repo>/runs/cohort_<x>/_launch_summary.json`:

```json
{
  "cohort": "A",
  "cohort_slug": "a_corebench",
  "n_total": 49, "n_started": 47, "n_rejected": 1,
  "n_error": 1, "n_skipped": 0,
  "rows": [
    {
      "capsule_id": "capsule-0201225",
      "agent_name": "clew-cohort-a-capsule-0201225",
      "status": "started",
      "http_status": 200, "returncode": 0,
      "started_at": "2026-06-02T13:50:11+00:00",
      "error": null
    },
    ...
  ]
}
```

## Environment contract

| Env var | Required? | Source |
|---|---|---|
| `SAC_LISTEN_BASE_URL` | yes | apptainer runtime auto-injects when this script runs INSIDE a SAC SIF (`runtimes/_apptainer_listen_env.listen_env_flags`); on bare host export explicitly. |
| `SAC_LISTEN_BEARER`   | yes | same. |
| `SAC_NAME`            | optional | identifies the spawning agent for ACL gating + lineage. Defaults to `--caller` arg if not set. |
| `PAPER_SCITEX_CLEW_ROOT` | optional | repo root; defaults to `/work` if it exists, else 4 parents up. |

## Why an explicit POST instead of `sac agents start <name>`

The in-SIF auto-broker (PR #261 on scitex-agent-container) landed in
SAC v0.21.5 — older SIFs (v0.21.0 or earlier) do NOT redirect
`sac agents start <child>` to the host listen and instead fall into
the local apptainer-in-apptainer path that does not work on HPC. The
explicit POST works on both v0.21.0 and v0.21.5+, so the launcher
does not couple to the SIF version.

When v0.21.5+ becomes the floor for our SIFs, this script can be
rewritten as `subprocess.run(["sac", "agents", "start", name])` — the
broker handles the POST identically.

## Status handling

| Row `status` | When it happens |
|---|---|
| `started` | HTTP 200 from host listen, `returncode == 0` (child boot logged). |
| `rejected` | HTTP 200 but `returncode != 0` — e.g. ACL deny, spec validation reject, already-running and `overwrite=false`. |
| `error` | non-200 HTTP, transport failure, render failure (generate.py exit non-zero, or output not parseable as a v3 spec). |
| `skipped` | `--dry-run` (render done, POST not sent). |

The launcher exit code is `0` iff `n_error == 0 AND n_rejected == 0`
(so CI / wrapper scripts can branch on it without re-parsing the
summary JSON).

## Idempotency

- Spec rendering is fully idempotent (pure function of repo state).
- POST is NOT idempotent at the spawn level: re-running the launcher
  while a previous fleet is still up will get `rejected` rows for
  every capsule already running (host listen's `overwrite=false`
  refuses second starts). To restart a fleet: `sac agents forget
  --all` (or the per-agent variant), then re-launch.

---

## SLURM array path — Spartan

The Spartan path replaces "POST to a daemon on localhost" with "SLURM
schedules N tasks on the held reservation; each task runs
`sac agents start --foreground --one-shot` directly." This works
because:

- Apptainer IS in PATH on Spartan compute (unlike inside the SAC SIF
  on operator-laptop, where `shutil.which("apptainer") is None` and
  `_apptainer_runtime.start()` silently returns False).
- Each task's success/failure surfaces in its own SLURM stdio
  (`slurm/cap-NN.out` / `.err`), so failures cannot get swallowed by
  a daemon mid-batch.

### Files

| File | Purpose |
|---|---|
| `spartan_preamble.sh` | Run-once per reservation. Sets `TMPDIR=/tmp`, mkdirs PUNIM symlinks, sweeps stale `state.db` rows, fail-loud on missing `~/.claude/.credentials.json`, `module load apptainer`. Addresses the 5-layer blocker chain from lead's 2026-06-03 brief. Also defaults `CLEW_ENGINE_URL=http://127.0.0.1:4000` and raises the cross-node LiteLLM tunnel (next row). |
| `spartan_litellm_tunnel.sh` | Idempotent `ssh -fN -L 4000:127.0.0.1:4000` from this CPU compute node to the GPU node hosting LiteLLM (default `spartan-gpgpu171`). Lead-approved pattern (b) — bridges Spartan policy that LiteLLM bind only 127.0.0.1. Cross-task safe via `flock` on a pidfile; tries direct then falls back to `-J login1`; fails loud on port collision. Sourced from `spartan_preamble.sh`. |
| `spartan_one_capsule.sh` | Per-task wrapper. Regenerates the spec (dual-spec-drift defense), strips `channels:` (server:sac bus token absent on compute), `sac agents start --foreground --one-shot`. |
| `spartan_array.sbatch` | SLURM array dispatcher. `--array=1-49%16` (full cohort; 16 concurrent). Prior `--array=2-49` skip-line-1 was retired in PR #78 because the operator-laptop re-smoke for capsule-0201225 was Anthropic haiku — not apples-to-apples with the Spartan Qwen36 backend, so re-runs from scratch. |
| `spartan_aggregate.py` | Post-array `--dependency=afterany` aggregator. Reads `claims.json` + `summary.json` + `slurm/*.out` per capsule, emits `_launch_summary_spartan.json`. Includes the banked smoke result. |

### Quick start (from inside the reservation)

```bash
ssh spartan
srun --jobid 25666082 --overlap --pty bash    # attach to held reservation

cd ~/proj/paper-scitex-clew                   # cd HERE; never after module load
# git pull from develop if not already current

# (A) Authoring smoke — one capsule, no sbatch:
source scripts/cohorts/_shared/launcher/spartan_preamble.sh
bash scripts/cohorts/_shared/launcher/spartan_one_capsule.sh capsule-0220918

# (B) Full structural rerun (48 fresh + 1 banked = 49 results):
sbatch scripts/cohorts/_shared/launcher/spartan_array.sbatch

# Post-array aggregation (or as a dependency job):
python3 scripts/cohorts/_shared/launcher/spartan_aggregate.py --cohort A
```

### Status taxonomy (mirrors `launch_cohort.py` where possible)

| Row `status` | When |
|---|---|
| `banked`   | Prior result the operator explicitly retained via `--banked <id>` (e.g. a prior Qwen-run capsule whose claims.json is already on disk). No auto-banking; cohort-A capsule-0201225 is NOT auto-banked since its prior smoke was on Anthropic haiku and doesn't match the Qwen36 backend (PR #78). |
| `started`  | SLURM rc=0 AND `claims.json` present + parsable. |
| `rejected` | SLURM rc=3: agent ran but did not write `claims.json` (probable BLOCKER). |
| `error`    | SLURM rc=1 (generate.py failed) or rc=2 (sac agents start non-zero), or rc!=0 from a time-out / kill. |
| `missing`  | No SLURM log + no `claims.json` (task never scheduled — rare). |

### Q-block (open at staging time, 2026-06-03)

- **Arm split (Q2) — paired comparison**: PR #79 added the `plain`
  arm. `COHORT_ARM=scitex` (default) uses
  `scripts/cohorts/_shared/prompt.tmpl` (the SciTeX/Clew playbook);
  `COHORT_ARM=plain` uses `scripts/cohorts/_shared/prompt_plain.tmpl`
  (no-skill baseline, same task framing + same `claims.json` shape
  but no SciTeX/Clew guidance). Each arm's runs land under a
  per-arm dir (`cohort_<x>_<arm>/`) so the two waves don't clobber
  each other. Submit the second wave with
  `sbatch --export=ALL,COHORT_ARM=plain spartan_array.sbatch`,
  aggregate per-arm with
  `spartan_aggregate.py --cohort A --arm plain`.
- **Credentials (Q3) — Qwen36 via LiteLLM**: cohort-A solver =
  Qwen36-35b-a3b via the Spartan-resident LiteLLM Anthropic shim
  (matches v0 honor-system baseline; no Anthropic OAuth needed; no
  operator cost-nod). Wired via `generate.py --engine <URL>`
  (PR #77) → emits `spec.claude.provider` per SAC v0.21.0
  `ProviderSpec`; SAC injects `ANTHROPIC_BASE_URL` + bridges
  `$<auth_token_env>` → `ANTHROPIC_API_KEY` at start. The launcher
  picks up the engine URL from `$CLEW_ENGINE_URL` (default
  `http://spartan-gpgpu011:4000` matches v0), the model name from
  `$CLEW_CLAUDE_MODEL` (default `qwen36-35b-a3b`), and the auth
  env var NAME from `$CLEW_AUTH_TOKEN_ENV` (default
  `CLEW_VLLM_TOKEN`). Operator setup before `srun`:

  ```bash
  # Default — relies on the cross-node LiteLLM tunnel below.
  export CLEW_VLLM_TOKEN=sk-clew-local   # placeholder OK for unauth'd LiteLLM
  ```

  The preamble defaults `CLEW_ENGINE_URL=http://127.0.0.1:4000` (the
  local end of the ssh -L tunnel — see "Cross-node LiteLLM tunnel"
  below) so capsules find LiteLLM transparently. To bypass the tunnel
  and hit some other LiteLLM directly, set `CLEW_ENGINE_URL=<url>`
  before sourcing the preamble; the tunnel is only spawned when the
  URL is the local loopback default.

  The preamble fail-loud-checks both env vars before any task runs.
  To run against Anthropic OAuth instead, unset `CLEW_ENGINE_URL`
  (`unset CLEW_ENGINE_URL`) and provide `~/.claude/.credentials.json`
  or `$ANTHROPIC_API_KEY` — preamble auto-detects which path the
  operator wants.
- **Cross-node LiteLLM tunnel (PR feat/spartan-litellm-tunnel)**:
  LiteLLM is bound `127.0.0.1:4000` on the GPU node (Spartan
  policy — never `0.0.0.0`), but cohort-A array tasks run on
  spartan-bm172/173. `spartan_litellm_tunnel.sh` raises an
  `ssh -fN -L 4000:127.0.0.1:4000` from the CPU node to the GPU
  node so every consumer that assumes
  `CLEW_ENGINE_URL=http://127.0.0.1:4000` Just Works.

  Knobs (all optional, all read by the script):

  | env | default | meaning |
  |---|---|---|
  | `CLEW_LITELLM_HOST` | `spartan-gpgpu171` | host running LiteLLM |
  | `CLEW_LITELLM_PORT` | `4000` | remote port on `$CLEW_LITELLM_HOST` |
  | `CLEW_LITELLM_LOCAL_PORT` | `4000` | local port on the CPU node (DON'T change without also overriding `CLEW_ENGINE_URL`) |
  | `CLEW_LITELLM_JUMP` | `""` | set to `login1` to force `ssh -J login1` instead of auto-fallback |
  | `CLEW_LITELLM_TUNNEL_SKIP` | `0` | set to `1` to skip raising the tunnel (e.g. running aggregator on login1) |
  | `CLEW_LITELLM_TUNNEL_PIDFILE` | `/tmp/${USER}-litellm-tunnel.pid` | shared pidfile (also used as the flock target) |

  Properties:
  - **idempotent**: if `curl -sf http://127.0.0.1:4000/health` already 200s, no second ssh is spawned.
  - **cross-task safe**: `flock` on the pidfile so %16 SLURM-array tasks on the same node share one ssh.
  - **fail-loud on port collision**: if `:4000` is bound by something else, the script aborts with a hint instead of silently bumping the port.
  - **lifetime**: tunnel is left up for the SLURM step lifetime; sbatch reaps the process group on step end. For interactive smoke from `srun --pty bash`, call `spartan_litellm_tunnel_teardown` manually.

  Lead-approved pattern (msg `62e8cda2`): pattern (b) ssh -L tunnel.
  Pattern (c) HSN-IP rebind (binding LiteLLM to 0.0.0.0) is
  **forbidden** without explicit Spartan policy confirmation.
- **Channels lockout**: `spartan_one_capsule.sh` passes
  `--no-channels` to `generate.py` (PR #75) so the emitted spec
  carries `spec.claude.channels: []` explicitly. SAC's
  `ClaudeSpec` dataclass already defaults to that, but the
  explicit form pins the lockout into the spec contract and
  survives any future SAC default change.

---

## Tests

`tests/scripts/cohorts/_shared/launcher/test_launch_cohort.py` covers:

- capsule list iteration (count, ordering, `--limit` cap);
- `--dry-run` renders specs but does not POST (network injection
  proves no POST attempted);
- POST body shape: `{name, caller, spec, overwrite}` with bearer
  header (mock urlopen);
- status classification (200 + rc=0 → started, 200 + rc!=0 →
  rejected, 5xx → error, transport-error → error);
- summary JSON aggregate counts match per-row statuses.

All tests run under `/opt/venv-agent/bin/python -m pytest`. No live
host-listen contact required (the spawn opener is injected).
