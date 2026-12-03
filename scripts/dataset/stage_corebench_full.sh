#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/dataset/stage_corebench_full.sh
#
# REPRODUCIBLE staging of the FULL 90-capsule CORE-Bench set (cohort A)
# into the scitex-dataset for_solver/ layout on Spartan.
#
# WHY THIS SCRIPT EXISTS
# ----------------------
# `scitex-dataset ai-for-science corebench download --full` currently
# fails fast unless the oracle manifests are already staged in raw/
# (chicken-and-egg: download needs the manifests to enumerate capsules,
# but is also the step that "should" fetch them). The manifests are
# split by upstream as anti-crawler (NOT license-gated):
#   - core_train.json      plaintext (45 records)
#   - core_test.json.gpg   symmetric-encrypted; passphrase is PUBLISHED
#                          in the upstream README ("reproducibility").
# scitex-dataset's OWN error message documents the manual entry path
# ("Either pass capsule_ids explicitly or stage the oracle JSONs
# first"), so this script stages the manifests via that documented path
# and then drives the standard CLI. Recipe verified end-to-end by
# scitex-clew's worker (empty tree -> staged manifests -> prepare ->
# standardized for_solver/) and executed on Spartan 2026-07-03.
#
# DURABLE FIX: scitex-dataset is baking fetch+decrypt into
# `download --full` (their task #4). Once that lands, this script is
# superseded (the CLI does it) and kept only as a reproducible record
# + fallback. Do NOT hand-maintain the recipe in two places — prefer
# the CLI once it can bootstrap itself.
#
# LEAK BOUNDARY: decrypted answers live ONLY in raw/ (operator-private,
# never bound into a solver capsule). standardize strips them from
# for_solver/. This script asserts that after standardize.
#
# USAGE (on a Spartan COMPUTE node — the 90-tarball download is real):
#   bash scripts/dataset/stage_corebench_full.sh
# Or submit:
#   srun --account=punim0264 --partition=sapphire --time=6:00:00 \
#        --mem=32G --cpus-per-task=8 \
#        bash scripts/dataset/stage_corebench_full.sh
#
# Idempotent: re-running re-fetches only if missing (curl -z-ish via
# existence check); decrypt/standardize overwrite cleanly.

set -euo pipefail

# ----------------------------------------------------------------------
# Paths. Repo root via env override or two-up from this script.
# ----------------------------------------------------------------------
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-$(cd "${SELF_DIR}/../.." && pwd)}"
RAW="${ROOT}/.scitex/dataset/ai-for-science/corebench/raw"
FOR_SOLVER="${ROOT}/.scitex/dataset/ai-for-science/corebench/for_solver"

# Upstream (public, MIT: github.com/siegelz/core-bench). Plain HTTPS.
BASE_URL="https://raw.githubusercontent.com/siegelz/core-bench/main/benchmark/dataset"
TRAIN_URL="${BASE_URL}/core_train.json"
TEST_GPG_URL="${BASE_URL}/core_test.json.gpg"
# Passphrase is published in the upstream README (line ~41) for
# reproducibility — it is an anti-crawler seal, not a secret.
CB_PASSPHRASE="${CB_PASSPHRASE:-reproducibility}"

echo "[stage-corebench] ROOT=${ROOT}"
echo "[stage-corebench] RAW=${RAW}"
mkdir -p "${RAW}/dataset"

# ----------------------------------------------------------------------
# 1) Fetch the manifests (binary-safe for the .gpg).
# ----------------------------------------------------------------------
echo "[stage-corebench] fetching core_train.json (plaintext)"
curl -sSL --fail -o "${RAW}/dataset/core_train.json" "${TRAIN_URL}"
echo "[stage-corebench] fetching core_test.json.gpg (ciphertext, binary)"
curl -sSL --fail -o "${RAW}/dataset/core_test.json.gpg" "${TEST_GPG_URL}"

# ----------------------------------------------------------------------
# 2) Decrypt the test oracle. GnuPG >=2.1 needs loopback under --batch.
#    Passphrase via stdin (never argv -> ps leak). Zero-byte output on
#    failure is deleted so a retry is clean.
# ----------------------------------------------------------------------
echo "[stage-corebench] decrypting core_test.json -> raw ROOT"
if ! printf '%s' "${CB_PASSPHRASE}" | gpg --batch --yes \
        --pinentry-mode loopback --passphrase-fd 0 \
        --output "${RAW}/core_test.json" \
        --decrypt "${RAW}/dataset/core_test.json.gpg"; then
    rm -f "${RAW}/core_test.json"
    echo "[stage-corebench] FATAL: gpg decrypt failed" >&2
    exit 1
fi

# ----------------------------------------------------------------------
# 3) Verify the ASYMMETRIC staging layout (the trap):
#      raw/dataset/core_train.json     plaintext train
#      raw/dataset/core_test.json.gpg  pristine ciphertext
#      raw/core_test.json              decrypted test at raw ROOT (NOT dataset/)
#    Putting the decrypted test into raw/dataset/ reproduces the exact
#    "manifests missing" error. Expect 45 records in each.
# ----------------------------------------------------------------------
_count() { python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))))' "$1"; }
TRAIN_N="$(_count "${RAW}/dataset/core_train.json")"
TEST_N="$(_count "${RAW}/core_test.json")"
echo "[stage-corebench] train records=${TRAIN_N}, test records=${TEST_N}"
if [ "${TRAIN_N}" -ne 45 ] || [ "${TEST_N}" -ne 45 ]; then
    echo "[stage-corebench] FATAL: expected 45/45 records; got ${TRAIN_N}/${TEST_N}" >&2
    exit 1
fi

# ----------------------------------------------------------------------
# 4) Materialize all 90 via the standard scitex-dataset CLI. download
#    --full now finds the manifests and enumerates all 90 (tarballs from
#    corebench.cs.princeton.edu). prepare --full --skip-download
#    standardizes into for_solver/. This is the LONG step.
# ----------------------------------------------------------------------
STX_DATASET="${SCITEX_DATASET_BIN:-scitex-dataset}"
echo "[stage-corebench] download --full (90 tarballs; this takes a while)"
"${STX_DATASET}" ai-for-science corebench download --full
echo "[stage-corebench] prepare --full --skip-download (standardize)"
"${STX_DATASET}" ai-for-science corebench prepare --full --skip-download

# ----------------------------------------------------------------------
# 5) Leak-boundary assertion: no answer/results files leaked into
#    for_solver/. (Answers must remain only under raw/.)
# ----------------------------------------------------------------------
LEAKS="$(command find "${FOR_SOLVER}" -maxdepth 3 \
    \( -name 'core_test.json' -o -name 'answers*.json' -o -name 'results' \) 2>/dev/null || true)"
if [ -n "${LEAKS}" ]; then
    echo "[stage-corebench] FATAL: oracle/answer artefacts leaked into for_solver/:" >&2
    echo "${LEAKS}" >&2
    exit 1
fi

N_CAPS="$(command ls -1 "${FOR_SOLVER}" 2>/dev/null | grep -c '^capsule-' || true)"
echo "[stage-corebench] DONE. for_solver capsules materialized: ${N_CAPS}"
echo "[stage-corebench] (expect ~90; leak-check passed: no answers under for_solver/)"

# EOF
