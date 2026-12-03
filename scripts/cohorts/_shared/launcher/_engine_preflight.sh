#!/bin/bash
# scripts/cohorts/_shared/launcher/_engine_preflight.sh
#
# FAIL-FAST + FAIL-LOUD engine-connectivity PREFLIGHT.
#
# Purpose: BEFORE `sac agents start` launches the solver container, prove
# that the LLM engine the solver will actually call (CLEW_ENGINE_URL) is
# reachable and authenticating. If it is NOT, exit LOUD + non-zero with an
# actionable error so the capsule FAILS FAST — instead of the solver
# spinning silently on "API Error: Unable to connect to API
# (ConnectionRefused)" for ~25 minutes, burning SLURM walltime with no
# signal (2026-07-04 cohort-A incident).
#
# WHY A DEDICATED PREFLIGHT (the gap this closes):
#   _qwen_endpoint_probe.sh already probes /v1/models — but ONLY on the
#   127.0.0.1-loopback-tunnel path (the preamble sources it inside the
#   `CLEW_ENGINE_URL == http://127.0.0.1:4000` branch). The now-canonical
#   Spartan path points CLEW_ENGINE_URL DIRECTLY at the discovery node
#   (http://<node>:4000, tunnel dropped) — that branch is skipped, so NO
#   reachability check ran against the URL the solver truly uses. This
#   helper probes the ACTUAL CLEW_ENGINE_URL, per-capsule, right before the
#   container starts — regardless of loopback-vs-direct — closing the gap
#   that let the solver loop.
#
# WHERE THE UNBOUNDED LOOP LIVES (flagged, not owned here): the ~25-min
# spin is the in-container Claude Code CLI/SDK's OWN HTTP connection retry
# (the "API Error: Unable to connect to API (ConnectionRefused)" string is
# Claude Code's). SAC's spec sets restart: never / max_retries: 0, so SAC
# is not restarting — the CLI itself retries the socket unbounded. We can't
# bound that from this repo; the right, in-our-control fix is to NEVER
# launch the container against a dead engine. That is this preflight.
#
# USAGE (from spartan_one_capsule.sh, after workdir prep, before start):
#   source _engine_preflight.sh
#   clew_engine_preflight    # exits non-zero (7) on failure
#
# ENV (all optional):
#   CLEW_ENGINE_URL              — engine base URL. If unset/empty, the run
#                                  is on the Anthropic-direct path and this
#                                  preflight is a no-op (nothing to probe).
#   CLEW_AUTH_TOKEN_ENV          — name of the env var holding the bearer
#                                  token (default: CLEW_VLLM_TOKEN).
#   CLEW_ENGINE_PREFLIGHT_TIMEOUT   — per-attempt curl timeout, s (default 10)
#   CLEW_ENGINE_PREFLIGHT_ATTEMPTS  — bounded attempts (default 3)
#   CLEW_ENGINE_PREFLIGHT_SLEEP     — seconds between attempts (default 2)
#   CLEW_ENGINE_PREFLIGHT_SKIP=1    — skip the probe entirely (interactive
#                                     smoke / offline debug); prints a WARN.
#
# EXIT: returns 0 on success (or clean skip). On unreachable/unauth engine
# it calls `exit 7` so the caller stops BEFORE the solver launches.

