#!/bin/bash
# scripts/cohorts/_shared/launcher/spartan_node_runner.sbatch
#
# Node-mode runner for the cohort-A A/B remainder (operator directive
# 2026-07-11: book ONE fat allocation — 32 cores / 64 GB — and run
# capsules aggressively inside it, instead of drip-feeding 4G array
# elements).
#
# Differences vs spartan_array.sbatch (which this REUSES per capsule):
#   - One SLURM job hosts PAR concurrent capsule workers; memory is a
#     shared 64G pool, so a capsule may spike past the old 4G per-task
#     cgroup cap without being OOM-killed (84 of 161 array tasks died
#     OUT_OF_MEMORY at that cap on 2026-07-11).
#   - The manifest is computed AT JOB START from the ground truth: any
#     capsule whose runs/cohort_a_<arm>/<capsule>/submission/.accepted
#     records gate_skipped=false is skipped. Re-submitting this job is
#     therefore idempotent resume — no failed-index bookkeeping.
#   - GUARANTEED runtime-tree cleanup: each worker traps EXIT and
#     removes runtime/<arm>/task-<idx> whether the capsule succeeded,
#     failed, or timed out. The 2026-07-11 outage was punim0264 hitting
#     its 7M-inode quota because the success-gated cleanup kept every
#     FAILED task's staged venv tree (~178 dead trees).
#
# CANONICAL invocation (from the repo root on Spartan):
#
#   sbatch [--dependency=afterany:<purge-jobid>] \
#          scripts/cohorts/_shared/launcher/spartan_node_runner.sbatch
#
# Knobs (env, via --export=ALL,<K>=<V>):
#   ARMS="scitex plain"  arms to run (default both)
#   PAR=8                concurrent capsule workers
#   LIMIT=0              >0 = only the first N manifest entries (smoke)
#   OLD_ARRAYS="27075532 27075538"  legacy array job ids whose two
#                        still-running tasks must not be clobbered
#SBATCH --job-name=clew-cohort-a-node
#SBATCH --partition=sapphire
#SBATCH --time=24:00:00
#SBATCH --mem=64G
#SBATCH --cpus-per-task=32
#SBATCH --output=runs/cohort_a/slurm/%x_%j.out
#SBATCH --error=runs/cohort_a/slurm/%x_%j.err

set -euo pipefail

ROOT="${PAPER_SCITEX_CLEW_ROOT:-${HOME}/proj/paper-scitex-clew}"
ARRAY_BODY="${ROOT}/scripts/cohorts/_shared/launcher/spartan_array.sbatch"
PUNIM_BASE="${CLEW_PUNIM_BASE:-/data/gpfs/projects/punim0264/${USER:-$(id -un)}/paper-scitex-clew}"

# Node-local staging (STAGE_LOCAL=1, the default): the ephemeral
# per-capsule staging + task-HOME + apptainer-cache tree lives on the
# node's /tmp; ONLY results (CLEW_RUNS) and worker logs touch GPFS.
# punim0264 sat at 7,000,000/7,000,000 inodes on 2026-07-11 — staged
# venv trees on GPFS were the failure mode, not just a leak. /tmp is
# volatile per node, which is exactly right for regenerable staging
# (the /data/scratch ban in the array body is about RESULTS, which no
# longer follow the staging base thanks to the CLEW_RUNS split).
# STAGE_LOCAL=0 restores the old everything-on-GPFS behaviour.
STAGE_LOCAL="${STAGE_LOCAL:-1}"
if [ "${STAGE_LOCAL}" = "1" ]; then
    STAGE_BASE="/tmp/clew-node-${SLURM_JOB_ID:-manual}"
else
    STAGE_BASE="${PUNIM_BASE}"
fi
export STAGE_BASE

