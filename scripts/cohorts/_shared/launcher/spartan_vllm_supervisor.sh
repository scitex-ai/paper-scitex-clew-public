#!/bin/bash
# scripts/cohorts/_shared/launcher/spartan_vllm_supervisor.sh
#
# OUTER launcher (runs on operator-laptop or any host with ssh access
# to spartan-login1) — durably brings up the vLLM + LiteLLM serving
# stack on a GPU compute node and supervises it across SLURM-step
# boundaries.
#
# Why this exists (lead msg ff6b6953, 2026-06-06): the 49-array
# cohort run takes ~5h cumulative under %16 concurrency. If the
# vLLM process dies mid-run, every in-flight capsule's LLM call
# fails TCP-refused and the capsules silently die. Previous attempts
# at "durable vLLM" via `setsid nohup vllm serve & disown` did NOT
# survive — verified live 2026-06-06: SLURM's step cgroup reaps
# everything spawned in a srun-step the moment the step ends,
# regardless of detach mechanism. The ONLY pattern that survives is
# spawning the process in the job's step_extern cgroup (which lives
# for the entire job duration, not the srun-step). pam_slurm_adopt
# attaches an ssh login to step_extern automatically — so ssh-direct
# in, spawn the supervisor, then disconnect: the supervisor stays
# alive in step_extern for the rest of the job. Combined with an
# inner respawn-loop (_vllm_supervisor_loop.sh) that respawns vllm
# + litellm on transient death, the stack survives the full job
# lifetime.
#
# Two-layer architecture:
#   OUTER (this script, runs anywhere with ssh to spartan):
#     - Discovers the operator's existing GPU job (or accepts as arg)
#     - ssh-direct's into the GPU compute node via ProxyCommand to
#       spartan-login1. pam_slurm_adopt attaches to step_extern.
#     - Launches the INNER loop, backgrounded, disconnects, returns.
#
#   INNER (_vllm_supervisor_loop.sh, runs on GPU node in step_extern):
#     - Runs the canonical supervisor_prod.sh in a `while true` loop
#     - Respawns vllm + litellm if either dies (with anti-thrash delay)
#     - Stop-sentinel for clean shutdown ($CLEW_VLLM_STOP_SENTINEL)
#     - Caps total restarts ($CLEW_VLLM_MAX_RESTARTS, default 100)
#
# Args:
#   $1   GPU_NODE   (e.g. spartan-gpgpu171; if empty, auto-discover
#                    via `squeue -h -u $USER -o "%R" -t R`).
#
# Env (optional):
#   CLEW_SPARTAN_USER       SSH user on spartan (default ywatanabe)
#   CLEW_SPARTAN_IDENTITY   SSH identity file path (default
#                           $HOME/.ssh/id_rsa)
#   CLEW_SPARTAN_LOGIN      login bastion hostname (default
#                           spartan-login1.hpc.unimelb.edu.au)
#   CLEW_VLLM_SUPERVISOR_PATH   path on GPU node to supervisor_prod.sh
#                               (default /data/scratch/.../runs/supervisor_prod.sh)
#   CLEW_VLLM_LOOP_PATH         path on GPU node to _vllm_supervisor_loop.sh
#                               (default /tmp/_vllm_supervisor_loop.sh —
#                               scp'd in by this script)
#
# Exit codes:
#   0  loop launched successfully + ssh disconnected (loop runs in
#      step_extern; status with `--status` arg or by reading state.json)
#   1  GPU_NODE missing + auto-discovery found 0 or >1 candidate jobs
#   2  ssh connect failed (bad credentials / node down)
#   3  scp of loop script failed
#   4  loop launch failed (supervisor_prod.sh not present on node)
#
# Usage:
#   bash spartan_vllm_supervisor.sh                  # auto-discover GPU node
#   bash spartan_vllm_supervisor.sh spartan-gpgpu171 # explicit node
#
# Subcommands:
#   bash spartan_vllm_supervisor.sh --status [NODE]   # tail loop log + state.json
#   bash spartan_vllm_supervisor.sh --stop [NODE]     # touch stop-sentinel for graceful shutdown
#
# This script is IDEMPOTENT — running it when a supervisor loop is
# already alive on the node is a no-op (warning printed, exit 0).

set -uo pipefail