clew_engine_preflight() {
    # Anthropic-direct path (CLEW_NO_PROVIDER / no engine): nothing to probe.
    if [ -z "${CLEW_ENGINE_URL:-}" ]; then
        echo "[engine-preflight] no CLEW_ENGINE_URL set (Anthropic-direct path); skipping engine probe."
        return 0
    fi

    if [ "${CLEW_ENGINE_PREFLIGHT_SKIP:-0}" = "1" ]; then
        echo "[engine-preflight] WARN: CLEW_ENGINE_PREFLIGHT_SKIP=1 — NOT probing ${CLEW_ENGINE_URL}." >&2
        echo "[engine-preflight]       a dead engine will now surface only as an in-solver stall." >&2
        return 0
    fi

    local auth_env_name token url models_url
    local timeout attempts sleep_s attempt http_code body

    auth_env_name="${CLEW_AUTH_TOKEN_ENV:-CLEW_VLLM_TOKEN}"
    token="$(printenv "${auth_env_name}" 2>/dev/null || true)"
    timeout="${CLEW_ENGINE_PREFLIGHT_TIMEOUT:-10}"
    attempts="${CLEW_ENGINE_PREFLIGHT_ATTEMPTS:-3}"
    sleep_s="${CLEW_ENGINE_PREFLIGHT_SLEEP:-2}"

    # Normalise: strip a single trailing slash, then append /v1/models.
    url="${CLEW_ENGINE_URL%/}"
    models_url="${url}/v1/models"

    if [ -z "${token}" ]; then
        # An empty token is a CONFIG error, not transient (the LiteLLM
        # master_key is static). Fail here rather than let the solver hit a
        # 401-retry storm. The preamble already fail-fasts on this for the
        # provider block, but a custom-URL caller that skipped the preamble
        # provider path would otherwise slip through.
        echo "FATAL [engine-preflight]: \$${auth_env_name} is empty — no bearer token for ${models_url}." >&2
        echo "  This is a CONFIG error (the engine token is a static constant), not transient." >&2
        echo "  Recovery:" >&2
        echo "    - ensure the preamble's provider block exported ${auth_env_name}, or" >&2
        echo "    - export ${auth_env_name}=<token> before launching, or" >&2
        echo "    - for an unauth'd dev LiteLLM only: export ${auth_env_name}=sk-clew-local" >&2
        exit 7
    fi

    # Bounded retry loop: a few short attempts absorb a momentary blip
    # (engine mid-restart), then FAIL LOUD. This is the ONLY retry in the
    # connection path we own — deliberately small and terminating, the
    # opposite of the unbounded in-solver spin.
    attempt=1
    while [ "${attempt}" -le "${attempts}" ]; do
        # -sS: quiet but keep transport errors; -o body; -w http_code.
        body="$(curl -sS -m "${timeout}" \
            -H "Authorization: Bearer ${token}" \
            -w $'\n%{http_code}' \
            "${models_url}" 2>/dev/null || true)"
        http_code="${body##*$'\n'}"
        body="${body%$'\n'*}"
        # Accept: HTTP 200 AND a body that looks like the models list.
        if [ "${http_code}" = "200" ] && case "${body}" in *'"data"'*) true ;; *) false ;; esac; then
            echo "[engine-preflight] OK — ${models_url} reachable + authenticating" \
                 "(attempt ${attempt}/${attempts}, token \$${auth_env_name} length ${#token})."
            return 0
        fi
        if [ "${attempt}" -lt "${attempts}" ]; then
            echo "[engine-preflight] attempt ${attempt}/${attempts} failed" \
                 "(http=${http_code:-<none>}); retrying in ${sleep_s}s..." >&2
            sleep "${sleep_s}"
        fi
        attempt=$(( attempt + 1 ))
    done

    # All bounded attempts exhausted — FAIL FAST + LOUD with actionable hints.
    echo "FATAL [engine-preflight]: LLM engine UNREACHABLE after ${attempts} attempts." >&2
    echo "  url tried    : ${models_url}" >&2
    echo "  last http    : ${http_code:-<no response / connection refused>}" >&2
    echo "  last body    : ${body:-<empty>}" >&2
    echo "  token        : \$${auth_env_name} present (length ${#token})" >&2
    echo "  timeout/each : ${timeout}s" >&2
    echo "" >&2
    echo "  Failing the capsule FAST + LOUD instead of letting the solver loop" >&2
    echo "  on 'API Error: Unable to connect to API (ConnectionRefused)' for ~25min." >&2
    echo "" >&2
    echo "  Troubleshoot (next steps):" >&2
    echo "    1. Is the Qwen/LiteLLM engine serving?" >&2
    echo "         squeue -u \$USER --name=spartan-gpu-h100-qwen" >&2
    echo "       If not: sbatch ~/.scitex/hpc/scripts/spartan-gpu-h100-qwen.sh" >&2
    echo "    2. Does CLEW_ENGINE_URL point at the CURRENT discovery node?" >&2
    echo "         jq . \${CLEW_QWEN_ENDPOINT_GPFS:-/data/gpfs/projects/punim0264/ywatanabe/qwen-endpoint.json}" >&2
    echo "         current CLEW_ENGINE_URL=${CLEW_ENGINE_URL}" >&2
    echo "    3. Can this node reach it right now?" >&2
    echo "         curl -sS -m ${timeout} -H 'Authorization: Bearer <token>' ${models_url}" >&2
    echo "    4. Is litellm actually up on that node/port (not just the GPU job)?" >&2
    echo "    To bypass (offline smoke only): export CLEW_ENGINE_PREFLIGHT_SKIP=1" >&2
    exit 7
}

# EOF
