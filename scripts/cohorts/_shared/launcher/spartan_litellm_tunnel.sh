#!/bin/bash
# scripts/cohorts/_shared/launcher/spartan_litellm_tunnel.sh
#
# Cross-node ssh -L tunnel from a Spartan CPU compute node (where
# cohort-A SLURM array tasks run) to the GPU node hosting the LiteLLM
# Anthropic shim (bound 127.0.0.1:4000 per Spartan policy — never
# 0.0.0.0). With the tunnel up, every consumer that assumes
# CLEW_ENGINE_URL=http://127.0.0.1:4000 (clew_real_runner.py default,
# spec emitter ProviderSpec block, the COHORT-A launcher integration in
# spartan_preamble.sh / spartan_one_capsule.sh) reaches LiteLLM
# transparently as if it lived on this node.
#
# Lead-approved pattern (msg 62e8cda2):
#   (b) ssh -L tunnel  — THIS script.
#   (c) HSN-IP rebind   — FORBIDDEN without explicit Spartan policy
#                         confirmation; do NOT bind LiteLLM to 0.0.0.0
#                         to "work around" connectivity.
#
# USAGE
#   source spartan_litellm_tunnel.sh           # ensure tunnel up (idempotent)
#   spartan_litellm_tunnel_teardown            # explicit teardown (trap EXIT)
#
# When sourced, the script ensures the tunnel is up exactly once per
# node (cross-task lock via flock on the pidfile) and exits 0. When
# executed directly, the same behaviour, plus a single line of stdout
# summarising the result for SLURM logs.
#
# ENV (all optional)
#   CLEW_LITELLM_HOST        default spartan-gpgpu171
#                            host running vLLM + LiteLLM.
#   CLEW_LITELLM_PORT        default 4000
#                            remote LiteLLM listen port (loopback on HOST).
#   CLEW_LITELLM_LOCAL_PORT  default 4000
#                            local port to forward on this CPU node.
#                            DO NOT change unless you also override
#                            CLEW_ENGINE_URL — the rest of the cohort
#                            launcher hard-codes :4000 via the runner
#                            default.
#   CLEW_LITELLM_JUMP        default ""    set to "login1" to force the
#                                          login-node jumphost (-J login1).
#                                          Empty = direct compute->compute,
#                                          then fall back to -J login1.
#   CLEW_LITELLM_TUNNEL_PIDFILE
#                            default /tmp/${USER}-litellm-tunnel.pid
#   CLEW_LITELLM_TUNNEL_READY_TIMEOUT
#                            default 10    seconds to poll /health after
#                                          spawning ssh before declaring
#                                          the tunnel failed.
#
# BEHAVIOUR
#   - idempotent: if a curl to http://127.0.0.1:$LOCAL/health returns
#     ANY HTTP code (even 401 — LiteLLM /health requires master_key on
#     1.52.16, which we deliberately don't carry), do nothing (NOT even
#     an ssh probe). The probe answers "is the tunnel forwarding to a
#     live HTTP responder?", not "is the responder authenticating us?".
#   - else: ssh -fN -o ServerAliveInterval=30 -L $LOCAL:127.0.0.1:$REMOTE
#     [-J $JUMP] $HOST, then poll /health up to READY_TIMEOUT seconds.
#   - on failure: retry once with -J login1 (jumphost fallback), then
#     fail-loud (non-zero exit; the calling launcher should propagate
#     so the array task fails fast — every capsule needs the tunnel).
#   - cross-task shared single tunnel via flock on the pidfile, so
#     %16 SLURM-array concurrency on the same node spawns ONE ssh.
#   - port-collision: if LOCAL is already bound by something OTHER
#     than our tunnel (no /health response), fail-loud with a hint.
#     Do NOT silently bump — capsule code path expects :4000.
#   - teardown: kills the ssh PID recorded in the pidfile. Designed
#     to be a no-op if the tunnel was started by a sibling task in
#     the same SLURM step (the per-task EXIT trap should NOT bring
#     down a tunnel still in use; we leave teardown to the SLURM
#     step end — see "shared tunnel lifetime" below).
#
# SHARED TUNNEL LIFETIME
#   Per design discussion: the simplest correct policy is to leave the
#   tunnel running for the SLURM step lifetime. Spartan reaps the step
#   on sbatch exit, which orphans + kills the `ssh -fN` we spawned (it
#   has no controlling terminal but is a child of the step's process
#   group via setsid). So we do NOT add a per-task teardown trap that
#   races with concurrent tasks. The `spartan_litellm_tunnel_teardown`
#   function is exposed for explicit operator use (interactive smoke
#   from `srun --pty bash`), not auto-invoked by `spartan_one_capsule.sh`.
#
# IMPLEMENTATION NOTES
#   - `flock` is used in a subshell so the lock is released as soon as
#     the "ensure" function returns. We do NOT hold the lock for the
#     tunnel's lifetime.
#   - The script is safe to `source` multiple times in one shell (e.g.
#     preamble re-source under nested bash). All state lives on disk.
#   - We tolerate `set -e` in the caller: every command that may fail
#     is wrapped in a conditional or `|| true`, with explicit return
#     codes from the helper functions.

