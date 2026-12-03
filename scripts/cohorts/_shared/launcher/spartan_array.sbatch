#!/bin/bash
# scripts/cohorts/_shared/launcher/spartan_array.sbatch
#
# SLURM array dispatch for the cohort-A 49-capsule structural rerun.
# Runs ALL 49 lines of capsules.txt. The 2026-06-03 operator-laptop
# re-smoke for capsule-0201225 was on Anthropic Claude haiku — does
# NOT match the Spartan Qwen36/LiteLLM backend (PR #77), so capsule-
# 0201225 is re-run from scratch under Qwen36 along with the other
# 48 (PR #78 dropped the auto-banking).
#
# CANONICAL invocation (from inside the held reservation):
#
#   ssh spartan
#   srun --jobid 25666082 --overlap --pty bash
#   cd ~/proj/paper-scitex-clew         # CD HERE, then NOT after module load
#   sbatch --reservation=<resname> \
#          scripts/cohorts/_shared/launcher/spartan_array.sbatch
#
# Or to bypass sbatch + just run inline within the reservation
# (useful for a 1-capsule re-test on Spartan):
#
#   source scripts/cohorts/_shared/launcher/spartan_preamble.sh
#   bash scripts/cohorts/_shared/launcher/spartan_one_capsule.sh capsule-0220918
#
# Knob defaults below are tuned for reservation 25666082 (CPU 64c /
# 128 GiB) on the empirical smoke baseline (~5 min wall-clock per
# capsule, < 500 MB RSS, ~650 k input + ~4 k output tokens).
#
# Tuning notes:
#   - --array=1-49%6    6 concurrent. LOWERED from %16 after the
#                       2026-07-03 re-run: Qwen serves from ONE server
#                       (~8 concurrent sequences), so a higher throttle
#                       queued solver requests behind each other and
#                       drove them into the walltime — contention, not
#                       compute, was the bottleneck. %6 keeps the Qwen
#                       server under its concurrency knee.
#   - --time=02:00:00   120 min. RAISED from 60 min after the
#                       2026-07-03 re-run, where many solvers hit the
#                       old wall and TIMED OUT — the single biggest
#                       driver of the scitex arm's apparent deficit.
#                       Still fails loud on a genuinely stuck capsule —
#                       pairs with the (M2) turn-cap + output-token caps
#                       in generate.py. Re-run failures with
#                       `sbatch --array=<failed_ids> ...`.
#   - --mem=4G          per task. Smoke peaked < 500 MB.
#   - --cpus-per-task=2  16 x 2 = 32c, 50% of the 64c reservation;
#                       leaves room for the parent sac agent +
#                       per-task .pylib + clew db work.

# Default --output/--error point at cohort_a slurm/ since cohort A is
# the primary array target. For COHORT=B/C submissions, CALLERS MUST
# OVERRIDE on the sbatch command line, e.g.:
#   sbatch --output=runs/cohort_b/slurm/cap-%a.out \
#          --error=runs/cohort_b/slurm/cap-%a.err \
#          --export=ALL,COHORT=B --array=1-1 spartan_array.sbatch
# Otherwise the B/C logs overwrite cohort_a's (#SBATCH directives are
# evaluated at submit time and do NOT see runtime env vars like COHORT).
#SBATCH --job-name=clew-cohort-a-structural
# 2026-07-03 timeout+contention finding: %6 (was %16) keeps the single
# Qwen server under its ~8-sequence concurrency knee; 02:00:00 (was
# 01:00:00) so solvers stop hitting the 60-min wall and timing out.
#SBATCH --array=1-49%6
#SBATCH --time=02:00:00
#SBATCH --mem=4G
#SBATCH --cpus-per-task=2
# --output/--error MUST be overridden by spartan_submit_array.sh with a
# per-arm target using SLURM's %x_%A_%a placeholders so concurrent
# scitex + plain arm submissions never clobber each other's stdio.
# The defaults below only apply if someone bypasses the wrapper — the
# wrapper's `--output=<log_dir>/%x_%A_%a.out` on the sbatch command
# line wins per SLURM's last-flag semantics (neurovista PAC-array
# convention, 2026-07-02).
#SBATCH --output=runs/cohort_a/slurm/%x_%A_%a.out
#SBATCH --error=runs/cohort_a/slurm/%x_%A_%a.err

