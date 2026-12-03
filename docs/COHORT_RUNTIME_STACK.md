# Cohort runtime stack — historical experiment record

> Historical runtime record from the 2026-06 experiments. Host paths, package
> pins, and deployment assumptions are not a current setup recommendation.
> Revalidate against current source and the [documentation index](README.md).

Hard-won recipe for running an N-capsule SLURM array against a
self-hosted vLLM/LiteLLM Qwen backend via SAC, on a Spartan GPU
compute node. **Pin this;** future provider-backed cohorts inherit
every gotcha below.

Derived from the live de-risk run on 2026-06-06 (capsule-0220918,
6:05 wall, rc=0, submission.json with eval_loss=1.469021,
eval_acc=0.931818). Lead msg ff6b6953 + SAC-owner relay 0fe078b0
authorized capturing this recipe so the 49-array launch + any
future provider-backed cohort inherits it.

## TL;DR table

| Layer | Decision | Why |
|------|----------|-----|
| Backend model | `Qwen3.6-35B-A3B` (FP8, TP=2, max-len 262144) | Fits 2× H100 80GB at 256K; 1M ctx infeasible at FP8/FP8 (FAILED_PATTERNS) |
| vLLM flags | `--enable-auto-tool-choice --tool-call-parser qwen3_xml` | Cohort capsules tool-call via claude-agent-sdk. `qwen3_xml` is the Qwen3-family XML parser. NOT `qwen3` (rejected by vllm 0.22.0), NOT `hermes` (SDK reports "could not be parsed") |
| LiteLLM shim | 1.52.16, port 4000, openai-compat upstream | Anthropic-compat surface for claude-agent-sdk; openai shim translates to vLLM. Source-patched (§Patches) |
| SIF | `sac-base.sif` (NOT `sac-scitex.sif`) | sac-scitex.sif FATALs squashfuse_ll on apptainer 1.3.3 (reproducible, see task #25); sac-base.sif works |
| Python pkgs | Host-bind `scitex_agent_container` + `scitex` + `scitex_clew` over `/opt/venv-sac/.../site-packages/` | sac-base.sif lacks scitex/scitex_clew; binding host src avoids per-capsule `pip install` + PyPI failure mode (~25 min cumulative @ 49 capsules) |
| SAC start | `sac agents start <NAME> --broker-self --foreground --one-shot` | `--broker-self` bootstraps per-invocation listen (required when `SINGULARITY_CONTAINER` set in cohort path); `--one-shot` exits after one mission |
| Supervisor | ssh-direct + pam_slurm_adopt → step_extern cgroup + respawn loop | Only proven pattern for vLLM-survives-srun-step. `setsid nohup` alone does NOT survive (verified 2026-06-06) |
| Capsule poll | `_poll_guard.sh` heartbeat + submission.json watcher | Detects death within 90 s (stale heartbeat) OR submission written; exits 0/3/4 cleanly so launcher knows outcome |

## Working stack (verified 2026-06-06 derisk green, capsule-0220918)

vllm command (in `supervisor_prod.sh` on the GPU node, lives in
`$PUNIM_ROOT/runs/`):

```bash
vllm serve /data/scratch/projects/punim0264/$USER/hf/Qwen3.6-35B-A3B \
    --served-model-name qwen36-35b-a3b \
    --host 127.0.0.1 \
    --port $VLLM_PORT \
    --tensor-parallel-size 2 \
    --max-model-len 262144 \
    --max-num-seqs 1 \
    --enable-chunked-prefill \
    --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml \
    --quantization fp8 --kv-cache-dtype fp8 \
    --gpu-memory-utilization 0.95
```

LiteLLM shim is launched alongside with port 4000 + a `litellm
serve` config that points at vllm via openai-compat (`api_base:
http://127.0.0.1:$VLLM_PORT/v1`).

## spec.yaml binds emitted by the cohort spec emitter

```yaml
spec:
  apptainer:
    image: /data/gpfs/projects/punim2354/$USER/scitex-containers/agent-container/sac-base.sif
    binds:
      # 1-5: cohort data (front of list for at-a-glance review)
      - /home/$USER/proj/paper-scitex-clew/data/cohort_a_corebench/src/capsules_extracted/capsule-XXX:/capsule:ro
      - /home/$USER/proj/paper-scitex-clew/data/cohort_a_corebench/src/benchmark:/questions:ro
      - /home/$USER/proj/paper-scitex-clew/scripts/cohorts/_shared/prompts:/prompts:ro                # scitex arm only
      - /home/$USER/proj/paper-scitex-clew/data/cohort_a_corebench/workdir-example:/workdir-example:ro # scitex arm only
      - /data/scratch/projects/punim0264/$USER/runs/cohort_a_scitex/capsule-XXX:/workdir
      # 6-8: host-code overlays (cluster contiguous at end)
      - /data/gpfs/projects/punim0264/$USER/scitex-agent-container/src/scitex_agent_container:/opt/venv-sac/lib/python3.12/site-packages/scitex_agent_container:ro
      - /data/gpfs/projects/punim2354/$USER/SciTeX-Code/src/scitex:/opt/venv-sac/lib/python3.12/site-packages/scitex:ro            # scitex arm only
      - /data/gpfs/projects/punim0264/$USER/scitex-clew/src/scitex_clew:/opt/venv-sac/lib/python3.12/site-packages/scitex_clew:ro  # scitex arm only
    relaxed: false
    env:
      CLAUDE_CODE_MAX_OUTPUT_TOKENS: '8192'
  claude:
    model: qwen36-35b-a3b
    channels: []
    provider:
      base_url: http://127.0.0.1:4000
      auth_token_env: CLEW_VLLM_TOKEN
```

The emitter (`scripts/cohorts/_shared/spec/generate.py`) wires
binds 6-8 through `--host-sac-src`, `--host-scitex-src`, and
`--host-scitex-clew-src` (PR #93 + #95). Default Spartan paths
match the table; override via the matching `$PAPER_SCITEX_CLEW_
HOST_*_SRC` env vars.

## Patches

### LiteLLM `AnthropicComputerTool` Required[] → int

One-time source-patch on the GPU node's vllm-venv. Removes 4
`Required[]` wrappers on `AnthropicComputerTool` fields so the
LiteLLM `AnthropicMessagesTool` pydantic Union discriminator stops
falling through to `AnthropicComputerTool` on
`ExitPlanMode`/`BashOutput`/`KillShell` and rejecting the request
with HTTP 422.

Marker comment: `# CLEW-LITELLM-PATCH-RELAX-COMPUTER-TOOL-V2` in
`/data/scratch/.../vllm-venv/lib/python3.12/site-packages/litellm/types/llms/anthropic.py`.

```bash
sed -i 's/display_width_px: Required\[int\]/display_width_px: int/' anthropic.py
sed -i 's/display_height_px: Required\[int\]/display_height_px: int/' anthropic.py
# `type` + `name` fields similarly relaxed; the script
# `/tmp/litellm_keeper_patched_v2.sh` is the deployable form +
# embeds the marker comment so the patch is idempotent.
```

Verify after upgrade / fresh venv:

```bash
grep -c 'CLEW-LITELLM-PATCH-RELAX-COMPUTER-TOOL-V2' \
  /data/scratch/.../vllm-venv/lib/python3.12/site-packages/litellm/types/llms/anthropic.py
# must be ≥ 1
```

## Durable-vLLM pattern (lead msg ff6b6953)

The vLLM stack must survive ssh disconnects + srun-step boundaries
for the full GPU job lifetime (~5 h for the 49-array under %16
concurrency).

**Doesn't work:** `setsid nohup vllm serve & disown`. SLURM's step
cgroup reaps everything spawned in a srun-step the moment the step
ends, regardless of detach mechanism.

**Works:** spawn vLLM in the GPU job's `step_extern` cgroup. The
step_extern cgroup persists for the entire job duration (days, not
srun-step minutes). `pam_slurm_adopt` attaches an ssh login to
step_extern automatically — so the recipe is:

```bash
# 1. ssh-direct into the GPU node from outside SLURM (via login1 ProxyJump)
ssh -o "ProxyCommand=ssh -W %h:%p spartan-login1" spartan-gpgpu171
# 2. Verify cgroup placement: must contain /step_extern/
cat /proc/self/cgroup
# 3. Spawn supervisor (vllm + litellm) — backgrounded + disown'd
nohup bash $RUNS/supervisor_prod.sh > /dev/null 2>&1 < /dev/null &
disown $!
# 4. Disconnect; supervisor stays alive in step_extern
exit
```

`scripts/cohorts/_shared/launcher/spartan_vllm_supervisor.sh` (PR
#94) encapsulates this + adds a respawn loop
(`_vllm_supervisor_loop.sh`) so transient vLLM/LiteLLM death is
recovered automatically.

Subcommands:

```bash
bash spartan_vllm_supervisor.sh                            # bring up (auto-discover GPU job)
bash spartan_vllm_supervisor.sh --status spartan-gpgpu171  # tail loop log + state.json
bash spartan_vllm_supervisor.sh --stop   spartan-gpgpu171  # graceful shutdown via sentinel
```

## Per-capsule launch

After the supervisor is up + the spec emitter wired (PR #93 + #94
+ #95):

```bash
source $REPO/scripts/cohorts/_shared/launcher/spartan_preamble.sh
export CLEW_VLLM_TOKEN=$(cat $PUNIM_ROOT/.secrets/vllm-token)
bash $REPO/scripts/cohorts/_shared/launcher/spartan_one_capsule.sh capsule-0220918
```

`spartan_one_capsule.sh` (PR #93):

1. Emits `spec.yaml` via `generate.py` (host-bind overlays,
   `--no-channels`, autonomous block).
2. Runs `sac agents start --broker-self --foreground --one-shot`.
3. Sources `_poll_guard.sh` to detect death (heartbeat stale 90 s)
   or submission (presence of
   `/workdir/data/submission/submission.json`).

Exit codes: `0` success, `2` sac-start failed, `3` capsule died,
`4` poll timeout.

## Verification (run before firing the array)

### Pre-flight env (required for all 3 probes)

These env vars MUST be exported in the same shell before the preamble
is sourced or the capsule wrapper runs. Each missing var manifests as
a different FATAL signature; the verification step is silent without
them (see the "Failure modes" table below for the recovery probes).

```bash
# (i) LiteLLM auth token — read from the live config (do NOT commit
#     the literal master_key to docs or scripts). Without it the
#     preamble FATALs on `[litellm-tunnel]` spawn:
export CLEW_VLLM_TOKEN="$(awk -F'"' '/master_key/ {print $2}' \
    /data/scratch/projects/punim0264/$USER/runs/litellm_config_prod.yaml)"

# (ii) SIF path used by `generate.py` for the in-capsule sac runtime.
#      As of 2026-06-06 the emitter has no canonical-path fallback;
#      missing → `RuntimeError: could not auto-detect SIF path`.
export SINGULARITY_CONTAINER=/data/gpfs/projects/punim2354/$USER/scitex-containers/agent-container/sac-base.sif
```

### Invocation discipline

- Use `bash -lc` (login shell) inside `srun --jobid=N --overlap`, not
  bare `bash`. A non-login bash skips `/etc/profile`, so `module` is
  absent → `module load Apptainer` is silently no-oped → the
  preamble's apptainer-on-PATH check FATALs. (`bash -lc` also picks
  up the operator's tool-venv PATH additions so `sac` resolves.)
- The module name on Spartan Lmod is `Apptainer` (capital A);
  lowercase silently fails. Prefer `bash -lc` so the operator's
  PATH already exposes `apptainer` from `~/.env-3.11/bin` regardless.
- Do NOT `cd` into the repo before sourcing the preamble — a project
  `.envrc` may activate a `.venv` that shadows `apptainer` and `sac`
  on PATH. Source the preamble via its absolute path and pass
  `PAPER_SCITEX_CLEW_ROOT` if you need to point at a non-default
  checkout.

### Probes (in order)

```bash
# 1. vLLM /health probe
curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$VLLM_PORT/health
# expect: 200

# 2. tool-call round-trip via LiteLLM shim (this is the path the
#    capsule uses; vllm-direct is also informative). Requires
#    $CLEW_VLLM_TOKEN exported per "Pre-flight env" above.
curl -s -X POST http://127.0.0.1:4000/v1/chat/completions \
  -H "Authorization: Bearer $CLEW_VLLM_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen36-35b-a3b",
    "messages": [{"role":"user","content":"Read the file /workdir/data/input.json"}],
    "tools": [{"type":"function","function":{"name":"Read","description":"Read file","parameters":{"type":"object","properties":{"file_path":{"type":"string"}},"required":["file_path"]}}}],
    "tool_choice":"auto",
    "max_tokens": 100
  }' \
  | python -c "import sys,json; d=json.load(sys.stdin); print('tool_calls:', d['choices'][0]['message'].get('tool_calls'))"
# expect: tool_calls: [{...function: {name: 'Read', arguments: '{"file_path": "..."}'}}]

# 3. one-capsule de-risk (the proven gate, 2026-06-06: 6:05 wall, rc=0
#    full-mode; 1:38 wall, rc=0 minimal-mode-fallback when scitex-io
#    deps are missing in the SIF — see "Failure modes" for libgthread).
#    Run from a CPU compute node via `srun --jobid=$CPU_HOLDER --overlap`,
#    relying on the env exports + invocation discipline above:
srun --jobid=$CPU_HOLDER --overlap bash -lc '
  source $PAPER_SCITEX_CLEW_ROOT/scripts/cohorts/_shared/launcher/spartan_preamble.sh
  bash $PAPER_SCITEX_CLEW_ROOT/scripts/cohorts/_shared/launcher/spartan_one_capsule.sh capsule-0220918
'
```

## Failure modes + diagnostics

| Symptom | Likely cause | Probe |
|---------|--------------|-------|
| `squashfuse_ll FATAL` on apptainer exec | sac-scitex.sif squashfuse incompatibility (task #25) | `apptainer exec sac-base.sif /bin/echo OK` to confirm sac-base works; set `SINGULARITY_CONTAINER=sac-base.sif` |
| HTTP 422 on claude-agent-sdk LLM call | LiteLLM `AnthropicComputerTool` `Required[]` discriminator fallthrough | `grep CLEW-LITELLM-PATCH-RELAX-COMPUTER-TOOL-V2 .../litellm/types/llms/anthropic.py` (must be ≥ 1) |
| HTTP 400 "auto tool choice requires --enable-auto-tool-choice" | vllm spawned without the flag | Restart vllm with both `--enable-auto-tool-choice` + `--tool-call-parser qwen3_xml` |
| "tool call could not be parsed" SDK errors | wrong parser (`hermes` instead of `qwen3_xml`) | Restart vllm with `--tool-call-parser qwen3_xml` |
| vllm dies on ssh disconnect | spawned in srun-step cgroup, NOT step_extern | Re-spawn via ssh-direct + pam_slurm_adopt; verify `cat /proc/PID/cgroup` shows `step_extern` |
| capsule starts (SUCC line) but never writes heartbeat | apptainer FATAL on inner agent (read `runtime_dir/stdout.log` + `STARTUP_FAILED` json) | Check `stdout.log` for squashfuse / bind-source-missing / in-SIF entrypoint errors |
| `ModuleNotFoundError: scitex` / `scitex_clew` inside capsule | host-bind overlay missing or wrong target path | Verify `spec.yaml` binds include `:/opt/venv-sac/lib/python3.12/site-packages/scitex:ro` |
| `instances=0 hb_age=0s` in poll-guard | known state.db query mismatch (task #15); heartbeat IS live | Trust hb_age (load-bearing); `instances=0` is the wrong-table-or-host filter |

### Wrapper-invocation failures (added from the 2026-06-06 cohort-A de-risk session)

The 4-retry chain to first capsule-rc=0 surfaced 11 distinct symptoms below — most resolved by the Pre-flight env + Invocation discipline subsections above. Listed in the order they fire, so a fresh operator can walk the chain top-to-bottom.

| Symptom | Likely cause | Probe |
|---------|--------------|-------|
| `FATAL: CLEW_ENGINE_URL set but $CLEW_VLLM_TOKEN is empty` from preamble during `[litellm-tunnel] spawning` | Preamble fails loud (correct); secret-sourcing path was undocumented pre-PR #97 | `export CLEW_VLLM_TOKEN="$(awk -F'"' '/master_key/ {print $2}' $RUNS_DIR/litellm_config_prod.yaml)"` per the Pre-flight env subsection above |
| `RuntimeError: could not auto-detect SIF path; pass --sif explicitly (SINGULARITY_CONTAINER env var is not set)` from `generate.py` | Emitter has no canonical-path fallback as of 2026-06-06 | `export SINGULARITY_CONTAINER=/data/gpfs/projects/punim2354/$USER/scitex-containers/agent-container/sac-base.sif` per the Pre-flight env subsection |
| `[preamble] WARN: 'module load apptainer' failed` + `command -v module` returns nothing | Non-login `bash` under `srun --overlap` doesn't source `/etc/profile.d/lmod.sh`, so `module` is absent and the load is silently a no-op | Use `bash -lc` (login shell) under `srun`; alternatively `source /etc/profile` at the top of the `bash -c` body |
| `[preamble] WARN: 'module load apptainer' failed` BUT module IS available + `FATAL: apptainer not in PATH after module load` | Spartan Lmod module name is `Apptainer` (capital A); the preamble's lowercase `module load apptainer` silently no-ops | Confirm capitalisation with `module avail apptainer 2>&1 \| grep -i apptainer`. `bash -lc` makes it moot because the operator shell rc already exposes apptainer via `~/.env-3.11/bin` |
| `[preamble] sac: MISSING` + later `sac: command not found` | `sac` CLI is at `~/.env-3.11/bin/sac`; non-login bash skips the operator `.bashrc` PATH addition that exposes it | `bash -lc` under `srun` so `.bashrc` loads `~/.env-3.11/bin` onto PATH. Verify with `command -v sac` from inside the srun shell before invoking the wrapper |
| `FATAL: apptainer not in PATH after module load` and `command -v apptainer` returns a stale `<repo>/.venv/bin/apptainer` path | `cd ~/proj/paper-scitex-clew` triggered direnv `.envrc` to activate the project's `.venv`, which shadows operator's `~/.env-3.11/bin` and has no apptainer/sac itself | Do NOT `cd` before sourcing the preamble — source via absolute path. Verify with `echo $PATH \| tr ':' '\n' \| head -3` (first three entries should NOT be `…/paper-scitex-clew/.venv/bin`) |
| Wrapper returns rc=0 but `submission.json` mtime predates the run-start → wrong-green | Prior-run leftover at `${RUNS_COHORT}/${CAPSULE_ID}/data/submission/submission.json`; pre-PR #98 poll-guard only checked `-f`, not mtime | Now gated by `CLEW_MIN_SUBMISSION_MTIME` (PR #98 — `spartan_one_capsule.sh` exports the floor; poll-guard compares `stat -c %Y` vs floor and logs `[poll_guard] WARN stale submission ignored` once). Confirm with `stat -c %Y submission.json` vs the run-start epoch printed at the top of the wrapper's stdout |
| Capsule's `submission.json` notes report `scitex-io full DAG mode unavailable (libgthread-2.0.so.0 missing in this environment); used minimal mode` | `sac-base.sif` apt layer lacks `libglib2.0-0` (the libgthread provider); scitex-io catches `ImportError` and silently falls back to minimal | Inside SIF: `apptainer exec <sif> python -c "from ctypes import CDLL; CDLL('libgthread-2.0.so.0')"`. Fix in flight: proj-scitex-agent-container PR #322 adds libglib2.0-0 to the SIF def. After the SIF rebuild rotates onto the cohort allocation, re-verify the full-DAG path produces `data/results/claims.json` + `scripts/agent/` scaffold (currently only `data/submission/submission.json` lands in minimal mode) |
| `[preamble] WARN: ~/.scitex symlink points elsewhere: got: /home/$USER/.dotfiles/src/.scitex; expected: $PUNIM_ROOT/.scitex` | Operator dotfiles repo symlinks `~/.scitex` to its own tree; preamble defensively leaves as-is rather than blow operator state | Non-blocking — preamble uses `$SCITEX_HOME` directly so the WARN is informational. If you want the symlink fixed: `rm ~/.scitex && ln -s $PUNIM_ROOT/.scitex ~/.scitex` (out of scope of the preamble's leave-operator-state-alone policy) |
| Capsule completes rc=0 but the agent's reasoning trace is invisible from the host — no `$RT/stdout.log`, only `.scitex/clew/runtime/db.sqlite` + `data/submission/submission.json` | SAC apptainer doesn't bind a host-visible log path; the agent's tool-use + thinking stays inside the container. Makes "was this a real 1:38 wall, or just a stuck capsule that fast-pathed minimal mode?" hard to disambiguate from outside | Fix queued in proj-scitex-agent-container (lead routing item #11 — host-visible log mount via `spec.yaml` binds / `_agent_exec` log surface). Until then: tail the SAC controller logs on the compute node + parse the submission's `notes` field for the solver's self-report |
| `stat` shows `+0900` (JST) on a Spartan file but `date` shows `AEST` for the same wall — costs minutes deciding "is this file stale or from THIS run?" | Spartan internal TZ stamp on `stat` differs from locale display; cosmetic but expensive when triaging mtimes | Always log UTC explicitly in scripts (`date -u +%Y-%m-%dT%H:%M:%SZ`). Never trust ambient locale or `ls -la`'s display zone for cross-host time reasoning |

## Cross-references

- `scripts/cohorts/_shared/launcher/spartan_preamble.sh` —
  once-per-session env setup
- `scripts/cohorts/_shared/launcher/spartan_one_capsule.sh` —
  per-capsule wrapper (PR #93)
- `scripts/cohorts/_shared/launcher/spartan_vllm_supervisor.sh` —
  durable-vLLM launcher (PR #94)
- `scripts/cohorts/_shared/launcher/_vllm_supervisor_loop.sh` —
  inner respawn loop (PR #94)
- `scripts/cohorts/_shared/launcher/_poll_guard.sh` — capsule
  death/submission watcher (PR #93)
- `scripts/cohorts/_shared/spec/_emit.py` — `spec.yaml` emitter
  with the 3 host-overlay binds (PR #93 + PR #95)
- `scripts/cohorts/_shared/spec/generate.py` — CLI wrapper
  around `_emit.py`

## Operator gating

- New GPU SLURM allocations (`sbatch`/`salloc`): operator-gated
- 49-array launch (`spartan_array.sbatch`): operator-gated
- vLLM/LiteLLM restart on an EXISTING GPU allocation: not gated
  (process restart)
- Source-patch operations on an EXISTING vllm-venv: not gated
- Cohort code PRs: not gated (lead reviews + merges)