CLEW_SPARTAN_USER="${CLEW_SPARTAN_USER:-ywatanabe}"
CLEW_SPARTAN_IDENTITY="${CLEW_SPARTAN_IDENTITY:-$HOME/.ssh/id_rsa}"
CLEW_SPARTAN_LOGIN="${CLEW_SPARTAN_LOGIN:-spartan-login1.hpc.unimelb.edu.au}"
CLEW_KNOWN_HOSTS="${CLEW_SPARTAN_KNOWN_HOSTS:-/tmp/clew-known-hosts}"
CLEW_VLLM_LOOP_PATH_REMOTE="${CLEW_VLLM_LOOP_PATH:-/tmp/_vllm_supervisor_loop.sh}"

# Self-discovery: where this script lives + sibling loop script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOOP_SCRIPT_LOCAL="${SCRIPT_DIR}/_vllm_supervisor_loop.sh"

# SSH option blob (shared across all ssh/scp calls in this script).
# Critical bits:
#   - ControlPath=none: don't try to bind a control socket (the
#     default $HOME/.ssh/.control:... is read-only inside the SAC SIF)
#   - User=<user>: explicit; bare `ssh` in non-login shells inherits
#     the wrong user otherwise
#   - IdentityFile + IdentitiesOnly: pin the key explicitly
#   - StrictHostKeyChecking=accept-new + UserKnownHostsFile: don't
#     prompt + persist accepted keys to a writable path
#   - ProxyCommand: hop via login1 (compute nodes not directly
#     reachable from outside)
SSH_OPTS=(
    -o ControlPath=none
    -o "User=${CLEW_SPARTAN_USER}"
    -o "IdentityFile=${CLEW_SPARTAN_IDENTITY}"
    -o IdentitiesOnly=yes
    -o StrictHostKeyChecking=accept-new
    -o "UserKnownHostsFile=${CLEW_KNOWN_HOSTS}"
    -o ConnectTimeout=10
    -o RequestTTY=no
)

# Proxy ssh used by inner ProxyCommand for compute-node hops.
PROXY_CMD="ssh -o ControlPath=none -o User=${CLEW_SPARTAN_USER} -o IdentityFile=${CLEW_SPARTAN_IDENTITY} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=${CLEW_KNOWN_HOSTS} -W %h:%p ${CLEW_SPARTAN_LOGIN}"

_run_remote() {
    # _run_remote <node> <cmd-string>
    local node="$1"; shift
    ssh "${SSH_OPTS[@]}" -o "ProxyCommand=${PROXY_CMD}" "$node" "$@"
}

_scp_to_remote() {
    # _scp_to_remote <local_path> <node>:<remote_path>
    scp "${SSH_OPTS[@]}" -o "ProxyCommand=${PROXY_CMD}" "$1" "$2"
}

_auto_discover_node() {
    # Returns the GPU compute node of the user's single running job,
    # or empty (with stderr warning) if 0 or >1 candidates.
    local nodes
    nodes=$(ssh "${SSH_OPTS[@]}" "${CLEW_SPARTAN_LOGIN}" \
        "squeue -h -u ${CLEW_SPARTAN_USER} -o '%R' -t R 2>/dev/null | grep -v '^(' | sort -u" \
        2>/dev/null)
    local count
    count=$(echo "$nodes" | grep -c .)
    if [ "$count" -eq 0 ]; then
        echo "[vllm-sup] auto-discover: no running GPU job for ${CLEW_SPARTAN_USER}" >&2
        return 1
    elif [ "$count" -gt 1 ]; then
        echo "[vllm-sup] auto-discover: $count running jobs found, pass GPU_NODE explicitly:" >&2
        echo "$nodes" >&2
        return 1
    fi
    echo "$nodes" | tr -d '\n'
}

# --------------------------------------------------------------------
# Subcommands: --status / --stop
# --------------------------------------------------------------------
if [ "${1:-}" = "--status" ]; then
    NODE="${2:-$(_auto_discover_node)}"
    if [ -z "$NODE" ]; then exit 1; fi
    echo "[vllm-sup] status for $NODE"
    _run_remote "$NODE" 'echo === state ===; cat /data/gpfs/projects/punim0264/'"${CLEW_SPARTAN_USER}"'/paper-scitex-clew/runs/state_prod.json 2>/dev/null; echo === loop log tail ===; tail -20 /data/gpfs/projects/punim0264/'"${CLEW_SPARTAN_USER}"'/paper-scitex-clew/runs/vllm_supervisor_loop.log 2>/dev/null; echo === procs ===; pgrep -af "vllm serve|litellm|_vllm_supervisor_loop|supervisor_prod" 2>/dev/null | head -10'
    exit 0
fi

