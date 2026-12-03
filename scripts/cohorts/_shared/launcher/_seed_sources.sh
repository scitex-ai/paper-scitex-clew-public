#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/launcher/_seed_sources.sh
#
# Per-capsule clew SOURCE-ANCHOR seeding (sources-seeding PR, 2026-07-04).
# SCITEX ARM ONLY, gate-on only.
#
# This is the sources-integration seam. The scitex gate enforces
# `clew-source-reachability`: a value-grounded claim is `is_grounded` only
# when a chain file matches a REGISTERED source anchor in
# <workdir>/.scitex/clew/sources.json. stx.io.load records a file in
# file_hashes (a provenance EDGE) but does NOT register the ANCHOR; only
# `clew register-source` writes sources.json. Without this seam the whole
# scitex cohort would BLOCK at the gate. The solver must NOT self-register
# (else it could launder any read/fabricated value) — registration is a
# HOST action, from the DATA-ONLY allow-list cohortA_safe_sources.json.
#
# The PLAIN arm intentionally does NOT seed sources.json: its gate config
# (gate_config/plain.yaml) enforces ONLY `dataset-submission-format`, NOT
# `clew-source-reachability` — so the plain baseline needs no anchors.
#
# NAMESPACE: register-source runs INSIDE the capsule container (apptainer
# exec, reusing the emitted spec's OWN binds) so the registered anchor path
# equals the /input path the solver's stx.io.load will record. See
# _seed_sources.py for the full path-namespace rationale + the
# `--input-prefix` knob.
#
# Sourced by spartan_one_capsule.sh. Runs AFTER the /workdir leak-clear and
# the submit-gate seed, BEFORE the solver launch.

clew_seed_sources() {
    # $1 workdir   $2 capsule_id   $3 repo_root   $4 spec_path
    local workdir="${1:?clew_seed_sources: workdir required}"
    local capsule_id="${2:?clew_seed_sources: capsule_id required}"
    local root="${3:?clew_seed_sources: repo_root required}"
    local spec="${4:?clew_seed_sources: spec_path required}"

    # Escape hatch for intentional ungrounded / baseline runs (the scitex
    # gate will then BLOCK — that is the point of the flag).
    if [ "${CLEW_SKIP_SOURCE_SEED:-0}" = "1" ]; then
        echo "[seed-sources] CLEW_SKIP_SOURCE_SEED=1 -> skipping anchor seeding for ${capsule_id}" >&2
        return 0
    fi

    # Run under the repo venv python (has PyYAML/crypto via scitex) — the same
    # interpreter the launcher uses for _load_spartan_config.py.
    local pybin="${root}/.venv/bin/python"
    if [ ! -x "${pybin}" ]; then
        pybin="${PYTHON:-python3}"
    fi

    # SIGNED MODE (CLEW_SIGNED=1): seed a pre-signed, COMMITTED manifest +
    # signing.pub (copy, NOT re-register). register-source DROPS the signature,
    # so signed mode must NOT re-register. The committed manifest was signed
    # once on the host with the operator's off-tree key (`clew sign`); its
    # anchor path is already the /input/input container path the solver records.
    # No container exec, no solver-venv clew — a pure file copy. The in-container
    # gate (clew>=0.15) then enforces the signature: tampered/unsigned ->
    # UNTRUSTED -> grounds nothing -> BLOCK. See _seed_signed.py.
    if [ "${CLEW_SIGNED:-0}" = "1" ]; then
        echo "[seed-sources] CLEW_SIGNED=1 -> SIGNED-mode seed for ${capsule_id} (copy pre-signed manifest, no re-register)" >&2
        "${pybin}" "${root}/scripts/cohorts/_shared/launcher/_seed_sources.py" \
            --signed \
            --capsule "${capsule_id}" \
            --workdir "${workdir}"
        return $?
    fi

    # UNSIGNED path: per-run register-source from the DATA-ONLY allow-list
    # (SSoT on Spartan GPFS). Override via env.
    # Cohort-aware default: the active COHORT (A|B|C, uppercase — set by
    # spartan_one_capsule.sh which sources this file) selects the
    # per-cohort allow-list, e.g. COHORT=B -> cohortB_safe_sources.json.
    # The CLEW_COHORT_SAFE_SOURCES env override still takes precedence.
    local safe_sources="${CLEW_COHORT_SAFE_SOURCES:-/data/gpfs/projects/punim0264/${USER:-$(id -un)}/cohort${COHORT:-A}_safe_sources.json}"

    "${pybin}" "${root}/scripts/cohorts/_shared/launcher/_seed_sources.py" \
        --safe-sources "${safe_sources}" \
        --capsule "${capsule_id}" \
        --spec "${spec}" \
        --workdir "${workdir}"
}
