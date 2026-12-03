#!/bin/bash
# scripts/cohorts/_shared/launcher/_qwen_endpoint_probe.sh
#
# Purpose: read the Qwen serving endpoint's discovery file, export
# CLEW_LITELLM_HOST + CLEW_VLLM_TOKEN from it, and FAIL LOUD if the
# endpoint is missing / stale / unreachable — instead of every SLURM
# array task silently spawning a tunnel to a stale/absent host and
# failing at spawn with no obvious cause.
#
# WHY (neurovista + scitex-agent-container review, 2026-07-02):
#   The discovery file at /data/scratch/.../qwen-endpoint.json is the
#   single source of truth for "which Spartan node is running Qwen right
#   now". Two failure modes were silently killing cohort runs before
#   this helper existed:
#     (1) Tunnel script had a hardcoded default CLEW_LITELLM_HOST=
#         spartan-gpgpu171 that hadn't been the real node in a while;
#         every array task tunneled to a dead host and failed.
#     (2) /data/scratch is BANNED for persistent state per SPARTAN.yaml
#         (it is periodically purged without notice). If the discovery
#         file is purged between Qwen server restarts, EVERY future
#         array task fails at spawn until the file is regenerated.
#
# WHAT (this helper):
#   1. Locate the discovery file. Prefer GPFS (scitex-hpc has a card
#      to move the writer there); fall back to /data/scratch with a
#      loud WARN so migration progress is visible.
#   2. Parse .node and .key (via python3, stdlib only) — export as
#      CLEW_LITELLM_HOST + CLEW_VLLM_TOKEN so the tunnel script and
#      the SAC provider block both find them.
#   3. Freshness check: if the file's mtime is older than
#      CLEW_QWEN_ENDPOINT_STALE_AFTER (default 24h), WARN. The Qwen
#      server auto-resubmits at walltime (~weekly) so a >24h stamp
#      isn't automatically fatal, but it means the endpoint hasn't
#      been touched in a full day.
#   4. Reachability probe: hit http://$node:4000/v1/models with the
#      key. If it doesn't come back with a 200, FATAL with an
#      operator recovery hint.
#
# USAGE:
#   source _qwen_endpoint_probe.sh
#
# ENV (all optional):
#   CLEW_QWEN_ENDPOINT_GPFS       — GPFS-side discovery path (preferred)
#   CLEW_QWEN_ENDPOINT_SCRATCH    — scratch-side discovery path (fallback)
#   CLEW_QWEN_ENDPOINT_STALE_AFTER — seconds; default 86400 (24h)
#   CLEW_QWEN_ENDPOINT_PROBE_SKIP=1 — skip the reachability probe
#                                    (interactive smoke / offline debug)
#
# EXIT:
#   Returns 0 (success — env vars exported). FATAL branches call
#   `exit 1` so the caller stops before the tunnel spawns to a bad host.

set -u

: "${CLEW_QWEN_ENDPOINT_GPFS:=/data/gpfs/projects/punim0264/ywatanabe/qwen-endpoint.json}"
: "${CLEW_QWEN_ENDPOINT_SCRATCH:=/data/scratch/projects/punim0264/ywatanabe/qwen-endpoint.json}"
: "${CLEW_QWEN_ENDPOINT_STALE_AFTER:=86400}"
: "${CLEW_QWEN_ENDPOINT_PROBE_SKIP:=0}"

# ----------------------------------------------------------------------
# Locate the discovery file. Prefer GPFS.
# ----------------------------------------------------------------------

_qwen_disc=""
if [ -f "${CLEW_QWEN_ENDPOINT_GPFS}" ]; then
    _qwen_disc="${CLEW_QWEN_ENDPOINT_GPFS}"
