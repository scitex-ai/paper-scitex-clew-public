#!/bin/bash
# scripts/cohorts/_shared/launcher/spartan_preamble.sh
#
# Run-ONCE per Spartan SLURM reservation session. Idempotent.
# Sets up the env so spartan_one_capsule.sh + spartan_array.sbatch
# don't trip the known clew-on-Spartan blockers (lead 2026-06-03 brief).
#
# Usage:
#   ssh spartan
#   srun --jobid 25666082 --overlap --pty bash
#   # then, on the compute node:
#   source ~/proj/paper-scitex-clew/scripts/cohorts/_shared/launcher/spartan_preamble.sh
#
# Or sourced automatically from spartan_array.sbatch.
#
# Layers addressed (each is fail-loud locally; preamble surfaces it
# BEFORE the array dispatches 49+ tasks against the same bad state):
#   (1) ssh ControlPath too long  -> export TMPDIR=/tmp
#   (2) stale instances rows      -> sweep state.db
#   (3) dual-spec drift           -> deferred to spartan_one_capsule.sh
#                                    (per-task generate.py regen)
#   (4) Spartan ~/.claude creds   -> fail-loud if missing
#   (5) server:sac bus token      -> deferred to spartan_one_capsule.sh
#                                    (per-task channels:[] strip)
#
# Storage discipline:
#   - PUNIM project space  for state + runs + caches  (NOT $HOME — 50G quota)
#   - /tmp                 for UV / XDG caches        (gpfs inode safety)
#
# Reservation discipline:
#   - module load on the compute node here, not on login1
#   - do NOT `cd` after this script returns (bashrc cd wipes PATH)

set -euo pipefail

# ----------------------------------------------------------------------
# Constants & derivations
# ----------------------------------------------------------------------
#
# Persistent paths come from config/SPARTAN.yaml via the helper at
# scripts/cohorts/_shared/launcher/_load_spartan_config.py (SPARTAN-
# paths PR, 2026-06-09). The helper uses scitex.session's CONFIG loader
# (scitex_io.load_configs) to read the YAML idiomatically, substitutes
# {user}→$USER, and refuses to emit any /data/scratch/ path (scratch is
# purged periodically — cohort-A v2 results were lost to it).
#
# Python invocation: the helper MUST run under the repo's own venv
# (${ROOT}/.venv/bin/python) — operator directive 2026-06-09 ("普通に
# ~/proj/<project>/.venv じゃないの"). NO fallback to system python3 /
# ~/.env-3.11; if .venv is missing or scitex isn't installed, we fail
# loud here so the operator fixes the env once instead of debugging
# 49 silent SLURM failures (operator: "fallback はダメ、事故のもと").
#
# Cohort-A is the default --cohort here because the preamble runs once
# per node, not per cohort, and the cohort-independent fields
# (PUNIM_ROOT, RUNS_DIR, SCITEX_HOME) are identical across A/B/C. The
# cohort-keyed fields (WORKDIR_EXAMPLE, SLURM_LOG_DIR) are consumed
# downstream by spartan_one_capsule.sh (per-cohort) and
# spartan_submit_array.sh (per-cohort, at submit time) respectively.

_SPARTAN_ROOT="${PAPER_SCITEX_CLEW_ROOT:-${HOME}/proj/paper-scitex-clew}"
_SPARTAN_LOADER="${_SPARTAN_ROOT}/scripts/cohorts/_shared/launcher/_load_spartan_config.py"
_SPARTAN_PYBIN="${_SPARTAN_ROOT}/.venv/bin/python"

if [ ! -f "${_SPARTAN_LOADER}" ]; then
    echo "[preamble] FATAL: SPARTAN config helper not found:" >&2
    echo "[preamble]        ${_SPARTAN_LOADER}" >&2
    echo "[preamble]        Did \$PAPER_SCITEX_CLEW_ROOT point at the wrong tree?" >&2
    exit 1
fi
if [ ! -x "${_SPARTAN_PYBIN}" ]; then
    echo "[preamble] FATAL: project venv python not found at:" >&2
    echo "[preamble]        ${_SPARTAN_PYBIN}" >&2
    echo "[preamble]        Set up the project venv (operator 2026-06-09):" >&2
    echo "[preamble]          cd ${_SPARTAN_ROOT} && python3.11 -m venv .venv" >&2
    echo "[preamble]          ${_SPARTAN_PYBIN%/python} -m pip install scitex" >&2
    exit 1