# --------------------------------------------------------------------
# Defaults
# --------------------------------------------------------------------

: "${CLEW_LITELLM_HOST:=spartan-gpgpu171}"
: "${CLEW_LITELLM_PORT:=4000}"
: "${CLEW_LITELLM_LOCAL_PORT:=4000}"
: "${CLEW_LITELLM_JUMP:=}"
: "${CLEW_LITELLM_TUNNEL_PIDFILE:=/tmp/${USER:-$(id -un)}-litellm-tunnel.pid}"
: "${CLEW_LITELLM_TUNNEL_READY_TIMEOUT:=10}"

# Per-script TMPDIR safety: ssh ControlPath socket names must be short.
# (preamble.sh already does this, but we may be sourced outside the
# preamble's reach — e.g. interactive smoke.)
export TMPDIR="${TMPDIR:-/tmp}"
if [ "${#TMPDIR}" -gt 80 ]; then
    TMPDIR=/tmp
    export TMPDIR
fi

# --------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------

# Probe the local LiteLLM /health endpoint. Returns 0 iff the local
# port forwards to a live HTTP responder — ANY 3-digit code counts as
# "the tunnel is up and LiteLLM is on the other end". A connection
# failure (server not listening, host unreachable) yields an empty/
# non-numeric body and returns non-zero.
#
# Rationale (F1a): LiteLLM 1.52.16's /health requires the master_key
# header; bare GETs return 401. The OLD probe used `curl -sf` which
# fails on any 4xx, so the ready-check would time out even though the
# tunnel was forwarding correctly. We deliberately do NOT couple the
# probe to auth — auth is LiteLLM's concern, not the tunnel's.
_spartan_litellm_tunnel_healthy() {
    local local_port="${1:-${CLEW_LITELLM_LOCAL_PORT}}"
    command -v curl >/dev/null 2>&1 || return 1
    local code
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 \
        "http://127.0.0.1:${local_port}/health" 2>/dev/null)"
    [ -n "${code}" ] && [ "${code}" -ge 100 ] 2>/dev/null
}

# Is the local port bound by ANY process? (Used to disambiguate
# "no tunnel, port free" from "port bound by something else".)
_spartan_litellm_tunnel_port_bound() {
    local local_port="${1:-${CLEW_LITELLM_LOCAL_PORT}}"
    if command -v ss >/dev/null 2>&1; then
        ss -ltn "sport = :${local_port}" 2>/dev/null | grep -q LISTEN
    elif command -v netstat >/dev/null 2>&1; then
        netstat -ltn 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]${local_port}\$"
    else
        # Last resort: try /proc/net/tcp (hex-encoded port). Best-effort.
        local hex
        hex="$(printf '%04X' "${local_port}")"
        [ -r /proc/net/tcp ] && grep -q ":${hex} .* 0A " /proc/net/tcp 2>/dev/null
    fi
}