elif [ -f "${CLEW_QWEN_ENDPOINT_SCRATCH}" ]; then
    _qwen_disc="${CLEW_QWEN_ENDPOINT_SCRATCH}"
    echo "[qwen-endpoint] WARN: discovery file only on /data/scratch (${CLEW_QWEN_ENDPOINT_SCRATCH})." >&2
    echo "[qwen-endpoint]       scratch is periodically purged; ask scitex-hpc to move the writer to GPFS" >&2
    echo "[qwen-endpoint]       (~/.scitex/hpc/scripts/spartan-gpu-h100-qwen.sh: DISC=... -> ${CLEW_QWEN_ENDPOINT_GPFS})." >&2
fi

if [ -z "${_qwen_disc}" ]; then
    echo "[qwen-endpoint] FATAL: no discovery file at either" >&2
    echo "[qwen-endpoint]   ${CLEW_QWEN_ENDPOINT_GPFS} (preferred, GPFS)" >&2
    echo "[qwen-endpoint]   ${CLEW_QWEN_ENDPOINT_SCRATCH} (fallback, scratch)" >&2
    echo "[qwen-endpoint] Recovery: is the Qwen server running?" >&2
    echo "[qwen-endpoint]   squeue -u \$USER --name=spartan-gpu-h100-qwen" >&2
    echo "[qwen-endpoint]   If not: sbatch ~/.scitex/hpc/scripts/spartan-gpu-h100-qwen.sh" >&2
    exit 1
fi

# ----------------------------------------------------------------------
# Parse .node and .key with python3 (stdlib only; available on Spartan
# login + compute nodes). Also grab .litellm_port so the tunnel doesn't
# have to guess.
# ----------------------------------------------------------------------

_qwen_parsed="$(python3 - "${_qwen_disc}" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception as exc:
    sys.stderr.write(f"[qwen-endpoint] FATAL: cannot parse {sys.argv[1]}: {exc!r}\n")
    sys.exit(1)
node = d.get("node") or ""
if node in ("", "null", None):
    sys.stderr.write(f"[qwen-endpoint] FATAL: {sys.argv[1]} missing/empty .node\n")
    sys.exit(1)
# The litellm master_key is a STATIC constant (never rotates); an empty
# .key here is a CONFIG error, not transient. Assert it BEFORE we export
# CLEW_VLLM_TOKEN so the solver is NEVER launched with an empty token
# (2026-07-03 scitex-hpc: root cause of the cohort-B empty-token FATAL +
# 390x retry storm was a racy/stale sticky file — GPFS is the SSoT here).
key = d.get("key") or ""
if key in ("", "null", None):
    sys.stderr.write(f"[qwen-endpoint] FATAL: {sys.argv[1]} missing/empty .key\n")
    sys.exit(1)
# Strip trailing FQDN suffix so ssh -L accepts a short name (matches the
# tunnel script's assumption).
short = node.split(".", 1)[0]
port = d.get("litellm_port") or 4000
print(f"{short}\t{port}\t{key}")
PY
)" || exit 1

_qwen_host="$(printf '%s' "${_qwen_parsed}" | awk -F'\t' '{print $1}')"
_qwen_port="$(printf '%s' "${_qwen_parsed}" | awk -F'\t' '{print $2}')"
_qwen_key="$(printf '%s' "${_qwen_parsed}" | awk -F'\t' '{print $3}')"

if [ -z "${_qwen_host}" ] || [ -z "${_qwen_port}" ]; then
    echo "[qwen-endpoint] FATAL: parsed empty host/port from ${_qwen_disc}" >&2
    exit 1
fi

# Fail-fast on an empty/"null" token BEFORE we export CLEW_VLLM_TOKEN or
# raise the tunnel. An empty token is a CONFIG error (the master_key is a
# static constant), not transient — so we exit 1 here rather than let the
# solver launch and enter a retry storm against the local proxy.
if [ -z "${_qwen_key}" ] || [ "${_qwen_key}" = "null" ]; then
    echo "[qwen-endpoint] FATAL: Qwen token empty/null from GPFS discovery ${_qwen_disc}." >&2
    echo "[qwen-endpoint]        This is a CONFIG error, not transient — failing fast (no retry storm)." >&2
    echo "[qwen-endpoint]        Check the Qwen job + the discovery file's .key:" >&2
    echo "[qwen-endpoint]          squeue -u \$USER --name=spartan-gpu-h100-qwen" >&2
    echo "[qwen-endpoint]          jq . ${_qwen_disc}" >&2
    exit 1
