#!/bin/bash
# scripts/cohorts/_shared/launcher/_poll_guard.sh
#
# Polling-guard loop for the cohort capsule wrapper. Keeps the
# launching bash/SLURM step alive while the SAC --broker-self capsule
# is doing its agentic work, so:
#   - the ssh -fN LiteLLM tunnel (a child of this bash) is NOT reaped
#     by the SLURM step's cgroup cleanup on early exit
#   - the wrapper detects submission.json arrival, capsule death, or
#     timeout and exits with the right code for the array aggregator
#
# The need for this is the SAC #311 --broker-self async return: `sac
# agents start --broker-self --foreground --one-shot` returns rc=0
# the moment the broker acks the spawn (~8 s), NOT when the agent
# completes. Without this guard, the launching bash exits → SLURM
# reaps the tunnel → capsule's later LLM call gets TCP-refused → dies
# silently (verified live on bm172 2026-06-06, diag v2).
#
# Sourceable + testable in isolation. The launcher (spartan_one_capsule.sh)
# sources this file then calls `clew_poll_guard` with the agent name +
# runtime/runs paths. Tests in tests/scripts/cohorts/_shared/launcher/
# stub `apptainer` + heartbeat files + drive the function in a temp env.

# clew_poll_guard <name> <runtime_dir> <claims_path>
#
# Exit codes (compatible with spartan_one_capsule.sh's overall contract):
#   0  submission.json arrived
#   3  capsule died (no apptainer instance + stale heartbeat) without submission
#   4  poll timeout reached without submission
#
# Tunables via env (defaults in [brackets]):
#   CLEW_POLL_INTERVAL_S       [30]    seconds between polls
#   CLEW_POLL_TIMEOUT_S        [1800]  total timeout (30 min default)
#   CLEW_HEARTBEAT_STALE_S     [90]    seconds without heartbeat update
#                                       before declaring death
#   CLEW_APPTAINER_BIN         [apptainer]   path to apptainer binary
#                                              (overrideable for tests)
#   CLEW_MIN_SUBMISSION_MTIME  [0]     unix epoch; a submission.json
#                                       whose mtime is BELOW this value
#                                       is treated as stale (left over
#                                       from a prior run) — the success
#                                       branch ignores it and the loop
#                                       continues. spartan_one_capsule.sh
#                                       exports the run-start ts here so
#                                       a leftover file can't false-
#                                       positive SUCCESS at t+30s (the
#                                       wrong-green bug 2026-06-06).
#                                       Default 0 → no mtime gating
#                                       (backwards compatible).
#
# All filesystem checks are idempotent; the function is safe to call
# multiple times if the launcher is wrapped in a re-entrant outer loop.

clew_poll_guard() {
    local name="${1:?clew_poll_guard: agent name required}"
    local runtime_dir="${2:?clew_poll_guard: runtime_dir required}"
    local claims_path="${3:?clew_poll_guard: claims_path required}"

    local poll_interval_s="${CLEW_POLL_INTERVAL_S:-30}"
    local poll_timeout_s="${CLEW_POLL_TIMEOUT_S:-1800}"
    local heartbeat_stale_s="${CLEW_HEARTBEAT_STALE_S:-90}"
    local apptainer_bin="${CLEW_APPTAINER_BIN:-apptainer}"
    local min_submission_mtime="${CLEW_MIN_SUBMISSION_MTIME:-0}"

    local start now elapsed instances hb_ts hb_age_s submission_mtime
    local stale_warn_logged=0

    echo "[poll_guard] start name=${name} timeout=${poll_timeout_s}s interval=${poll_interval_s}s stale=${heartbeat_stale_s}s min_submission_mtime=${min_submission_mtime}"
    start="$(date +%s)"
    while true; do
        sleep "${poll_interval_s}"
        now="$(date +%s)"
        elapsed=$((now - start))

        # Success — submission landed. Gate by mtime so a leftover file
        # from a prior run on the same path can't false-positive (the
        # wrong-green bug 2026-06-06: poll_guard fired SUCCESS at t+30s
        # on a 9 h-old submission.json, exit 0 with no fresh work done).
        if [ -f "${claims_path}" ]; then
            submission_mtime="$(stat -c %Y "${claims_path}" 2>/dev/null || echo 0)"
            if [ "${submission_mtime}" -ge "${min_submission_mtime}" ]; then
                echo "[poll_guard] SUCCESS submission arrived at t+${elapsed}s: ${claims_path} (mtime=${submission_mtime})"
                return 0
            elif [ "${stale_warn_logged}" -eq 0 ]; then
                # Log the stale-ignore once so the first poll cycle that
                # sees it surfaces what happened, then go quiet.
                echo "[poll_guard] WARN stale submission ignored at t+${elapsed}s: mtime=${submission_mtime} < min_submission_mtime=${min_submission_mtime}"
                stale_warn_logged=1
            fi
        fi

        # Timeout.
        if [ "${elapsed}" -ge "${poll_timeout_s}" ]; then
            echo "[poll_guard] FAILED poll timeout (${poll_timeout_s}s) without submission.json" >&2
            echo "[poll_guard]   runtime: ${runtime_dir}" >&2
            return 4
        fi

        # Death — apptainer instance gone AND heartbeat stale.
        # Match instances by the agent name; older apptainer outputs
        # the name as the first column. grep -c is forgiving of empty
        # output.
        instances="$("${apptainer_bin}" instance list 2>/dev/null \
            | grep -c "^${name} " || true)"
        hb_age_s=999999
        if [ -f "${runtime_dir}/heartbeat.json" ]; then
            hb_ts="$(python3 -c "
import json,sys
try:
    print(int(json.load(open('${runtime_dir}/heartbeat.json'))['ts']))
except Exception:
    print(0)
" 2>/dev/null || echo 0)"
            hb_age_s=$((now - hb_ts))
        fi
        # 60 s grace AFTER start before we believe in death — first
        # heartbeat takes ~30 s on first boot per the SAC runner.
        if [ "${instances}" -eq 0 ] \
           && [ "${hb_age_s}" -gt "${heartbeat_stale_s}" ] \
           && [ "${elapsed}" -gt 60 ]; then
            echo "[poll_guard] FAILED capsule died (instances=0, hb_age=${hb_age_s}s stale) at t+${elapsed}s without submission" >&2
            echo "[poll_guard]   runtime: ${runtime_dir}" >&2
            [ -f "${runtime_dir}/STARTUP_FAILED" ] \
                && echo "[poll_guard]   STARTUP_FAILED present: $(head -1 ${runtime_dir}/STARTUP_FAILED)" >&2
            return 3
        fi

        # Heartbeat line for the SLURM log so progress is visible.
        echo "[poll_guard] t+${elapsed}s instances=${instances} hb_age=${hb_age_s}s"
    done
}

# EOF
