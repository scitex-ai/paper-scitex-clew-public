#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/launcher/_submit_gate.sh
#
# Submission-gate workdir seeding (submission-gate PR, 2026-07-04).
#
# BOTH cohort arms finalize through the SAME submit command + pre-gate
# (`scitex-dev gate --stage=pre-submission`); they differ ONLY in the
# per-arm enforce list. This helper seeds, into the per-capsule /workdir:
#
#   <workdir>/.scitex/clew_submit.py        — the submit command (the
#       solver runs `python /workdir/.scitex/clew_submit.py /workdir`).
#       Seeded here (not via the /prompts bind) because the PLAIN arm has
#       no /prompts bind — /workdir is the one writable path both arms share.
#   <workdir>/.scitex/dev/config.yaml       — the PER-ARM gate config, so
#       the in-capsule gate's config walk (which starts at the workdir and,
#       inside the container, has no repo parent) finds the right enforce
#       list:  scitex -> clew-source-reachability + dataset-submission-format
#              plain  -> dataset-submission-format only.
#
# Sourced by spartan_one_capsule.sh. Hidden under .scitex/ so the agent's
# directory-structure prompt + results-only traversal skip it.

clew_seed_submit_gate() {
    # $1 workdir   $2 arm (scitex|plain)   $3 repo_root
    local workdir="${1:?clew_seed_submit_gate: workdir required}"
    local arm="${2:?clew_seed_submit_gate: arm required}"
    local root="${3:?clew_seed_submit_gate: repo_root required}"
    local scitex_dir="${workdir}/.scitex"
    mkdir -p "${scitex_dir}/dev"

    # Submit command — arm-agnostic (it reads the seeded per-arm config).
    local src_submit="${root}/scripts/cohorts/_shared/prompts/clew_submit.py"
    if [ -f "${src_submit}" ]; then
        cp -f "${src_submit}" "${scitex_dir}/clew_submit.py"
    else
        echo "[submit-gate] WARN: submit command not found at ${src_submit}" >&2
    fi

    # Per-arm gate config -> <workdir>/.scitex/dev/config.yaml.
    local src_cfg="${root}/scripts/cohorts/_shared/gate_config/${arm}.yaml"
    if [ -f "${src_cfg}" ]; then
        cp -f "${src_cfg}" "${scitex_dir}/dev/config.yaml"
        echo "[submit-gate] seeded ${arm} gate config + submit command under ${scitex_dir}"
    else
        echo "[submit-gate] WARN: per-arm gate config not found at ${src_cfg};" >&2
        echo "[submit-gate]   the in-capsule gate will run warn-default (nothing enforced)." >&2
    fi
}