# ----------------------------------------------------------------------
# Worker re-entry: bash <this-script> __worker__ <arm> <idx> <capsule>
# Runs ONE capsule by executing the array body with a faked
# SLURM_ARRAY_TASK_ID, then always purges its runtime tree.
# ----------------------------------------------------------------------
if [ "${1:-}" = "__worker__" ]; then
    arm="${2:-}"; idx="${3:-}"; cap="${4:-}"
    # Manifest-line validation: a polluted line (the 27082145 smoke fed
    # a stray driver diagnostic through xargs) must be skipped loudly,
    # never arithmetic-crashed deep inside the array body.
    case "${arm}" in
        scitex|plain) ;;
        *) echo "[node] BAD manifest line skipped: '${arm} ${idx} ${cap}'" >&2; exit 0 ;;
    esac
    case "${idx}" in
        ''|*[!0-9]*) echo "[node] BAD task idx skipped: '${arm} ${idx} ${cap}'" >&2; exit 0 ;;
    esac
    rt="${STAGE_BASE:-${PUNIM_BASE}}/runtime/${arm}/task-${idx}"
    log_base="${PUNIM_BASE}/runs/cohort_a/slurm/node_${SLURM_JOB_ID:-0}_${arm}_task-${idx}"
    cleanup() { rm -rf "${rt}"; }
    trap cleanup EXIT
    if [ -d "${rt}" ]; then
        # A live legacy array task owns this tree — refuse to clobber.
        # (Driver already removed DEAD leftovers; see below. Cannot
        # happen under node-local staging — different filesystem.)
        trap - EXIT
        echo "[node] SKIP arm=${arm} idx=${idx} capsule=${cap}: runtime tree busy (${rt})"
        exit 0
    fi
    echo "[node] start arm=${arm} idx=${idx} capsule=${cap} stage=${rt} at $(date -u +%FT%TZ)"
    set +e
    # CLEW_NO_PROVIDER defaults ON: cohort-A runs on direct Anthropic
    # OAuth. Smoke 27082463 died because the submitting shell lacked
    # the var (the old array wrapper's env used to carry it), so the
    # solver took the provider/LiteLLM path and every request 422'd
    # (system role rejected by the proxy schema). Export
    # CLEW_NO_PROVIDER=0 explicitly for a provider-backed cohort.
    env COHORT="${COHORT:-A}" COHORT_ARM="${arm}" \
        CLEW_NO_PROVIDER="${CLEW_NO_PROVIDER:-1}" \
        CLEW_PUNIM_BASE="${STAGE_BASE:-${PUNIM_BASE}}" \
        CLEW_RUNS="${PUNIM_BASE}/runs" \
        SLURM_ARRAY_TASK_ID="${idx}" SLURM_ARRAY_TASK_COUNT=90 \
        timeout 7200 bash "${ARRAY_BODY}" \
        > "${log_base}.out" 2> "${log_base}.err"
    rc=$?
    set -e
    echo "[node] done arm=${arm} idx=${idx} capsule=${cap} rc=${rc} at $(date -u +%FT%TZ)"
    # Worker always exits 0 so one bad capsule never aborts the xargs
    # stream; per-capsule truth is rc above + the .accepted sentinel.
    exit 0
fi

# ----------------------------------------------------------------------
# Driver.
# ----------------------------------------------------------------------
COHORT="${COHORT:-A}"
ARMS="${ARMS:-scitex plain}"
PAR="${PAR:-8}"
LIMIT="${LIMIT:-0}"
OLD_ARRAYS="${OLD_ARRAYS:-27075532 27075538}"
export COHORT

if [ "${COHORT}" != "A" ]; then
    echo "FATAL: node runner currently supports COHORT=A only (got '${COHORT}')." >&2
    exit 1
fi
CAPS_LIST="${ROOT}/scripts/cohorts/a_corebench/capsules.txt"
if [ ! -f "${CAPS_LIST}" ]; then
    echo "FATAL: capsule list not found: ${CAPS_LIST}" >&2
    exit 1
fi

