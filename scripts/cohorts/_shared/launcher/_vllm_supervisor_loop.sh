#!/bin/bash
# scripts/cohorts/_shared/launcher/_vllm_supervisor_loop.sh
#
# Inner respawn-loop supervisor for the vLLM + LiteLLM stack on a
# Spartan GPU compute node.
#
# Runs ON the GPU node, inside the step_extern cgroup of an operator-
# allocated GPU SLURM job. Spawns the canonical supervisor_prod.sh
# (which itself launches vllm + litellm with the working stack
# flags) and respawns it if either child dies.
#
# Why this exists: supervisor_prod.sh (the production spawner that
# wires up vllm flags + LiteLLM config) does `wait $VLLM_PID $LITELLM_PID`
# and exits on first child death. For the 49-array cohort run that
# may take ~5h cumulative under %16 concurrency, ONE transient vLLM
# OOM or LiteLLM crash would silently kill the whole serving stack.
# This wrapper detects death + respawns within seconds.
#
# Survivability: this script must itself live in the GPU job's
# step_extern cgroup (NOT a srun-step ephemeral cgroup) so SLURM's
# step reaper doesn't kill it on the inevitable ssh disconnect.
# Caller responsibility — the outer `spartan_vllm_supervisor.sh`
# achieves this via ssh-direct + pam_slurm_adopt (the only proven
# pattern that survives; setsid/nohup alone do NOT — verified live
# 2026-06-06 on spartan-gpgpu171).
#
# Args:
#   $1   SUPERVISOR_PATH  path to the inner supervisor_prod.sh on
#                         the GPU node (default:
#                         $CLEW_VLLM_SUPERVISOR_PATH or
#                         /data/gpfs/projects/punim0264/$USER/paper-scitex-clew/runs/supervisor_prod.sh
#                         — moved off scratch 2026-06-09; scratch is
#                         purged periodically and lost the cohort-A v2
#                         results, so all serving + loop state lives
#                         on GPFS persistent now)
#
# Env (all optional):
#   CLEW_VLLM_RESPAWN_DELAY_S   seconds to wait after child exit
#                               before respawning (default 10).
#                               Anti-thrash; 10s lets transient
#                               GPU/network blips clear without
#                               hammering the OOM-killer.
#   CLEW_VLLM_MAX_RESTARTS      stop respawning after N restarts
#                               (default 100). Guards against
#                               infinite-loop pathology (e.g.
#                               immediate crash on every spawn ->
#                               operator pages instead of CPU burn).
#                               Set to 0 to disable cap.
#   CLEW_VLLM_LOOP_LOG          path to the supervisor-loop's own
#                               log (default
#                               $RUNS/vllm_supervisor_loop.log)
#   CLEW_VLLM_STOP_SENTINEL     path to a file whose existence asks
#                               the loop to exit cleanly between
#                               respawns (default
#                               $RUNS/vllm_supervisor.stop).
#                               Operator: `touch $sentinel` for
#                               graceful shutdown.
#
# Exit codes:
#   0   stop sentinel detected; clean exit
#   2   max restarts reached without successful long-running
#       supervisor; configuration likely broken
#   3   SUPERVISOR_PATH missing or not executable
#
# This script is INTENDED to be backgrounded via nohup by the outer
# spartan_vllm_supervisor.sh, with stdout/stderr going to a known
# log path so the cohort tasks can tail it for diagnostics.

set -uo pipefail

SUPERVISOR_PATH="${1:-${CLEW_VLLM_SUPERVISOR_PATH:-/data/gpfs/projects/punim0264/${USER:-$(id -un)}/paper-scitex-clew/runs/supervisor_prod.sh}}"
case "${SUPERVISOR_PATH}" in
    /data/scratch/*)
        echo "[vllm-loop] FATAL: SUPERVISOR_PATH on scratch (purged): ${SUPERVISOR_PATH}" >&2
        exit 3
        ;;
esac
RESPAWN_DELAY_S="${CLEW_VLLM_RESPAWN_DELAY_S:-10}"
MAX_RESTARTS="${CLEW_VLLM_MAX_RESTARTS:-100}"

if [ ! -x "$SUPERVISOR_PATH" ] && [ ! -f "$SUPERVISOR_PATH" ]; then
    echo "[vllm-loop] FATAL: SUPERVISOR_PATH not found or not executable: $SUPERVISOR_PATH" >&2
    exit 3
fi

# Derive default log + sentinel paths from supervisor_prod.sh's runs
# dir (one level up + named conventionally; no $RUNS env required).
SUP_DIR="$(dirname "$SUPERVISOR_PATH")"
LOOP_LOG="${CLEW_VLLM_LOOP_LOG:-${SUP_DIR}/vllm_supervisor_loop.log}"
STOP_SENTINEL="${CLEW_VLLM_STOP_SENTINEL:-${SUP_DIR}/vllm_supervisor.stop}"

# Open the loop log append-mode + send all subsequent stdout/stderr
# there. Caller may also tee to console (the outer script does).
exec >> "$LOOP_LOG" 2>&1
echo "[vllm-loop] $(date -Iseconds) starting respawn loop"
echo "[vllm-loop]   supervisor=$SUPERVISOR_PATH"
echo "[vllm-loop]   respawn_delay=${RESPAWN_DELAY_S}s"
echo "[vllm-loop]   max_restarts=$MAX_RESTARTS (0=unlimited)"
echo "[vllm-loop]   stop_sentinel=$STOP_SENTINEL"
echo "[vllm-loop]   cgroup: $(cat /proc/self/cgroup 2>/dev/null | head -1)"
echo "[vllm-loop]   pid=$$"

# Pre-clean any stale sentinel so a previous graceful-stop doesn't
# auto-exit a fresh launch.
if [ -f "$STOP_SENTINEL" ]; then
    echo "[vllm-loop] removing stale stop sentinel from prior run"
    rm -f "$STOP_SENTINEL" 2>/dev/null || true
fi

restarts=0
while true; do
    if [ -f "$STOP_SENTINEL" ]; then
        echo "[vllm-loop] stop sentinel $STOP_SENTINEL detected; clean exit at $(date -Iseconds)"
        exit 0
    fi

    if [ "$MAX_RESTARTS" -gt 0 ] && [ "$restarts" -ge "$MAX_RESTARTS" ]; then
        echo "[vllm-loop] FATAL: max_restarts=$MAX_RESTARTS exceeded; giving up at $(date -Iseconds)" >&2
        echo "[vllm-loop]   page the operator; the stack is probably misconfigured" >&2
        exit 2
    fi

    started_at=$(date +%s)
    echo "[vllm-loop] launching supervisor (attempt $((restarts + 1)), at $(date -Iseconds))"
    bash "$SUPERVISOR_PATH"
    rc=$?
    elapsed=$(( $(date +%s) - started_at ))
    echo "[vllm-loop] supervisor exited rc=$rc after ${elapsed}s at $(date -Iseconds)"

    # Bonus heuristic: if the supervisor died within 30s, this is
    # almost certainly a config/GPU bug, not a transient. Log
    # loudly + still respawn (the cap will trip if it's persistent).
    if [ "$elapsed" -lt 30 ]; then
        echo "[vllm-loop] WARN: short-lived supervisor ($elapsed s); likely a config bug" >&2
    fi

    restarts=$((restarts + 1))
    sleep "$RESPAWN_DELAY_S"
done

# unreachable