if [ "${1:-}" = "--stop" ]; then
    NODE="${2:-$(_auto_discover_node)}"
    if [ -z "$NODE" ]; then exit 1; fi
    echo "[vllm-sup] graceful stop for $NODE: touching stop sentinel"
    _run_remote "$NODE" 'touch /data/gpfs/projects/punim0264/'"${CLEW_SPARTAN_USER}"'/paper-scitex-clew/runs/vllm_supervisor.stop && echo sentinel-set'
    echo "[vllm-sup] sentinel set; loop will exit between respawns. To force-kill, ssh in + pkill -9."
    exit 0
fi

# --------------------------------------------------------------------
# Main: bring up the supervisor loop on the GPU node
# --------------------------------------------------------------------
GPU_NODE="${1:-}"
if [ -z "$GPU_NODE" ]; then
    GPU_NODE="$(_auto_discover_node)"
    if [ -z "$GPU_NODE" ]; then
        echo "[vllm-sup] FATAL: GPU_NODE required (pass as arg or run on a host with a single SLURM job)" >&2
        exit 1
    fi
    echo "[vllm-sup] auto-discovered GPU_NODE=$GPU_NODE"
fi

if [ ! -f "${LOOP_SCRIPT_LOCAL}" ]; then
    echo "[vllm-sup] FATAL: loop script not found at ${LOOP_SCRIPT_LOCAL}" >&2
    echo "[vllm-sup]   this script must be invoked from its repo location next to _vllm_supervisor_loop.sh" >&2
    exit 4
fi

echo "[vllm-sup] $(date -Iseconds) bringing up vllm supervisor on $GPU_NODE"

# Test ssh connectivity with a cheap probe.
if ! _run_remote "$GPU_NODE" 'echo connectivity-OK; cat /proc/self/cgroup 2>/dev/null | head -1' 2>&1 | head -3; then
    echo "[vllm-sup] FATAL: ssh-direct to $GPU_NODE failed; check credentials + node availability" >&2
    exit 2
fi

# Idempotency check — if a loop is already running, no-op.
EXISTING_LOOP_PID=$(_run_remote "$GPU_NODE" 'pgrep -f _vllm_supervisor_loop.sh 2>/dev/null | head -1' 2>/dev/null || true)
if [ -n "$EXISTING_LOOP_PID" ]; then
    echo "[vllm-sup] supervisor loop already alive on $GPU_NODE (pid=$EXISTING_LOOP_PID); no-op"
    echo "[vllm-sup] use --status to inspect, --stop to gracefully shut down"
    exit 0
fi

# scp the loop script in (it lives in /tmp on the remote; survives
# job for the step_extern cgroup's lifetime).
echo "[vllm-sup] scp'ing loop script to $GPU_NODE:$CLEW_VLLM_LOOP_PATH_REMOTE"
if ! _scp_to_remote "${LOOP_SCRIPT_LOCAL}" "${GPU_NODE}:${CLEW_VLLM_LOOP_PATH_REMOTE}"; then
    echo "[vllm-sup] FATAL: scp of loop script failed" >&2
    exit 3
fi
_run_remote "$GPU_NODE" "chmod +x $CLEW_VLLM_LOOP_PATH_REMOTE"

# Launch the loop via nohup + disown, backgrounded. We're in
# step_extern (pam_slurm_adopt), so the loop survives our ssh
# disconnect for the job's lifetime.
echo "[vllm-sup] launching loop"
_run_remote "$GPU_NODE" "
    nohup bash $CLEW_VLLM_LOOP_PATH_REMOTE > /dev/null 2>&1 < /dev/null &
    LOOP_PID=\$!
    disown \$LOOP_PID 2>/dev/null || true
    echo loop-pid=\$LOOP_PID
    sleep 5
    if kill -0 \$LOOP_PID 2>/dev/null; then
        echo loop-alive-at-t5
        echo cgroup=\$(cat /proc/\$LOOP_PID/cgroup 2>/dev/null | head -1)
    else
        echo loop-DEAD-at-t5
        tail -20 /data/gpfs/projects/punim0264/${CLEW_SPARTAN_USER}/paper-scitex-clew/runs/vllm_supervisor_loop.log 2>/dev/null
        exit 1
    fi
"
LAUNCH_RC=$?
if [ $LAUNCH_RC -ne 0 ]; then
    echo "[vllm-sup] FATAL: loop launch failed (rc=$LAUNCH_RC)" >&2
    exit 4
fi

echo "[vllm-sup] $(date -Iseconds) loop launched; ssh disconnecting now"
echo "[vllm-sup] vllm+litellm will be live in ~30-60s (model load)"
echo "[vllm-sup] verify: bash $0 --status $GPU_NODE"
echo "[vllm-sup] stop:   bash $0 --stop $GPU_NODE"
exit 0