fi

# ----------------------------------------------------------------------
# Freshness check (informational — don't fail on stale alone; the
# reachability probe is the real gate).
# ----------------------------------------------------------------------

_qwen_mtime_now="$(date +%s)"
_qwen_mtime_file="$(stat -c %Y "${_qwen_disc}" 2>/dev/null || echo 0)"
_qwen_age=$(( _qwen_mtime_now - _qwen_mtime_file ))
if [ "${_qwen_age}" -gt "${CLEW_QWEN_ENDPOINT_STALE_AFTER}" ]; then
    _qwen_age_h=$(( _qwen_age / 3600 ))
    echo "[qwen-endpoint] WARN: discovery file is ${_qwen_age_h}h stale (${_qwen_disc})." >&2
    echo "[qwen-endpoint]       proceeding to reachability probe; will FATAL if the endpoint is actually down." >&2
fi

# ----------------------------------------------------------------------
# Reachability probe. Confirm that http://${_qwen_host}:${_qwen_port}/v1/
# models responds with a JSON body containing our expected model id.
# ----------------------------------------------------------------------

if [ "${CLEW_QWEN_ENDPOINT_PROBE_SKIP}" != "1" ]; then
    _qwen_probe="$(curl -s -m 8 \
        -H "Authorization: Bearer ${_qwen_key}" \
        "http://${_qwen_host}:${_qwen_port}/v1/models" \
        2>/dev/null || true)"
    # NB: capture the FULL body (no `| head`) then truncate in bash.
    # Piping curl into `head -c 400` under `set -o pipefail` makes curl
    # exit 23 (EPIPE) when the /v1/models body exceeds the pipe buffer,
    # which killed the preamble before the tunnel raised (2026-07-04).
    _qwen_probe="${_qwen_probe:0:400}"
    case "${_qwen_probe}" in
        *'"data"'*)
            : # OK — /v1/models returned a data array
            ;;
        *)
            echo "[qwen-endpoint] FATAL: /v1/models at http://${_qwen_host}:${_qwen_port} did not respond as expected." >&2
            echo "[qwen-endpoint]        discovery=${_qwen_disc}" >&2
            echo "[qwen-endpoint]        probe body=${_qwen_probe:-<empty>}" >&2
            echo "[qwen-endpoint] Recovery: check the Qwen server is running:" >&2
            echo "[qwen-endpoint]   squeue -u \$USER --name=spartan-gpu-h100-qwen" >&2
            echo "[qwen-endpoint]   If not: sbatch ~/.scitex/hpc/scripts/spartan-gpu-h100-qwen.sh" >&2
            echo "[qwen-endpoint] To skip this probe (e.g. interactive smoke without net):" >&2
            echo "[qwen-endpoint]   export CLEW_QWEN_ENDPOINT_PROBE_SKIP=1" >&2
            exit 1
            ;;
    esac
fi

# ----------------------------------------------------------------------
# Success: export so the tunnel script + SAC provider block find them.
# The tunnel script uses ${var:=default} for CLEW_LITELLM_HOST — that
# only sets it if UNSET, so an explicit export from us wins.
# ----------------------------------------------------------------------

export CLEW_LITELLM_HOST="${_qwen_host}"
export CLEW_LITELLM_PORT="${_qwen_port}"
export CLEW_VLLM_TOKEN="${_qwen_key}"

echo "[qwen-endpoint] OK — host=${_qwen_host} port=${_qwen_port} (discovery=${_qwen_disc}, age=${_qwen_age}s)"

# EOF