fi
# shellcheck disable=SC1090
eval "$("${_SPARTAN_PYBIN}" "${_SPARTAN_LOADER}" --cohort "${COHORT:-A}")"
unset _SPARTAN_LOADER _SPARTAN_PYBIN _SPARTAN_ROOT

# The helper guarantees scratch-free CLEW_* paths — these are the
# single source of truth from SPARTAN.yaml. (No CLEW_*-:- fallbacks
# here: if the helper didn't export them, we already exited above.)
PUNIM_ROOT="${CLEW_PUNIM_ROOT}"
SCITEX_HOME="${CLEW_SCITEX_HOME}"
RUNS_DIR="${CLEW_RUNS_DIR}"

# ----------------------------------------------------------------------
# (1) ssh ControlPath: short TMPDIR before any ssh invocation.
# ----------------------------------------------------------------------

export TMPDIR="${TMPDIR:-/tmp}"
# Belt-and-suspenders: some shells inherit a long $TMPDIR from PBS/SLURM
# prologue. Force /tmp if the current value is too long for the socket
# (typically ~100 chars; OpenSSH limits paths to roughly that).
if [ "${#TMPDIR}" -gt 80 ]; then
    echo "[preamble] TMPDIR was too long (${#TMPDIR} chars); forcing /tmp." >&2
    export TMPDIR=/tmp
fi

# ----------------------------------------------------------------------
# Storage: PUNIM, not HOME. Symlink ~/.scitex so every tool that
# searches there lands on PUNIM-backed storage.
# ----------------------------------------------------------------------

mkdir -p "${SCITEX_HOME}/agent-container/agents" \
         "${SCITEX_HOME}/agent-container/runtime" \
         "${RUNS_DIR}/cohort_a"

if [ ! -e "${HOME}/.scitex" ]; then
    ln -s "${SCITEX_HOME}" "${HOME}/.scitex"
elif [ -L "${HOME}/.scitex" ] && [ "$(readlink "${HOME}/.scitex")" != "${SCITEX_HOME}" ]; then
    echo "[preamble] WARN: ~/.scitex symlink points elsewhere:" >&2
    echo "[preamble]       got:      $(readlink "${HOME}/.scitex")" >&2
    echo "[preamble]       expected: ${SCITEX_HOME}" >&2
    echo "[preamble]       leaving as-is to avoid blowing operator state." >&2
elif [ -d "${HOME}/.scitex" ] && [ ! -L "${HOME}/.scitex" ]; then
    echo "[preamble] WARN: ~/.scitex is a REAL directory (not the expected" >&2
    echo "[preamble]       symlink to ${SCITEX_HOME}). Leaving as-is, but" >&2
    echo "[preamble]       state.db and runs may end up on \$HOME quota." >&2
fi

# Node-local ephemeral env: per-run caches (UV / XDG / PIP / HF / MPL +
# PYTHONDONTWRITEBYTECODE) AND the SAC state.db, all under node-local
# $TMPDIR instead of GPFS. Extracted to _node_local_env.sh (keeps this
# preamble under the 512-line cap); see that helper for the full
# 2026-07-03 inode-incident rationale + the override chain.
_NODE_LOCAL_ENV="${BASH_SOURCE[0]%/*}/_node_local_env.sh"
if [ -f "${_NODE_LOCAL_ENV}" ]; then
    # shellcheck source=./_node_local_env.sh
    source "${_NODE_LOCAL_ENV}"
else
    echo "[preamble] FATAL: node-local env helper missing at ${_NODE_LOCAL_ENV}" >&2
    exit 1
fi
unset _NODE_LOCAL_ENV

# ----------------------------------------------------------------------
# (2) Sweep stale instances rows so re-launch isn't blocked.
#
# SCITEX_AGENT_CONTAINER_STATE_DB is set node-local by _node_local_env.sh
# (sourced above) — was GPFS ${SCITEX_HOME}/agent-container/runtime/
# state.db until the 2026-07-03 inode incident made the GPFS db a victim
# of the project file-count quota; see that helper for the full rationale
# + override chain. With a node-local per-task db this sweep is usually a
# no-op (fresh db each task), but it stays for the local `-P >=2` mode
# where multiple agents can share one node-local db and a prior run on
# THIS node may have left dangling instances rows.
# ----------------------------------------------------------------------

