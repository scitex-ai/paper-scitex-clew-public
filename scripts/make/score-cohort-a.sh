#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/make/score-cohort-a.sh
#
# Cohort-A experiment runbook, step 4 — SCORE the scitex-vs-plain arms.
#
# Thin wrapper for `make score-cohort-a`. Joins each run dir to the
# CORE-Bench oracle by REAL capsule id and emits the arm comparison.
# Uses the project venv python explicitly (no system python3).
#
# Run from the repo root (host or Spartan) once both arms have results
# under runs/cohort_a_scitex/ and runs/cohort_a_plain/.
#
# Usage:
#   bash scripts/make/score-cohort-a.sh [<extra calc_score.py args>...]

set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-$(cd "${SELF_DIR}/../.." && pwd)}"

PYBIN="${ROOT}/.venv/bin/python"
if [ ! -x "${PYBIN}" ]; then
    echo "[score-cohort-a] FATAL: project venv python not found: ${PYBIN}" >&2
    echo "[score-cohort-a]        set up: cd ${ROOT} && python3.11 -m venv .venv && .venv/bin/pip install scitex" >&2
    exit 1
fi

cd "${ROOT}"
exec "${PYBIN}" scripts/calc_score.py \
    --cohort A \
    --runs-root runs \
    --arms cohort_a_scitex cohort_a_plain \
    --auto-discover \
    "$@"

# EOF
