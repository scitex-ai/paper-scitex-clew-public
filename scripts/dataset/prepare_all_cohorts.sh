#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/dataset/prepare_all_cohorts.sh
#
# CLEAN, REPRODUCIBLE staging of ALL cohort datasets (A=corebench,
# B=bixbench, C=biomysterybench) into the UNIFORM per-capsule for_solver
# contract, using the scitex-dataset CLI end-to-end — NO manual fetch /
# gpg / re-standardize fiddling.
#
# WHY: earlier staging was piecemeal (hand-fetched+decrypted the corebench
# oracle, then pulled+re-standardized B/C one at a time). The operator's
# call (2026-07-03): wipe the Spartan cohort datasets and re-run a single
# clean `prepare` per bench so the whole thing is reproducible from one
# script. Downloads are fast on Spartan's network, so a clean slate costs
# little. This script IS that single source of truth.
#
# PREREQUISITE — PINNED scitex-dataset on Spartan:
#   Pin the PyPI release scitex-dataset==0.6.0 — it carries PR #57
#   (uniform per-capsule for_solver for B/C), #58 (corebench oracle
#   auto-bootstrap: fetch+gpg-decrypt inside `download --full`), through
#   #61 (per-capsule source registration -> eval/sources.jsonl). Install
#   it into the Spartan venv first (reproducible, not a moving develop
#   checkout):
#     pip install 'scitex-dataset==0.6.0'
#   This script asserts the per-capsule code is present before running.
#
# WHAT `prepare --full` DOES per bench (all via the CLI, leak-safe):
#   corebench : download --full (fetch capsule tarballs + fetch & gpg-decrypt
#               the CORE-Bench oracle via #58's bootstrap into operator-private
#               raw/) → standardize → for_solver/capsule-NNN/ (extracted input/,
#               task.jsonl, index.jsonl) + eval/answers.jsonl.
#   bixbench  : HF snapshot download → standardize → per-capsule (each
#               CapsuleFolder-<uuid>.zip extracted, executed-notebook outputs
#               stripped) + eval.
#   biomys.   : HF snapshot download → standardize → per-capsule (each
#               hbNNN.zip extracted) + eval (rubric → needs_rubric scoring-side).
#
# LEAK BOUNDARY: answers live only in raw/ + eval/ (operator-private, never
# mounted); standardize strips author outputs/notebook-outputs/log files from
# for_solver and fails loud on any residual answer value.
#
# SAFETY: refuses to wipe a bench whose cohort SLURM array is currently
# RUNNING (a live 90x2 mounts corebench for_solver — wiping it mid-run breaks
# pending array tasks). Skip that bench or wait for the run to finish.
#
# USAGE (Spartan COMPUTE node — downloads + extraction are real work):
#   HF_TOKEN=<token> bash scripts/dataset/prepare_all_cohorts.sh [bench ...]
#   # default benches: corebench bixbench biomysterybench
#   # examples:
#   #   ... prepare_all_cohorts.sh bixbench biomysterybench   # B+C only
#   #   ... prepare_all_cohorts.sh corebench                  # A only
# Or submit:
#   sbatch --account=punim0264 --partition=sapphire --time=6:00:00 \
#          --mem=32G --cpus-per-task=8 --wrap \
#          "HF_TOKEN=$HF_TOKEN bash scripts/dataset/prepare_all_cohorts.sh"
#
# Idempotent: each run wipes the named bench's for_solver+raw and rebuilds.

set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-$(cd "${SELF_DIR}/../.." && pwd)}"
DATASET_ROOT="${ROOT}/.scitex/dataset/ai-for-science"
STX_DATASET="${SCITEX_DATASET_BIN:-scitex-dataset}"

BENCHES=("$@")
if [ "${#BENCHES[@]}" -eq 0 ]; then
    BENCHES=(corebench bixbench biomysterybench)
fi

# HF_TOKEN is required for the HuggingFace-hosted benches (bixbench,
# biomysterybench). corebench pulls from a plain-HTTP CDN + the README-
# published gpg passphrase, so it needs no token.
_HF_TOKEN="${HF_TOKEN:-$(cat "${HOME}/.cache/huggingface/token" 2>/dev/null || true)}"