STATE_DB="${SCITEX_AGENT_CONTAINER_STATE_DB}"
if [ -f "${STATE_DB}" ]; then
    # Best-effort: sqlite3 may not be in PATH; skip if so. The blocker
    # only manifests when there ARE dangling rows from a prior run.
    if command -v sqlite3 >/dev/null 2>&1; then
        sqlite3 "${STATE_DB}" "
            UPDATE instances
            SET ended_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
            WHERE ended_at IS NULL;
        " || echo "[preamble] WARN: state.db sweep failed; check sqlite3 + perms." >&2
    else
        echo "[preamble] WARN: sqlite3 not in PATH; cannot sweep state.db. " \
             "If re-launch fails with 'already exists', sweep manually." >&2
    fi
fi

# ----------------------------------------------------------------------
# Cross-node LiteLLM tunnel (PR feat/spartan-litellm-tunnel).
#
# LiteLLM is bound 127.0.0.1:4000 on the GPU node (Spartan policy: never
# 0.0.0.0). Cohort-A array tasks run on a CPU node (sapphire-cpu64),
# which can't reach the GPU node's loopback directly. ssh -L bridges
# them so every consumer that assumes CLEW_ENGINE_URL=http://127.0.0.1:4000
# (clew_real_runner.py default + ProviderSpec emit path) Just Works.
#
# Default CLEW_ENGINE_URL HERE so the spec emitter + downstream
# capsules pick up the local-tunnel URL by default. Operator can
# override (e.g. point at a different LiteLLM) by exporting
# CLEW_ENGINE_URL before sourcing this preamble.
#
# The tunnel script is idempotent + cross-task safe (flock on pidfile),
# so sourcing it once per array task under %16 concurrency on the same
# node spawns exactly one ssh -fN. Leave the tunnel running for the
# SLURM step lifetime — sbatch reaps the process group on step end.
# ----------------------------------------------------------------------

# Hard opt-out (CLEW_NO_PROVIDER=1): caller explicitly wants the
# Anthropic-direct path (OAuth creds + haiku alias default). Skip the
# CLEW_ENGINE_URL default-set AND the tunnel raise below AND fall
# through past the provider auth check to the OAuth creds branch.
# Unset any inherited CLEW_ENGINE_URL so the spec emitter omits
# --engine and generate.py defaults --claude-model to "haiku".
if [ "${CLEW_NO_PROVIDER:-0}" = "1" ]; then
    unset CLEW_ENGINE_URL
    # Scrub Anthropic env-key vars so SAC's provision_anthropic_auth
    # (runtimes/_sdk_common.py) takes the OAuth credentials.json path,
    # not the SAC_ANTHROPIC_API_KEY-→-ANTHROPIC_API_KEY bridge.
    #
    # Why: on Spartan login the host has SAC_ANTHROPIC_API_KEY set to
    # the OAuth access token (sk-ant-oat01-...) — same value as
    # ~/.claude/.credentials.json's claudeAiOauth.accessToken. SAC's
    # SDK helper, when cred_file.is_file() fails (e.g. dangling
    # symlink inside the nested apptainer), falls through to "sac_env"
    # and mirrors SAC_ANTHROPIC_API_KEY → ANTHROPIC_API_KEY. Anthropic
    # then rejects the bare oat01 token sent as X-Api-Key with
    # "Invalid API key · Fix external API key" (verified live on jobid
    # 26001387, 2026-06-11). Unsetting these three forces SAC's POP
    # path (_sdk_common.py:65) and leaves only the OAuth file path
    # for the SDK to resolve.
    unset SAC_ANTHROPIC_API_KEY ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
    echo "[preamble] CLEW_NO_PROVIDER=1: skipping provider/LiteLLM path, using direct Anthropic OAuth creds."
    echo "[preamble] CLEW_NO_PROVIDER=1: unset SAC_ANTHROPIC_API_KEY/ANTHROPIC_API_KEY/ANTHROPIC_AUTH_TOKEN (suppress oat01 bridge to X-Api-Key)."