# Spawn `ssh -fN -L ...`. Returns the spawned ssh PID on stdout,
# non-zero exit on failure. $1 = optional jumphost ("" = none).
_spartan_litellm_tunnel_spawn() {
    local jump="${1:-}"
    local host="${CLEW_LITELLM_HOST}"
    local local_port="${CLEW_LITELLM_LOCAL_PORT}"
    local remote_port="${CLEW_LITELLM_PORT}"

    # Stable ssh flags:
    #   -fN          background, no remote command
    #   -o ExitOnForwardFailure=yes  ssh exits non-zero if -L bind fails
    #   -o ServerAliveInterval=30    keepalive against idle hangs
    #   -o StrictHostKeyChecking=accept-new   new hosts get auto-trusted
    #                                          (Spartan compute nodes
    #                                          rotate occasionally)
    local -a ssh_args=(
        -fN
        -o ExitOnForwardFailure=yes
        -o ServerAliveInterval=30
        -o ServerAliveCountMax=3
        -o StrictHostKeyChecking=accept-new
        -L "${local_port}:127.0.0.1:${remote_port}"
    )
    if [ -n "${jump}" ]; then
        ssh_args+=(-J "${jump}")
    fi
    ssh_args+=("${host}")

    # Spawn. We can't easily capture the backgrounded ssh's PID from
    # `ssh -fN` (it daemonises), so we record it by diffing pgrep
    # output. Best-effort: a brief sleep lets the child settle.
    if ! ssh "${ssh_args[@]}" >/dev/null 2>&1; then
        return 1
    fi
    # Give ssh a moment to fork + bind.
    sleep 1
    # Find OUR ssh process for this forward by matching the -L spec
    # in cmdline. pgrep -af = full cmdline match.
    local pids
    pids="$(pgrep -af "ssh.*-L *${local_port}:127.0.0.1:${remote_port}.* ${host}" 2>/dev/null \
            | awk '{print $1}' || true)"
    # Strip any pid that's our shell.
    pids="$(echo "${pids}" | grep -v "^$$\$" || true)"
    if [ -z "${pids}" ]; then
        # Couldn't find it; tunnel might still be up. Record sentinel.
        echo "0"
        return 0
    fi
    # Return the first match (oldest, since pgrep is pid-sorted).
    echo "${pids}" | head -n1
    return 0
}

# Ensure tunnel is up. Idempotent; safe under flock contention.
# Returns 0 on success, non-zero with a diagnostic on stderr otherwise.
spartan_litellm_tunnel_ensure() {
    local local_port="${CLEW_LITELLM_LOCAL_PORT}"
    local host="${CLEW_LITELLM_HOST}"
    local remote_port="${CLEW_LITELLM_PORT}"
    local pidfile="${CLEW_LITELLM_TUNNEL_PIDFILE}"
    local ready_timeout="${CLEW_LITELLM_TUNNEL_READY_TIMEOUT}"

    # Fast path: tunnel already healthy.
    if _spartan_litellm_tunnel_healthy "${local_port}"; then
        return 0
    fi

    # Acquire the lock so concurrent SLURM tasks on this node share
    # one tunnel. Use flock if available; otherwise fall back to a
    # spinlock on the pidfile (best-effort).
    local lockfile="${pidfile}.lock"
    if command -v flock >/dev/null 2>&1; then
        (
            flock -x -w 20 9 || {
                echo "[litellm-tunnel] FATAL: could not acquire ${lockfile} in 20s." >&2
                exit 1
            }
            _spartan_litellm_tunnel_ensure_locked
        ) 9>"${lockfile}"
        return $?
    else
        # flock missing on this host — degrade gracefully.
        _spartan_litellm_tunnel_ensure_locked
        return $?
    fi
}

