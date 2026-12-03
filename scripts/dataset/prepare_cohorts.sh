#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# Timestamp: 2026-06-13
# File: scripts/dataset/prepare_cohorts.sh
#
# Standardized, reproducible cohort dataset preparation — thin caller over
# `scitex-dataset ai-for-science <bench> prepare`. The standardization,
# leak-prevention (raw/ upstream -> masked/ agent-visible view), and the
# provenance manifest all live in scitex-dataset (reusable, ~1:1 tested),
# so this repo carries no fragile dataset-prep logic.
#
#   prepare = download (-> raw/) + mask (-> masked/) + emit
#             .scitex/dataset/MANIFEST.yaml (id + version + sha256 + mask-seed)
#
# Each benchmark lands at:
#   <dataset-root>/ai-for-science/<bench>/{raw,masked,.scitex/dataset}
#   raw/    upstream snapshot AS-IS (answers included) — operator-private,
#           never mounted into an agent capsule.
#   masked/ agent-visible leak-safe view (oracle nulled + answer-free
#           content symlinked) — the harness mounts THIS read-only.
#
# Usage:
#   scripts/dataset/prepare_cohorts.sh a            # cohort A (corebench)
#   scripts/dataset/prepare_cohorts.sh all --skip-download
#   scripts/dataset/prepare_cohorts.sh c --full     # BMB full gated set
# Extra flags after the cohort are passed through to `prepare`
# (--skip-download, --full, --version, --json, --dataset-root).

set -euo pipefail

# Location follows the scitex convention — we do NOT force a ./data
# exception. scitex-dataset resolves its own default (`.scitex/dataset/`,
# user-level ~/.scitex/dataset); set SCITEX_DATASET_ROOT only to override.
# If a repo-local view is wanted, SYMLINK it (ln -s), never copy under
# ./data. There is no separate oracles tree: leak-prevention lives in the
# raw/ vs masked/ split, which scitex-dataset owns.
[[ -n "${SCITEX_DATASET_ROOT:-}" ]] && export SCITEX_DATASET_ROOT

STX_DATASET="${SCITEX_DATASET_BIN:-scitex-dataset}"
if ! command -v "${STX_DATASET}" >/dev/null 2>&1; then
    echo "ERROR: scitex-dataset CLI not found (set SCITEX_DATASET_BIN)." >&2
    echo "       pip install 'scitex-dataset==0.6.0'  # pinned PyPI release (carries #57-#61)" >&2
    exit 1
fi

cohort="${1:-}"
shift || true
case "${cohort}" in
a | cohort_a_corebench) benches=(corebench) ;;
b | cohort_b_bixbench) benches=(bixbench) ;;
c | cohort_c_biomysterybench) benches=(biomysterybench) ;;
all) benches=(corebench bixbench biomysterybench) ;;
*)
    echo "Usage: $0 {a|b|c|all} [prepare flags...]" >&2
    echo "  a=corebench  b=bixbench  c=biomysterybench(Anthropic; --full is gated)" >&2
    exit 2
    ;;
esac

echo ">> SCITEX_DATASET_ROOT=${SCITEX_DATASET_ROOT:-<scitex-dataset default: ~/.scitex/dataset>}"

for b in "${benches[@]}"; do
    echo ">> preparing ${b} ..."
    if [[ "${b}" == "corebench" ]]; then
        echo "   NOTE: stage the operator-private oracle JSONs under raw/ first:"
        echo "         <root>/ai-for-science/corebench/raw/dataset/core_train.json"
        echo "         <root>/ai-for-science/corebench/raw/core_test.json"
    fi
    if [[ "${b}" == "biomysterybench" ]]; then
        echo "   NOTE: the preview is public; the full ~159GB set needs HF gated"
        echo "         access — pass --full (with an HF token) to fetch it."
    fi
    "${STX_DATASET}" ai-for-science "${b}" prepare "$@"
done

echo ">> Done. Provenance: <dataset-root>/ai-for-science/<bench>/.scitex/dataset/MANIFEST.yaml"
# EOF