else
    export CLEW_ENGINE_URL="${CLEW_ENGINE_URL:-http://127.0.0.1:4000}"
fi

# Only attempt to raise the tunnel when CLEW_ENGINE_URL is the
# local-loopback default we just set. If operator has pointed
# CLEW_ENGINE_URL elsewhere, they know what they're doing and we don't
# need a tunnel.
# Operator may opt out via CLEW_LITELLM_TUNNEL_SKIP=1 (e.g. running
# the aggregator on login1, where ssh hops are unnecessary).
# CLEW_NO_PROVIDER=1 also short-circuits the tunnel raise entirely.
if [ "${CLEW_NO_PROVIDER:-0}" != "1" ] \
   && [ "${CLEW_LITELLM_TUNNEL_SKIP:-0}" != "1" ] \
   && { [ "${CLEW_ENGINE_URL:-}" = "http://127.0.0.1:4000" ] \
        || [ "${CLEW_ENGINE_URL:-}" = "http://localhost:4000" ]; }; then
    # Discover the CURRENT Qwen node from the discovery file and fail
    # loud early if the endpoint is missing / stale / unreachable
    # (neurovista risk-order pass 2026-07-02) — exports
    # CLEW_LITELLM_HOST/PORT + CLEW_VLLM_TOKEN as the SSoT so the tunnel
    # never spawns to a stale default host.
    if [ -f "${BASH_SOURCE[0]%/*}/_qwen_endpoint_probe.sh" ]; then
        # shellcheck disable=SC1090
        source "${BASH_SOURCE[0]%/*}/_qwen_endpoint_probe.sh"
    else
        echo "[preamble] WARN: _qwen_endpoint_probe.sh not found; tunnel may spawn to a stale default." >&2
    fi
    # shellcheck disable=SC1091
    if [ -f "${BASH_SOURCE[0]%/*}/spartan_litellm_tunnel.sh" ]; then
        # shellcheck disable=SC1090
        source "${BASH_SOURCE[0]%/*}/spartan_litellm_tunnel.sh"
    else
        echo "[preamble] WARN: spartan_litellm_tunnel.sh not found next to preamble; " \
             "cross-node LiteLLM access may fail." >&2
    fi
fi

# ----------------------------------------------------------------------
# (4) Spartan ~/.claude creds. Anthropic SDK reads from
# ~/.claude/.credentials.json (OAuth) or env vars (API key). Fail loud
# now rather than have all 49+ capsules silently exit 0 with no claims.
# ----------------------------------------------------------------------

CREDS_PATH="${HOME}/.claude/.credentials.json"

# Engine / provider mode: the canonical Spartan cohort-A path uses the
# resident vLLM Qwen36 backend via a LiteLLM Anthropic shim (matches v0
# honor-system baseline — scripts/clew_real_runner.py). The spec emitter
# (PR #77, --engine flag) routes the in-capsule claude SDK at this
# backend via SAC's ProviderSpec. Operator wires it up by exporting
# CLEW_ENGINE_URL (default http://127.0.0.1:4000 — the spartan-bm17x
# end of the LiteLLM tunnel set up above) + the auth token env var
# named by --auth-token-env (default CLEW_VLLM_TOKEN; v0 used a
# placeholder 'sk-clew-local' against the unauthenticated local LiteLLM).
#
# When CLEW_ENGINE_URL is set we ignore Anthropic OAuth: SAC's
# provider-active runtime path skips the .credentials.json bind
# automatically and routes ANTHROPIC_API_KEY from the auth_token_env
# value. So the fail-loud needs to check the engine path's env vars
# instead.
#
# Opt-out — CLEW_NO_PROVIDER=1: skip the provider path entirely. The
# block above will unset CLEW_ENGINE_URL and bypass the LiteLLM tunnel
# raise; the auth-token check just below will then fall through to the
# Anthropic-direct branches (ANTHROPIC_API_KEY env, then OAuth creds
# at ~/.claude/.credentials.json). Use this for a 1-capsule haiku-alias
# re-test when the GPU node's LiteLLM is down (e.g. gpgpu171:4000 dead
# — jobid 26000540 2026-06-11 FATAL [litellm-tunnel]).

