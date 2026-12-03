#!/bin/bash
# scripts/clew_solvers.sh
#
# Vendored 2026-05-31 from the operator's scratch wrapper
# ``$CLEW_RUNS_SCRATCH/clew_solvers_bm175.sh``.  Drives ``clew_real_runner.py``
# across both arms (scitex / plain) for a given cohort against an already-up
# vLLM+LiteLLM engine.
#
# All knobs are env-overridable so the same script works for the operator's
# live cohort-B batch AND for fresh sampled runs on cohort A/C.
#
# Env knobs (defaults preserve the operator's bm175 invocation):
#   CLEW_ENGINE_URL   default: http://spartan-gpgpu011:4000   (live operator engine)
#   CLEW_RUNS_SCRATCH default: /data/scratch/projects/punim0264/$USER
#   CLEW_RUNNER_PY    default: $(dirname "$0")/clew_real_runner.py
#   COHORT            default: B                              (kept for back-compat)
#   ARMS              default: "scitex plain"  (whitespace- or comma-separated)
#   PARALLEL          default: 8
#   TIMEOUT           default: 1800
#   CAPSULES          optional CSV; if set, passed as --capsules
#   LIMIT             optional int; if set, passed as --limit
#
# Usage:
#   bash scripts/clew_solvers.sh                            # cohort B, both arms
#   COHORT=A bash scripts/clew_solvers.sh                   # cohort A
#   CAPSULES=bix-3,bix-10 bash scripts/clew_solvers.sh      # only those capsules
#   bash scripts/clew_solvers.sh --help                     # print this help and exit
#
# Node path is LOAD-BEARING: the user-local
# ``/home/ywatanabe/.local/nodejs/bin`` ships a self-contained Node that has
# libicui18n.so.71; the cluster nodejs module does not, and silently produces
# 0-claim runs.  Documented in ``clew_engine_only.sbatch``.

set -uo pipefail

# ---- help ----------------------------------------------------------------
case "${1:-}" in
  -h|--help)
    sed -n '1,40p' "$0" | sed -n '/^#/p' | sed 's/^# \{0,1\}//'
    exit 0
    ;;
esac

# ---- knobs ---------------------------------------------------------------
SCR_DEFAULT="/data/scratch/projects/punim0264/${USER:-unknown}"
SCR="${CLEW_RUNS_SCRATCH:-$SCR_DEFAULT}"
export CLEW_RUNS_SCRATCH="$SCR"

THIS_DIR="$(cd "$(dirname "$0")" && pwd)"
RUNNER_PY="${CLEW_RUNNER_PY:-$THIS_DIR/clew_real_runner.py}"

COHORT="${COHORT:-B}"
ARMS_RAW="${ARMS:-scitex plain}"
PARALLEL="${PARALLEL:-8}"
TIMEOUT="${TIMEOUT:-1800}"

# Engine URL: env wins; default matches the operator's live engine on bm175.
export CLEW_ENGINE_URL="${CLEW_ENGINE_URL:-http://spartan-gpgpu011:4000}"

# ---- node path (load-bearing) -------------------------------------------
# The user-local node is self-contained (includes libicui18n.so.71). The
# module-node lacks ICU and silently 0-claims. Prefer the user-local node
# if present; fall back to module otherwise. Verbatim from bm175 wrapper.
export PATH=/home/ywatanabe/.local/nodejs/bin:/home/ywatanabe/.npm-global/bin:$PATH

# Caches under scratch (avoid filling $HOME during long batches).
export UV_CACHE_DIR="$SCR/.uv-cache"
export XDG_CACHE_HOME="$SCR/.xdg-cache"

# Activate vllm-venv if present (operator workflow); harmless on other hosts.
# shellcheck disable=SC1091
source "$SCR/vllm-venv/bin/activate" 2>/dev/null || true

log(){ echo "[$(date +%T)] $*"; }

log "SOLVER NODE=$(hostname) engine=$CLEW_ENGINE_URL cohort=$COHORT"
log "node=$(command -v node || echo NONE) ver=$(node --version 2>&1 | head -1) claude=$(command -v claude || echo NONE)"
log "preflight claude --version: $(claude --version 2>&1 | head -1)"

curl -sf --max-time 10 "$CLEW_ENGINE_URL/health/liveliness" >/dev/null 2>&1 \
  && log "engine reachable" \
  || { log "!! engine UNREACHABLE — abort"; exit 1; }

# ---- normalize arms list -------------------------------------------------
# Accept both comma- and whitespace-separated.
ARMS_NORMALIZED="${ARMS_RAW//,/ }"
read -r -a ARMS_LIST <<< "$ARMS_NORMALIZED"

# ---- assemble optional flags --------------------------------------------
EXTRA_FLAGS=()
if [ -n "${CAPSULES:-}" ]; then EXTRA_FLAGS+=(--capsules "$CAPSULES"); fi
if [ -n "${LIMIT:-}" ]; then EXTRA_FLAGS+=(--limit "$LIMIT"); fi

# ---- run each arm --------------------------------------------------------
for arm in "${ARMS_LIST[@]}"; do
  [ -z "$arm" ] && continue
  log ">>> ARM $arm (cohort $COHORT, parallel $PARALLEL, timeout ${TIMEOUT}s)"
  LOG_FILE="$SCR/clew_batch_${arm}.log"
  python3 "$RUNNER_PY" \
    --cohort "$COHORT" \
    --arm "$arm" \
    --parallel "$PARALLEL" \
    --timeout "$TIMEOUT" \
    --engine "$CLEW_ENGINE_URL" \
    "${EXTRA_FLAGS[@]}" \
    >> "$LOG_FILE" 2>&1
  rc=$?
  log ">>> ARM $arm exit=$rc (log: $LOG_FILE)"
done

log "=== ALL ARMS DONE (cohort=$COHORT arms='${ARMS_LIST[*]}') ==="