echo "[prepare-all] ROOT=${ROOT}"
echo "[prepare-all] benches=${BENCHES[*]}"

# ----------------------------------------------------------------------
# Assert the CLI is the post-#57 per-capsule build (else B/C would emit the
# old flat CapsuleFolder-*.zip layout, defeating the whole point).
# ----------------------------------------------------------------------
_pkg_bixbench="$("${STX_DATASET%scitex-dataset}python" - <<'PY' 2>/dev/null || true
import scitex_dataset.ai_for_science.bixbench as m
print(m.__file__)
PY
)"
if [ -n "${_pkg_bixbench}" ] && ! grep -q write_for_solver_per_capsule "${_pkg_bixbench}"; then
    echo "[prepare-all] FATAL: installed scitex-dataset bixbench is the OLD flat layout" >&2
    echo "[prepare-all]        run: pip install 'scitex-dataset==0.6.0'" >&2
    exit 1
fi

# ----------------------------------------------------------------------
# Refuse to wipe a bench whose cohort array is RUNNING on Spartan.
# cohort letter: corebench=a, bixbench=b, biomysterybench=c.
# ----------------------------------------------------------------------
_cohort_letter() {
    case "$1" in
        corebench) echo a ;;
        bixbench) echo b ;;
        biomysterybench) echo c ;;
        *) echo "" ;;
    esac
}

_running_guard() {
    local bench="$1" letter
    letter="$(_cohort_letter "${bench}")"
    [ -z "${letter}" ] && return 0
    if command -v squeue >/dev/null 2>&1; then
        if squeue -u "${USER}" -h -o "%j" 2>/dev/null | grep -q "clew-cohort-${letter}-"; then
            echo "[prepare-all] SKIP ${bench}: a cohort-${letter} SLURM array is RUNNING (would break a live run)." >&2
            return 1
        fi
    fi
    return 0
}

# ----------------------------------------------------------------------
# Per-bench: wipe + prepare --full.
# ----------------------------------------------------------------------
for bench in "${BENCHES[@]}"; do
    echo "=================================================================="
    echo "[prepare-all] ${bench}"
    if ! _running_guard "${bench}"; then
        continue
    fi
    bench_dir="${DATASET_ROOT}/${bench}"
    echo "[prepare-all] wiping ${bench_dir}"
    rm -rf "${bench_dir}"

    if [ "${bench}" = "corebench" ]; then
        HF_TOKEN="" "${STX_DATASET}" ai-for-science corebench prepare --full
    else
        HF_TOKEN="${_HF_TOKEN}" HUGGING_FACE_HUB_TOKEN="${_HF_TOKEN}" \
            "${STX_DATASET}" ai-for-science "${bench}" prepare --full
    fi

    fs="${bench_dir}/for_solver"
    n_caps="$(command ls -1 "${fs}" 2>/dev/null | grep -c '^capsule-' || true)"
    has_index="$(test -f "${fs}/index.jsonl" && echo yes || echo no)"
    echo "[prepare-all] ${bench}: for_solver capsules=${n_caps}, index.jsonl=${has_index}"

    # Leak assertion: no answer/eval artefact under for_solver.
    leaks="$(command find "${fs}" -maxdepth 3 \
        \( -name 'answers*.json*' -o -name 'core_test.json' -o -name 'BixBench.jsonl' \) 2>/dev/null || true)"
    if [ -n "${leaks}" ]; then
        echo "[prepare-all] FATAL: answer artefact leaked into ${bench}/for_solver:" >&2
        echo "${leaks}" >&2
        exit 1
    fi
done

echo "=================================================================="
echo "[prepare-all] DONE. Uniform per-capsule for_solver for: ${BENCHES[*]}"
echo "[prepare-all] The harness runs A/B/C identically by pointing"
echo "[prepare-all] capsule_root_rel at each bench's for_solver."

# EOF