if [ -n "${CLEW_ENGINE_URL:-}" ]; then
    # Provider path. Anthropic OAuth not needed.
    AUTH_ENV_NAME="${CLEW_AUTH_TOKEN_ENV:-CLEW_VLLM_TOKEN}"
    # shellcheck disable=SC2086
    AUTH_VALUE="$(printenv "${AUTH_ENV_NAME}" || true)"
    # Auto-discover the token from the GPFS endpoint discovery file if the
    # env var is empty. 2026-07-03 (scitex-hpc, owns Qwen): the token is a
    # STATIC constant (litellm master_key "sk-clew-local"; never rotates).
    # The empty-token FATAL that killed cohort-B capsule-001 came from the
    # LAUNCHER's racy per-capsule sticky file (.../runs/.litellm_master_key)
    # read while stale/empty. FIX: DROP that sticky intermediary — the GPFS
    # discovery file is the single source of truth for BOTH node and token;
    # read the token straight from its .key in ONE read (jq; python3
    # fallback). When CLEW_ENGINE_URL is the local default,
    # _qwen_endpoint_probe.sh has already exported CLEW_VLLM_TOKEN from the
    # same file and fail-fast on empty .key; this covers custom-URL callers.
    if [ -z "${AUTH_VALUE}" ]; then
        QWEN_DISC="${CLEW_QWEN_ENDPOINT_GPFS:-/data/gpfs/projects/punim0264/ywatanabe/qwen-endpoint.json}"
        if [ -r "${QWEN_DISC}" ]; then
            if command -v jq >/dev/null 2>&1; then
                AUTH_VALUE="$(jq -r '.key // empty' "${QWEN_DISC}" 2>/dev/null)"
            else
                AUTH_VALUE="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("key") or "")' "${QWEN_DISC}" 2>/dev/null)"
            fi
            [ "${AUTH_VALUE}" = "null" ] && AUTH_VALUE=""   # jq prints literal "null" on JSON null
            if [ -n "${AUTH_VALUE}" ]; then
                export "${AUTH_ENV_NAME}=${AUTH_VALUE}"
                echo "[preamble] ${AUTH_ENV_NAME} sourced from GPFS discovery ${QWEN_DISC} (length ${#AUTH_VALUE})."
            fi
        fi
    fi
    if [ -z "${AUTH_VALUE}" ]; then
        # Empty/null token is a CONFIG error, NOT transient (key never
        # rotates). FAIL-FAST — never launch the solver with an empty token
        # (that produced the 390x retry storm against the local proxy).
        _DISC="${CLEW_QWEN_ENDPOINT_GPFS:-/data/gpfs/projects/punim0264/ywatanabe/qwen-endpoint.json}"
        echo "FATAL: CLEW_ENGINE_URL set but \$${AUTH_ENV_NAME} is empty (config error, not transient)." >&2
        echo "  Qwen token empty/null from GPFS discovery ${_DISC}." >&2
        echo "  CONFIG error — failing fast (NO retry storm). Check the Qwen job + discovery file:" >&2
        echo "    squeue -u \$USER --name=spartan-gpu-h100-qwen" >&2
        echo "    jq . ${_DISC}" >&2
        echo "  Operator override (unauth'd LiteLLM, dev iteration only): export ${AUTH_ENV_NAME}=sk-clew-local" >&2
        echo "  Override the discovery path via CLEW_QWEN_ENDPOINT_GPFS=<path>." >&2
        exit 1
    fi
    echo "[preamble] provider mode: CLEW_ENGINE_URL=${CLEW_ENGINE_URL} auth=\$${AUTH_ENV_NAME} (length ${#AUTH_VALUE})."
elif [ -n "${ANTHROPIC_API_KEY:-}" ]; then
    # Long-lived API key path. Preferred for batch (no OAuth refresh
    # race across 49+ concurrent SDKs). Lead-recommended 2026-06-03.
    echo "[preamble] ANTHROPIC_API_KEY env present; OAuth creds bypassed."
elif [ -f "${CREDS_PATH}" ]; then
    echo "[preamble] OAuth creds present at ${CREDS_PATH}."
else
    echo "FATAL: no Anthropic / provider credential found." >&2
    echo "  Need one of:" >&2
    echo "    a) CLEW_ENGINE_URL + the auth-token env var (provider mode" >&2
    echo "       — canonical for the Spartan Qwen path)." >&2
    echo "    b) ANTHROPIC_API_KEY env var (long-lived API key)." >&2
    echo "    c) ${CREDS_PATH} present (OAuth, scp from operator-laptop)." >&2
    echo "  Without one, every capsule silently exits 0 with no claims." >&2
    exit 1