set -euo pipefail

# ----------------------------------------------------------------------
# Repo root: env override > $HOME default. Don't $(cd) here — operator
# hard rule says no cd after module load (bashrc trap wipes PATH).
# The preamble does its own module-load on a clean PATH.
# ----------------------------------------------------------------------

ROOT="${PAPER_SCITEX_CLEW_ROOT:-${HOME}/proj/paper-scitex-clew}"
if [ ! -f "${ROOT}/scripts/cohorts/_shared/launcher/spartan_preamble.sh" ]; then
    echo "FATAL: preamble not found under ${ROOT}." >&2
    echo "  Did you set PAPER_SCITEX_CLEW_ROOT to the right repo?" >&2
    exit 1
fi

# ----------------------------------------------------------------------
# Per-task state.db isolation (cohort-A finding 2026-06-07).
# Each array task gets its OWN HOME so $HOME/.scitex symlinks to a
# task-unique state.db. Eliminates the %16-concurrency port_allocator
# corruption from a shared ~/.scitex/agent-container/runtime/state.db.
# ROOT was computed above against the original HOME and stays canonical;
# CLEW_RUNS pinned to canonical PUNIM/runs so all 49 task submissions
# aggregate into one place.
#
# CLEW_PUNIM_BASE default = persistent GPFS (NOT scratch). 2026-06-09:
# /data/scratch/... was found to be purged periodically; cohort-A v2
# results were lost to it. Scratch is banned as a default here too.
# ----------------------------------------------------------------------
PUNIM_BASE="${CLEW_PUNIM_BASE:-/data/gpfs/projects/punim0264/${USER:-$(id -un)}/paper-scitex-clew}"
case "${PUNIM_BASE}" in
    /data/scratch/*)
        echo "FATAL: PUNIM_BASE resolves to scratch (purged periodically): ${PUNIM_BASE}" >&2
        echo "       Unset CLEW_PUNIM_BASE or point it at a GPFS persistent path." >&2
        exit 1
        ;;
esac
# Arm-aware runtime dir: runtime/<arm>/task-N (identical structure per
# arm). Two concurrent arm-arrays share the SLURM_ARRAY_TASK_ID space
# (both are e.g. --array=1-2%2), so keying runtime state on task-id ALONE
# made the scitex and plain waves collide on the same runtime dir + $HOME
# + state.db -> clobbered credentials, `pid.tmp -> pid` race, dead
# sessions (first full cohort-A wave 2026-07-02: 3/4 runs failed).
# COHORT_ARM is exported into this sbatch's env via
# `sbatch --export=ALL,COHORT_ARM=<arm>` (or defaults to scitex), so it
# is already visible here — the ${COHORT_ARM:-scitex} local assignment
# further below is just a normalization. Both the apptainer cache and the
# per-task HOME (derived from CLEW_PUNIM_ROOT) get the arm.
_CLEW_ARM="${COHORT_ARM:-scitex}"
export TMPDIR=/tmp
export APPTAINER_CACHEDIR="${PUNIM_BASE}/runtime/${_CLEW_ARM}/task-${SLURM_ARRAY_TASK_ID:-0}/apptainer-cache"
export PAPER_SCITEX_CLEW_ROOT="${ROOT}"
export CLEW_TOOL_VENV_CANDIDATES="${CLEW_TOOL_VENV_CANDIDATES:-/home/ywatanabe/.env-3.11/bin/activate}"
export CLEW_HOST_SAC_SRC="${CLEW_HOST_SAC_SRC:-/data/gpfs/projects/punim0264/ywatanabe/scitex-agent-container/src/scitex_agent_container}"
export CLEW_PUNIM_ROOT="${PUNIM_BASE}/runtime/${_CLEW_ARM}/task-${SLURM_ARRAY_TASK_ID:-0}"
# CLEW_RUNS = persistent runs base (renamed from CLEW_RUNS_SCRATCH).
# CLEW_RUNS_SCRATCH kept as a deprecated alias for back-compat readers.
# Overridable independently of PUNIM_BASE so a caller can point the
# ephemeral staging/HOME side (CLEW_PUNIM_BASE) at node-local /tmp while
# results keep landing on persistent GPFS — the 2026-07-11 punim0264
# 7M-inode exhaustion made staging-on-GPFS the failure mode itself
# (node_runner sets both; see spartan_node_runner.sbatch).
export CLEW_RUNS="${CLEW_RUNS:-${PUNIM_BASE}/runs}"
export CLEW_RUNS_SCRATCH="${CLEW_RUNS}"
mkdir -p "${CLEW_PUNIM_ROOT}/home"
# CLEW_A2A_PORT is keyed on task-id only, so two concurrent arms with
# the same task-id would compute the SAME port number. This is MOOT
# today: the var is exported but never consumed (nothing reads it), and
# the cohort solver spec pins `a2a.port: null` (commit 85aaca6) so no
# sidecar ever binds a port. Left task-id-keyed; make it arm-aware here
# too if a future change re-enables the a2a sidecar for cohort solvers.
export CLEW_A2A_PORT="${CLEW_A2A_PORT:-$((19000 + ${SLURM_ARRAY_TASK_ID:-0}))}"
export HOME="${CLEW_PUNIM_ROOT}/home"

# ----------------------------------------------------------------------
# Per-task creds: COPY the live host ~/.claude/.credentials.json into
# the isolated task HOME so the OAuth token is freshly available to
# every array task. Background: previously each task home held a
# manually-seeded SNAPSHOT of the cred file. The snapshot expired
# silently (24h OAuth lifetime, no auto-refresh inside the task home)
# and caused mass 401 across the 49-array on 2026-06-11 (jobid 25992542
# = 33 rc=3 / 25993105 = 8 rc=3 within t+5min). A host-side cron now
# keeps /home/$USER/.claude/.credentials.json fresh (rotate ~every 2h);
# each array task `cp -f`s the latest at start.
#
# 2026-06-11 follow-up — symlink approach failed: previous revision
# of this block used `ln -sfn /home/$USER/.claude/.credentials.json
# task-home/.claude/.credentials.json` so the host cron rotation would
# transparently appear inside the task home. BUT inside the nested
# apptainer SIF, `/home/$USER/.claude` is NOT bound, so the symlink
# dangles. SAC's `_sdk_common.provision_anthropic_auth`
# (`cred_file.is_file()` returns False) then falls through to its
# `sac_env` path, mirrors the host's `SAC_ANTHROPIC_API_KEY` (= an
# `sk-ant-oat01-…` OAuth bearer, NOT a real API key) into
# `ANTHROPIC_API_KEY`, the SDK sends it as `X-Api-Key`, and Anthropic
# rejects with `Invalid API key · Fix external API key` — verified
# live on jobid 26001387 (2026-06-11). `cp -f` produces a REAL file
# at the bound task-home path, so apptainer can see it from inside
# the SIF and the SDK takes the OAuth-credentials.json path as
# designed. Cron rotation freshness is preserved because every array
# task re-cp's at start (cron interval << array iteration interval).
#
# Isolation invariant preserved: ONLY .credentials.json is shared
# across tasks; everything else under $HOME/.claude/ (settings,
# history, ...) stays isolated per task home.
# ----------------------------------------------------------------------
HOST_CRED_USER="${USER:-$(id -un)}"
HOST_CRED_PATH="/home/${HOST_CRED_USER}/.claude/.credentials.json"
mkdir -p "${HOME}/.claude"
if [ -f "${HOST_CRED_PATH}" ]; then
    # `-L` so we deref a host-side symlink to the real cred file (the
    # host file itself is often a symlink into ~/.dotfiles/.claude/).
    # Replace any leftover dangling-symlink from a pre-fix array.sbatch.
    rm -f "${HOME}/.claude/.credentials.json"
    cp -Lf "${HOST_CRED_PATH}" "${HOME}/.claude/.credentials.json"
    chmod 600 "${HOME}/.claude/.credentials.json"
else
    echo "[array] WARN: host cred file ${HOST_CRED_PATH} not found; SDK auth will fall through to SAC_ANTHROPIC_API_KEY (rejected if oat01)." >&2
fi
unset HOST_CRED_USER HOST_CRED_PATH

# Cohort-arm split. For the second wave (plain arm), submit a second
# sbatch with COHORT_ARM=plain in the env:
#   sbatch --export=ALL,COHORT_ARM=plain spartan_array.sbatch
COHORT="${COHORT:-A}"
COHORT_ARM="${COHORT_ARM:-scitex}"

# ----------------------------------------------------------------------
# Preamble — once per task is fine; it's idempotent. Sourcing keeps
# the env exported to the child process spawned by sac.
# ----------------------------------------------------------------------

# shellcheck disable=SC1091
source "${ROOT}/scripts/cohorts/_shared/launcher/spartan_preamble.sh"

# ----------------------------------------------------------------------
# Pick this task's capsule from the per-cohort list.
# ----------------------------------------------------------------------

case "${COHORT}" in
    A) CAPS_LIST="${ROOT}/scripts/cohorts/a_corebench/capsules.txt" ;;
    B) CAPS_LIST="${ROOT}/scripts/cohorts/b_bixbench/capsules.txt" ;;
    C) CAPS_LIST="${ROOT}/scripts/cohorts/c_biomysterybench/capsules.txt" ;;
    *) echo "FATAL: unknown COHORT='${COHORT}'." >&2; exit 1 ;;
esac

if [ ! -f "${CAPS_LIST}" ]; then
    echo "FATAL: capsule list not found: ${CAPS_LIST}" >&2
    exit 1
fi

CAPSULE_ID="$(sed -n "${SLURM_ARRAY_TASK_ID}p" "${CAPS_LIST}")"
if [ -z "${CAPSULE_ID}" ]; then
    echo "FATAL: ${CAPS_LIST} has no line ${SLURM_ARRAY_TASK_ID}." >&2
    exit 1
fi

echo "[array] cohort=${COHORT} arm=${COHORT_ARM} task=${SLURM_ARRAY_TASK_ID} capsule=${CAPSULE_ID}"
echo "[array] slurm: jobid=${SLURM_JOB_ID} arraytask=${SLURM_ARRAY_TASK_ID}/${SLURM_ARRAY_TASK_COUNT}"
echo "[array] node:  $(hostname)"

# ----------------------------------------------------------------------
# Leak-stripped staging copy of the capsule (lead-learnings/14,
# 2026-06-11). CORE-Bench capsules ship with the eval pipeline's
# pre-computed outputs (``results/``, ``code/dump/log_evaluate.txt``,
# ``code/dump/pred_label.txt``) — the answers the agent is supposed
# to DERIVE by running the code, not READ from a file. Binding the
# canonical capsule directly at ``/input`` let jobid 26002134
# (capsule-0220918) self-admit reading the leak (submission.notes:
# "Answers were extracted from /input/code/dump/log_evaluate.txt..").
# stage_capsule.py rsyncs the canonical tree into a per-task tmp
# copy with the leak file set excluded; CLEW_CAPSULE_BIND_OVERRIDE
# then redirects ``/input`` at the staged dir while canonical stays
# byte-identical to upstream (the scoring ground-truth).
# ----------------------------------------------------------------------
STAGE_ROOT_DEFAULT="${CLEW_PUNIM_ROOT:-/tmp}/stage"
STAGE_ROOT="${CLEW_STAGE_ROOT:-${STAGE_ROOT_DEFAULT}}"
STAGED_CAPSULE_DIR="$(\
    "${PYBIN:-/home/${USER:-$(id -un)}/.env-3.11/bin/python}" \
    "${ROOT}/scripts/cohorts/_shared/launcher/stage_capsule.py" \
    --cohort "${COHORT}" \
    --capsule-id "${CAPSULE_ID}" \
    --repo-root "${ROOT}" \
    --stage-root "${STAGE_ROOT}" \
)" || {
    echo "FATAL: stage_capsule.py failed for ${CAPSULE_ID}." >&2
    exit 1
}
export CLEW_CAPSULE_BIND_OVERRIDE="${STAGED_CAPSULE_DIR}"
echo "[array] staged capsule (leak-stripped): ${CLEW_CAPSULE_BIND_OVERRIDE}"

# Make the array task ID visible to the per-capsule wrapper so the
# aggregator can correlate failures back to slurm logs.
export SLURM_ARRAY_TASK_ID
export SLURM_JOB_ID
export COHORT
export COHORT_ARM

# ----------------------------------------------------------------------
# Per-capsule wrapper. Exits 0 on success, 1-3 on the failure modes
# documented in spartan_one_capsule.sh. SLURM records the rc; the
# aggregator reads slurm/cap-*.out + runs/<capsule>/data/results/
# to build the final summary.
# ----------------------------------------------------------------------

bash "${ROOT}/scripts/cohorts/_shared/launcher/spartan_one_capsule.sh" "${CAPSULE_ID}"
rc=$?

# ----------------------------------------------------------------------
# Per-task output hygiene (2026-07-03 inode / file-count-quota incident).
#
# The per-capsule OUTPUT TREE (runs/cohort_<x>_<arm>/<capsule>/) MUST
# stay un-tarred: spartan_aggregate.py reads submission/submission.json +
# data/results/summary.json directly from it, so a full-tree tar would
# break scoring — that stays a follow-up. But the container's /opt/tmp
# scratch (bound by _emit at <capsule>/.opt-tmp for heavy TF/Keras/BERT
# temp) is NEVER read by the scorer and is pure per-run ephemera that
# inflated the GPFS file count toward the 7M quota. Prune it after the
# run (guarded on existence + a strict path shape so a bad env can't rm
# the wrong dir; non-silent echo, so this is not a "silent rm"). It is
# container scratch, not a run RESULT, so the constitution's
# archive-to-.old/ rule for results does not apply. sessions/ is
# intentionally KEPT (solver transcript traceability). Opt out with
# CLEW_KEEP_OPT_TMP=1 (e.g. debugging a heavy-tmp capsule).
# ----------------------------------------------------------------------
if [ "${CLEW_KEEP_OPT_TMP:-0}" != "1" ]; then
    _COHORT_LC="$(echo "${COHORT}" | tr '[:upper:]' '[:lower:]')"
    _CAP_OPT_TMP="${CLEW_RUNS_DIR:-${CLEW_RUNS}}/cohort_${_COHORT_LC}_${COHORT_ARM}/${CAPSULE_ID}/.opt-tmp"
    case "${_CAP_OPT_TMP}" in
        */cohort_*/"${CAPSULE_ID}"/.opt-tmp)
            if [ -d "${_CAP_OPT_TMP}" ]; then
                rm -rf "${_CAP_OPT_TMP}" &&
                    echo "[array] output-hygiene: pruned ephemeral ${_CAP_OPT_TMP}"
            fi
            ;;
        *)
            echo "[array] WARN: refusing to prune unexpected .opt-tmp path: ${_CAP_OPT_TMP}" >&2
            ;;
    esac
    unset _COHORT_LC _CAP_OPT_TMP
fi

echo "[array] capsule=${CAPSULE_ID} rc=${rc} at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
exit "${rc}"

# EOF
