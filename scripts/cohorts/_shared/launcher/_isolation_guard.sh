#!/bin/bash
# scripts/cohorts/_shared/launcher/_isolation_guard.sh
#
# MANDATORY ISOLATION GUARD — fix/capsule-isolation-harness (2026-06-10).
#
# Sourced by spartan_one_capsule.sh BEFORE any cohort work. Verifies
# that both `apptainer` and `sac` resolve in PATH; otherwise fails
# loud with rc=6 + a recovery hint.
#
# This launcher is the ONLY supported entrypoint for running cohort
# capsules. Capsules MUST run inside an apptainer container brokered
# by SAC so the mount-discipline emitted in spec.yaml is the actual
# on-disk truth (not a doc-only suggestion).
#
# The previously-supported `scripts/pilot_haiku/runner.py` host-process
# escape hatch was deleted in the same PR — it ran the Claude Agent
# SDK directly in the host process with the entire capsule (including
# `results/` ground-truth artefacts) on the host filesystem, enabling
# a confirmed read-through cheat (operator_inspect_demo
# capsule-0220918 transcript.jsonl L19, L63: agent read
# `code/dump/log_evaluate.txt` + `results/classification/`).
#
# NO escape hatch (LOCAL=1, NO_ISOLATION, SKIP_APPTAINER, ...) is
# accepted. The guard is unconditional.

clew_assert_isolation_tools() {
    local _tool
    for _tool in apptainer sac; do
        if ! command -v "${_tool}" >/dev/null 2>&1; then
            echo "FATAL [capsule-isolation]: '${_tool}' not found in PATH." >&2
            echo "  This launcher REQUIRES SAC + apptainer for mount-discipline" >&2
            echo "  enforcement. There is no host-process escape hatch." >&2
            echo "  Recovery:" >&2
            echo "    - On Spartan: source scripts/cohorts/_shared/launcher/spartan_preamble.sh first." >&2
            echo "    - Locally:    install apptainer + sac, or run in the SAC-base SIF." >&2
            echo "  PATH=${PATH}" >&2
            return 6
        fi
    done
    return 0
}

# EOF