fi

# ----------------------------------------------------------------------
# Tool-venv source. Cohort scripts call `sac agents start` directly;
# the sac CLI lives in the operator's tool venv (~/.env-3.11/bin on
# Spartan as of 2026-06-06) and is only on PATH via interactive
# .bashrc, NOT via /etc/profile. Under a non-login `srun --jobid=N
# --overlap bash`, the venv's bin/ is invisible and `sac agents start`
# resolves to "command not found" downstream (2026-06-06 wrapper
# retry #4). The preamble has historically WARN'd `sac: MISSING` at
# the final stamp and let the script continue — this section makes
# the load defensive instead of relying on operator shell rc.
#
# Search the colon-separated list in order; first readable activate
# script wins. Operator can override via CLEW_TOOL_VENV_CANDIDATES.
#
# 2026-06-08 — A v3, SLURM jobid 25822135. Broken-sac-shadow trap:
# Spartan has TWO `sac` binaries. The system-python-3.11 one at
# `~/.local/bin/sac` lacks `scitex_agent_container` in its
# site-packages (rc=2 `ModuleNotFoundError: scitex_agent_container`).
# The WORKING one is in the venv at `~/.env-3.11/bin/sac`. The
# previous `if ! command -v sac` guard skipped the venv-source
# whenever ANY sac was on PATH — so the broken `~/.local/bin/sac`
# shadowed the working one and the array tasks failed loud at SDK
# boot. Fix: source the FIRST readable candidate venv UNCONDITIONALLY
# and prepend its `bin/` to PATH (via the activate script's
# `export PATH=...`), so the venv's sac wins regardless of what's
# already on PATH. The activate script is a no-op idempotent shim
# (`VIRTUAL_ENV` already set → still re-prepends PATH cleanly), so
# repeated sourcing across array tasks remains cheap + safe.
# ----------------------------------------------------------------------

_venv_candidates="${CLEW_TOOL_VENV_CANDIDATES:-${HOME}/.env-3.11/bin/activate:${HOME}/.env/bin/activate:/opt/venv-sac/bin/activate:/opt/venv-agent/bin/activate}"
IFS=':' read -ra _venv_paths <<< "${_venv_candidates}"
for _venv in "${_venv_paths[@]}"; do
    if [ -r "${_venv}" ]; then
        # shellcheck disable=SC1090
        . "${_venv}"
        echo "[preamble] sourced tool venv: ${_venv}" >&2
        break
    fi
done
unset _venv_candidates _venv_paths _venv

# Final defence: if `sac` is on PATH but its python can't import
# scitex_agent_container, something OUTSIDE the candidate list shadowed
# the working sac (e.g. operator added a personal stub). Fail loud so
# the array doesn't burn 49 slots on rc=2.
if command -v sac >/dev/null 2>&1; then
    _sac_resolved="$(command -v sac)"
    _sac_python=""
    if [ -r "${_sac_resolved}" ]; then
        # Shebang's first token (drop leading "#!").
        _sac_python="$(head -n1 "${_sac_resolved}" 2>/dev/null | sed -e 's|^#! *||' -e 's| .*||')"
    fi
    if [ -n "${_sac_python}" ] && [ -x "${_sac_python}" ]; then
        if ! "${_sac_python}" -c "import scitex_agent_container" >/dev/null 2>&1; then
            echo "FATAL: sac on PATH (${_sac_resolved}) uses python ${_sac_python}" >&2
            echo "  which CANNOT import scitex_agent_container — this is the" >&2
            echo "  broken-sac-shadow trap (A v3 jobid 25822135 2026-06-08)." >&2
            echo "  Recovery: ensure CLEW_TOOL_VENV_CANDIDATES points to a venv" >&2
            echo "  whose bin/sac uses a python that has scitex_agent_container" >&2
            echo "  installed, e.g. ~/.env-3.11/bin/activate on Spartan." >&2
            exit 1
        fi
    fi
    unset _sac_resolved _sac_python
fi

