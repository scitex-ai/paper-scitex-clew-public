#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/make/restage-dataset.sh
#
# Cohort-A experiment runbook, step 1 — RE-STAGE the datasets.
#
# Thin wrapper for `make restage-dataset`. Delegates to the single
# reproducible staging script, which wipes and rebuilds each bench's
# uniform per-capsule for_solver contract via the scitex-dataset CLI
# (no manual fetch / gpg / re-standardize fiddling).
#
# PREREQUISITE (Spartan venv): the staging script requires the PINNED
# release `scitex-dataset==0.6.0` (per-capsule for_solver + oracle
# auto-bootstrap). Install it into the project venv first:
#     .venv/bin/pip install 'scitex-dataset==0.6.0'
# The staging script asserts the per-capsule build before running.
#
# HuggingFace-hosted benches (bixbench, biomysterybench) need HF_TOKEN;
# corebench (cohort A) does not. Run on a Spartan COMPUTE node — the
# downloads + extraction are real work.
#
# Usage:
#   bash scripts/make/restage-dataset.sh [bench ...]
#     # default benches: corebench bixbench biomysterybench
#     # examples:
#     #   bash scripts/make/restage-dataset.sh corebench   # cohort A only
#     #   HF_TOKEN=<tok> bash scripts/make/restage-dataset.sh

set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-$(cd "${SELF_DIR}/../.." && pwd)}"

exec bash "${ROOT}/scripts/dataset/prepare_all_cohorts.sh" "$@"

# EOF
