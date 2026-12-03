#!/bin/bash
# scripts/cohorts/_shared/launcher/spartan_submit_array.sh
#
# Thin wrapper around `sbatch spartan_array.sbatch` that resolves the
# per-cohort SLURM stdio dir from config/SPARTAN.yaml and passes it as
# --output / --error overrides on the sbatch command line.
#
# Why this wrapper exists (G3, SPARTAN-paths PR 2026-06-09):
#   spartan_array.sbatch has these two #SBATCH directives baked in:
#     #SBATCH --output=runs/cohort_a/slurm/cap-%a.out
#     #SBATCH --error=runs/cohort_a/slurm/cap-%a.err
#   #SBATCH directives are evaluated by SLURM at sbatch-submit time and
#   DO NOT see runtime env vars (so a `COHORT=B sbatch ...` cannot
#   redirect to cohort_b/slurm/ from inside the .sbatch file). Without
#   an override the B/C array would overwrite cohort_a/slurm/cap-*.out
#   silently — a class of bug we want zero of in the Spartan fleet.
#
#   Two options (per the PR ticket):
#     (a) document the override on the sbatch command line and trust
#         the operator to remember it (PR #116's path)
#     (b) provide this wrapper that resolves CLEW_SLURM_LOG_DIR from
#         SPARTAN.yaml, mkdir's it, and execs sbatch with the correct
#         --output/--error overrides
#   We picked (b) — lower-friction, prevents future B/C bugs by
#   construction.
#
# Usage:
#
#   bash scripts/cohorts/_shared/launcher/spartan_submit_array.sh \
#       [--cohort A|B|C]                # default: A; alias for COHORT env
#       [<extra sbatch args>...]        # forwarded to sbatch
#
# Examples:
#
#   # Cohort A (default), reservation:
#   bash spartan_submit_array.sh --reservation=clewA
#
#   # Cohort B paired-arm plain wave:
#   bash spartan_submit_array.sh --cohort B --export=ALL,COHORT_ARM=plain
#
#   # Cohort C, single-task re-run:
#   bash spartan_submit_array.sh --cohort C --array=1-1
#
# Forwarded args land BEFORE the .sbatch filename in the exec sbatch
# call, so any --output/--error the caller explicitly passes will
# override the wrapper's defaults (the LAST sbatch flag wins for
# duplicates).

set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-$(cd "${SELF_DIR}/../../../.." && pwd)}"

# ----------------------------------------------------------------------
# Parse our own --cohort flag (alias for COHORT env). Everything else
# is forwarded to sbatch verbatim.
# ----------------------------------------------------------------------

COHORT="${COHORT:-A}"
SBATCH_ARGS=()
while [ $# -gt 0 ]; do
    case "$1" in
        --cohort)
            COHORT="$2"
            shift 2
            ;;
        --cohort=*)
            COHORT="${1#--cohort=}"
            shift
            ;;
        --)
            shift
            SBATCH_ARGS+=("$@")
            break
            ;;
        *)
            SBATCH_ARGS+=("$1")
            shift
            ;;
    esac
done

export COHORT

# ----------------------------------------------------------------------
# Resolve per-cohort SLURM_LOG_DIR via the config loader. CLEW_SLURM_LOG_DIR
# is a relative path (runs/cohort_<x>/slurm) — resolve against ROOT so
# sbatch writes to a predictable place regardless of submit CWD.
# ----------------------------------------------------------------------

LOADER="${SELF_DIR}/_load_spartan_config.py"
if [ ! -f "${LOADER}" ]; then
    echo "[submit_array] FATAL: helper not found: ${LOADER}" >&2
    exit 1
fi

# Per operator 2026-06-09: invoke via the repo's own .venv python ONLY
# — no system python3, no ~/.env-3.11 shim, no `command -v scitex`
# lookup. Fail loud if the venv is missing.
PYBIN="${ROOT}/.venv/bin/python"
if [ ! -x "${PYBIN}" ]; then
    echo "[submit_array] FATAL: project venv python not found: ${PYBIN}" >&2
    echo "[submit_array]        Set up the venv: cd ${ROOT} && python3.11 -m venv .venv && .venv/bin/pip install scitex" >&2
    exit 1
fi
# shellcheck disable=SC1090
eval "$("${PYBIN}" "${LOADER}" --cohort "${COHORT}")"

if [ -z "${CLEW_SLURM_LOG_DIR:-}" ]; then
    echo "[submit_array] FATAL: helper did not export CLEW_SLURM_LOG_DIR" >&2
    exit 1
fi

# Anchor the relative log dir at ROOT. (Absolute values pass through.)
case "${CLEW_SLURM_LOG_DIR}" in
    /*) LOG_DIR="${CLEW_SLURM_LOG_DIR}" ;;
    *)  LOG_DIR="${ROOT}/${CLEW_SLURM_LOG_DIR}" ;;
esac

mkdir -p "${LOG_DIR}"

SBATCH_FILE="${SELF_DIR}/spartan_array.sbatch"
if [ ! -f "${SBATCH_FILE}" ]; then
    echo "[submit_array] FATAL: ${SBATCH_FILE} not found" >&2
    exit 1
fi

# Per-arm job name so scitex vs plain concurrent submissions never
# clobber each other's stdio (neurovista fleet-idiom via %x placeholder,
# 2026-07-02). If COHORT_ARM is unset in the shell, we default to
# scitex — spartan_one_capsule.sh's `ARM="${COHORT_ARM:-scitex}"` uses
# the same default.
COHORT_LC="$(printf '%s' "${COHORT}" | tr 'A-Z' 'a-z')"
ARM="${COHORT_ARM:-scitex}"
JOB_NAME="clew-cohort-${COHORT_LC}-${ARM}-structural"

echo "[submit_array] cohort=${COHORT}"
echo "[submit_array] arm=${ARM}"
echo "[submit_array] job_name=${JOB_NAME}"
echo "[submit_array] log_dir=${LOG_DIR}"
echo "[submit_array] sbatch=${SBATCH_FILE}"

# Caller's forwarded args go BEFORE our --job-name/--output/--error so
# a caller that explicitly passes them still wins (sbatch's
# last-flag-wins semantics for duplicates). We use SLURM's %x_%A_%a
# placeholders: %x = job name (per-arm), %A = array-master jobid,
# %a = array task index. Result: scitex arm and plain arm array-master
# stdio never share a filename even on the same array id.
exec sbatch \
    "${SBATCH_ARGS[@]}" \
    --job-name="${JOB_NAME}" \
    --output="${LOG_DIR}/%x_%A_%a.out" \
    --error="${LOG_DIR}/%x_%A_%a.err" \
    --export=ALL,COHORT="${COHORT}" \
    "${SBATCH_FILE}"

# EOF