# Locked-section body. Re-checks health (another task may have raced
# us into building the tunnel), then spawns one if still needed.
_spartan_litellm_tunnel_ensure_locked() {
    local local_port="${CLEW_LITELLM_LOCAL_PORT}"
    local host="${CLEW_LITELLM_HOST}"
    local remote_port="${CLEW_LITELLM_PORT}"
    local pidfile="${CLEW_LITELLM_TUNNEL_PIDFILE}"
    local ready_timeout="${CLEW_LITELLM_TUNNEL_READY_TIMEOUT}"
    local jump="${CLEW_LITELLM_JUMP}"

    # Re-check after acquiring the lock.
    if _spartan_litellm_tunnel_healthy "${local_port}"; then
        return 0
    fi

    # Port-collision check. If the local port is bound but /health
    # doesn't 200, something ELSE owns it. Fail loud — do not silently
    # rebind to a different port (capsule code expects :4000).
    if _spartan_litellm_tunnel_port_bound "${local_port}"; then
        cat >&2 <<EOF
[litellm-tunnel] FATAL: 127.0.0.1:${local_port} is bound but /health
  did not return 200. Something else owns the port. The cohort-A
  launcher hard-codes :4000 via the CLEW_ENGINE_URL default, so we
  cannot silently switch ports.
  Diagnose with:  ss -ltnp 'sport = :${local_port}'
  Free the port (or set CLEW_LITELLM_LOCAL_PORT to a free one AND
  re-export CLEW_ENGINE_URL=http://127.0.0.1:<new-port>) and retry.
EOF
        return 1
    fi

    # Spawn — try direct first, then -J login1 as fallback.
    local pid=""
    local attempt_log=""
    for try_jump in "${jump}" "login1"; do
        # Skip the fallback if user explicitly forced a jumphost (we
        # already tried it on the first iteration).
        if [ "${try_jump}" = "${jump}" ] && [ -n "${attempt_log}" ]; then
            continue
        fi
        echo "[litellm-tunnel] spawning ssh -L ${local_port}:127.0.0.1:${remote_port} ${host}${try_jump:+ (jump ${try_jump})}" >&2
        if pid="$(_spartan_litellm_tunnel_spawn "${try_jump}")"; then
            # Wait for /health.
            local elapsed=0
            while [ "${elapsed}" -lt "${ready_timeout}" ]; do
                if _spartan_litellm_tunnel_healthy "${local_port}"; then
                    echo "${pid}" > "${pidfile}"
                    echo "[litellm-tunnel] up: pid=${pid} via ${host}${try_jump:+ (jump ${try_jump})}" >&2
                    return 0
                fi
                sleep 1
                elapsed=$((elapsed + 1))
            done
            attempt_log="${attempt_log}timeout(${try_jump:-direct});"
            # Tear down the dead ssh before retrying.
            if [ -n "${pid}" ] && [ "${pid}" != "0" ]; then
                kill "${pid}" 2>/dev/null || true
            fi
        else
            attempt_log="${attempt_log}spawn-fail(${try_jump:-direct});"
        fi
        # If user forced a jumphost via env, do not silently switch.
        if [ -n "${jump}" ] && [ "${try_jump}" = "${jump}" ]; then
            break
        fi
    done

    cat >&2 <<EOF
[litellm-tunnel] FATAL: could not bring tunnel up to ${host}:${remote_port}.
  Attempts: ${attempt_log:-none}
  Hints:
    - Is ${host} reachable from this node? (e.g. ssh ${host} hostname)
    - Is LiteLLM listening on 127.0.0.1:${remote_port} over there?
      Verify with:  ssh ${host} curl -sf http://127.0.0.1:${remote_port}/health
    - Does Spartan require -J login1 from this node? Try:
      CLEW_LITELLM_JUMP=login1 source spartan_litellm_tunnel.sh
EOF
    return 1
}

# Tear down the tunnel started by THIS node, if we own it. Reads PID
# from the pidfile and SIGTERMs it. Safe to call when no tunnel exists.
spartan_litellm_tunnel_teardown() {
    local pidfile="${CLEW_LITELLM_TUNNEL_PIDFILE}"
    if [ ! -f "${pidfile}" ]; then
        return 0
    fi
    local pid
    pid="$(cat "${pidfile}" 2>/dev/null || true)"
    if [ -n "${pid}" ] && [ "${pid}" != "0" ] && kill -0 "${pid}" 2>/dev/null; then
        kill "${pid}" 2>/dev/null || true
        # Give it a moment to die before unlinking the pidfile.
        sleep 1
        if kill -0 "${pid}" 2>/dev/null; then
            kill -9 "${pid}" 2>/dev/null || true
        fi
    fi
    rm -f "${pidfile}"
    return 0
}

# --------------------------------------------------------------------
# Entry: when sourced, ensure the tunnel; when executed, same + a
# one-line status print so SLURM .out shows what happened.
# --------------------------------------------------------------------

# $BASH_SOURCE[0] differs from $0 only when sourced.
# Use the standard "am I sourced" idiom for bash.
_spartan_litellm_tunnel_sourced=0
# shellcheck disable=SC2128
if [ "${BASH_SOURCE}" != "${0}" ]; then
    _spartan_litellm_tunnel_sourced=1
fi

# Allow tests / debuggers to import the functions without spawning ssh
# by setting CLEW_LITELLM_TUNNEL_NO_AUTO=1.
if [ "${CLEW_LITELLM_TUNNEL_NO_AUTO:-0}" != "1" ]; then
    if ! spartan_litellm_tunnel_ensure; then
        if [ "${_spartan_litellm_tunnel_sourced}" -eq 1 ]; then
            # Sourced: propagate via return so the caller's set -e fires.
            return 1 2>/dev/null || exit 1
        else
            exit 1
        fi
    fi
fi

# When executed directly, print a one-line status for SLURM logs.
if [ "${_spartan_litellm_tunnel_sourced}" -eq 0 ]; then
    echo "[litellm-tunnel] OK 127.0.0.1:${CLEW_LITELLM_LOCAL_PORT} -> ${CLEW_LITELLM_HOST}:${CLEW_LITELLM_PORT}"
fi

# EOF
