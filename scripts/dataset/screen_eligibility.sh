#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/dataset/screen_eligibility.sh
#
# Eligibility screening — thin caller over
# `scitex-dataset ai-for-science <bench> screen`. Which capsules qualify is
# a CONFIG (config/eligibility/*.yaml); the facts (split, language, question
# counts, size, frameworks, GPU need, entry) and the screening walk live in
# scitex-dataset, so this repo carries no screening logic.
#
# Each config names its benchmark. Missing manifests/archives are fetched by
# scitex-dataset's own verified selective downloaders (--fetch) into
#   <root>/ai-for-science/<bench>/raw
# and one JSON result per config (every unit: verdict, reason, facts) is
# written to <out-dir>/<config-stem>.json.
#
# Usage:
#   scripts/dataset/screen_eligibility.sh <root> <out-dir> config/eligibility/batch2-v3-corebench.yaml [...]
#   make screen-batch2          # the four batch-2 configs

set -euo pipefail

if [[ $# -lt 3 ]]; then
    sed -n '2,19p' "$0" >&2
    exit 2
fi
ROOT_DIR="$1"
OUT_DIR="$2"
shift 2

STX_DATASET="${SCITEX_DATASET_BIN:-scitex-dataset}"
if ! command -v "${STX_DATASET}" >/dev/null 2>&1; then
    echo "error: ${STX_DATASET} not found (pip install 'scitex-dataset[huggingface]>=0.14.0')" >&2
    exit 1
fi
mkdir -p "${OUT_DIR}"

for config in "$@"; do
    bench="$(sed -n 's/^benchmark:[[:space:]]*\([a-z]*\).*/\1/p' "${config}" | head -n 1)"
    if [[ -z "${bench}" ]]; then
        echo "error: ${config}: no 'benchmark:' line" >&2
        exit 1
    fi
    stem="$(basename "${config}" .yaml)"
    echo "== ${stem} (${bench})"
    "${STX_DATASET}" ai-for-science "${bench}" screen \
        --config "${config}" \
        --raw-dir "${ROOT_DIR}/ai-for-science/${bench}/raw" \
        --fetch \
        --out "${OUT_DIR}/${stem}.json"
done

# EOF