# ----------------------------------------------------------------------
# Modules — compute node only. Operator hard rule: do NOT `cd` after
# `module load` (bashrc-resident cd wipes PATH, makes module invisible).
#
# Defensive source of Lmod's profile script before the `command -v
# module` check — a non-login `srun --overlap bash` skips
# /etc/profile, so `module` isn't on PATH and the whole if-block
# below silently no-ops. (2026-06-06 wrapper retry #2.)
#
# We must drop `set -u` across the source loop: Lmod's profile chain
# (e.g. /etc/profile.d/00-modulepath.sh L1 references $MODULEPATH;
# /usr/share/lmod/lmod/init/bash L35 references $FPATH) — neither uses
# the `${VAR:-}` default form, so under our `set -u` from L34 they
# FATAL with "unbound variable" before module is even reachable. The
# system profile chain assumes those vars are pre-seeded by
# /etc/profile, which a non-login `srun --overlap bash` skips. Drop
# strict-undefined locally; restore immediately after so any error
# elsewhere in this preamble still bites. (2026-06-07 cohort-A dry-run
# finding #1.)
# ----------------------------------------------------------------------

set +u
for _lmod_profile in \
    /etc/profile.d/lmod.sh \
    /etc/profile.d/modules.sh \
    /apps/slurm/latest/etc/profile.d/lmod.sh \
    /usr/share/lmod/lmod/init/bash; do
    if [ -r "${_lmod_profile}" ]; then
        # shellcheck disable=SC1090
        . "${_lmod_profile}"
        break
    fi
done
set -u
unset _lmod_profile

# Module name capitalisation varies by site — Spartan Lmod has it as
# `Apptainer` (capital A) and `module load apptainer` (lowercase)
# silently no-ops, leaving the apptainer-on-PATH check below to FATAL
# downstream (2026-06-06 wrapper retry #3). Walk candidates in order
# of preference; if any loads, stop. Only WARN if ALL fail AND
# apptainer isn't already on PATH (the bashrc/.bashrc-loaded venv
# case where the operator has apptainer via ~/.env-3.11/bin).
if command -v module >/dev/null 2>&1; then
    _module_loaded=0
    for _candidate in Apptainer apptainer Singularity singularity; do
        if module load "${_candidate}" 2>/dev/null; then
            _module_loaded=1
            break
        fi
    done
    if [ "${_module_loaded}" -eq 0 ] \
       && ! command -v apptainer >/dev/null 2>&1; then
        echo "[preamble] WARN: tried module load for Apptainer, apptainer, " \
             "Singularity, singularity — none succeeded. If apptainer is " \
             "already on PATH via your shell rc this is fine." >&2
    fi
    unset _candidate _module_loaded
fi

# ----------------------------------------------------------------------
# Sanity: apptainer must be visible from here. On Spartan compute it
# always is; this assertion catches a misconfigured node or a wrongly
# inherited PATH (the 'cd after module load' trap).
# ----------------------------------------------------------------------

if ! command -v apptainer >/dev/null 2>&1; then
    echo "FATAL: apptainer not in PATH after module load." >&2
    echo "  Did your shell rc 'cd' after 'module load' (bashrc trap)?" >&2
    echo "  Or are you in a non-login bash that skipped /etc/profile?" >&2
    echo "  PATH=${PATH}" >&2
    exit 1
fi

# ----------------------------------------------------------------------
# Final stamp — useful for debugging from slurm/*.out tails.
# ----------------------------------------------------------------------

cat <<EOF
[preamble] OK at $(date -u +%Y-%m-%dT%H:%M:%SZ)
  TMPDIR=${TMPDIR}
  PUNIM_ROOT=${PUNIM_ROOT}
  SCITEX_HOME=${SCITEX_HOME}
  RUNS_DIR=${RUNS_DIR}
  node-local caches: UV=${UV_CACHE_DIR} XDG=${XDG_CACHE_HOME}
                     PIP=${PIP_CACHE_DIR} HF=${HF_HOME} MPL=${MPLCONFIGDIR}
  STATE_DB=${SCITEX_AGENT_CONTAINER_STATE_DB} (node-local)
  state.db swept: $([ -f "${STATE_DB}" ] && echo yes || echo "not present yet")
  apptainer:   $(command -v apptainer || echo MISSING)
  sac:         $(command -v sac || echo MISSING)
EOF

# EOF