# Live legacy-array task ids ("<jobid>_<idx>" rows), so we can tell a
# busy runtime tree from a dead leftover the purge job missed.
LIVE_TASKS="$(squeue -h -j "$(echo "${OLD_ARRAYS}" | tr ' ' ',')" -o %i 2>/dev/null || true)"

MANIFEST="$(mktemp)"
total=0
skipped_accepted=0
skipped_busy=0
n_caps="$(wc -l < "${CAPS_LIST}")"
for arm in ${ARMS}; do
    for idx in $(seq 1 "${n_caps}"); do
        cap="$(sed -n "${idx}p" "${CAPS_LIST}")"
        [ -n "${cap}" ] || continue
        acc="${PUNIM_BASE}/runs/cohort_a_${arm}/${cap}/submission/.accepted"
        if [ -s "${acc}" ] && grep -q '"gate_skipped": false' "${acc}"; then
            skipped_accepted=$((skipped_accepted + 1))
            continue
        fi
        rt="${PUNIM_BASE}/runtime/${arm}/task-${idx}"
        if [ -d "${rt}" ]; then
            if echo "${LIVE_TASKS}" | grep -q "_${idx}\$"; then
                # A legacy array task is still running this capsule.
                skipped_busy=$((skipped_busy + 1))
                continue
            fi
            # stderr, NOT stdout — this loop's stdout IS the manifest
            # (the 27082145 smoke ran this very line as a "capsule").
            echo "[node-driver] removing dead leftover runtime tree: ${rt}" >&2
            rm -rf "${rt}"
        fi
        echo "${arm} ${idx} ${cap}"
        total=$((total + 1))
    done
done > "${MANIFEST}"

# Sanitize: only well-formed "<arm> <idx> <capsule>" rows survive, so no
# future stray stdout inside the loop above can become a worker again.
grep -E '^(scitex|plain) [0-9]+ [^ ]+$' "${MANIFEST}" > "${MANIFEST}.clean" || true
mv "${MANIFEST}.clean" "${MANIFEST}"
total="$(wc -l < "${MANIFEST}")"

if [ "${LIMIT}" -gt 0 ]; then
    head -n "${LIMIT}" "${MANIFEST}" > "${MANIFEST}.lim"
    mv "${MANIFEST}.lim" "${MANIFEST}"
    total="$(wc -l < "${MANIFEST}")"
fi

echo "[node-driver] cohort=${COHORT} arms='${ARMS}' par=${PAR} limit=${LIMIT} stage_local=${STAGE_LOCAL} stage_base=${STAGE_BASE}"
df -h /tmp | tail -1 || true
echo "[node-driver] manifest: ${total} to run, ${skipped_accepted} already accepted, ${skipped_busy} busy (legacy array)"
cat "${MANIFEST}"

if [ "${total}" -eq 0 ]; then
    echo "[node-driver] nothing to do — every capsule already has a gate-validated .accepted."
    exit 0
fi

xargs -P "${PAR}" -L1 bash "$0" __worker__ < "${MANIFEST}"

echo "[node-driver] all workers done at $(date -u +%FT%TZ)"
acc_total=0
for arm in ${ARMS}; do
    n_acc=0
    for idx in $(seq 1 "${n_caps}"); do
        cap="$(sed -n "${idx}p" "${CAPS_LIST}")"
        [ -n "${cap}" ] || continue
        acc="${PUNIM_BASE}/runs/cohort_a_${arm}/${cap}/submission/.accepted"
        if [ -s "${acc}" ] && grep -q '"gate_skipped": false' "${acc}"; then
            n_acc=$((n_acc + 1))
        fi
    done
    echo "[node-driver] ${arm}: ${n_acc}/${n_caps} gate-validated accepted"
    acc_total=$((acc_total + n_acc))
done
echo "[node-driver] total gate-validated accepted: ${acc_total}/$((n_caps * 2))"

# EOF
