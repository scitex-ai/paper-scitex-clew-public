#!/bin/bash
# scripts/cohorts/_shared/launcher/_run_conditions.sh
#
# Run-condition RECORDING + fail-loud ASSERTION for one capsule.
# Extracted from spartan_one_capsule.sh 2026-07-28 (cards
# harness-plain-arm-carries-treatment-skill / harness-model-provenance-
# unasserted) — same sourced-helper pattern as _prepare_workdir.sh /
# _engine_preflight.sh / _finalize.sh.
#
# Two functions, called at two moments:
#
#   clew_emit_run_manifest   BEFORE the solve. Stamps
#                            submission/run_manifest.json with the
#                            run-start-KNOWABLE versions AND the RESOLVED
#                            per-arm config read back out of the emitted
#                            spec (claude.model pin + claude.skills).
#                            Non-blocking by contract: the emitter always
#                            exits 0; recording is not asserting.
#
#   clew_assert_run_conditions <stage>   The assertion. `preflight` runs
#                            BEFORE `sac agents start` (nothing burnt yet)
#                            and checks the arm's skill set, arm separation
#                            (the positive control: the plain baseline must
#                            carry ZERO scitex-only markers) and the model
#                            pin. `postflight` runs after the solve and
#                            compares the pin against the model the API
#                            ACTUALLY served, harvested from the session
#                            JSONL — the only authoritative record.
#
# Why the assertion is the fix and the conditional is not: the plain arm
# requested the treatment skill for weeks because the emitted spec was
# never read back, and an opus run wore a haiku label for three days
# because the pin was never compared with what was served. A pin that is
# not asserted is a comment.
#
# Contract: sourced (shares the caller's scope), reads ROOT / PYTHON /
# RUNS_COHORT / CAPSULE_ID / ARM / SPEC / NAME / COHORT. `exit N` inside
# these functions terminates the whole script, exactly like the inline
# blocks they replace.
#
# Exit codes: 8 (preflight failed), 9 (postflight failed).
#
# Knobs:
#   CLEW_SKIP_RUN_MANIFEST=1   skip the manifest emission (recording only).
#   CLEW_SKIP_RUN_ASSERT=1     skip the ASSERTION for a deliberate degraded
#                              run. Prints a loud WARN and records
#                              assertions.<stage>.skipped in the manifest,
#                              so a skipped run never reads as verified.
#   CLEW_EXPECTED_MODEL=<m>    this run's declared model, checked against
#                              the emitted pin at preflight. Falls back to
#                              CLEW_CLAUDE_MODEL, then to the recorded pin.

clew_emit_run_manifest() {
    [ "${CLEW_SKIP_RUN_MANIFEST:-0}" = "1" ] && return 0
    local emitter="${ROOT}/scripts/cohorts/_shared/verify/emit_run_manifest.py"
    if [ ! -f "${emitter}" ]; then
        echo "[run-conditions] WARN: ${emitter} not found; skipping run manifest" >&2
        return 0
    fi
    NAME="${NAME}" COHORT="${COHORT}" COHORT_ARM="${ARM}" \
        CAPSULE_ID="${CAPSULE_ID}" \
        "${PYTHON}" "${emitter}" \
        --capsule-rundir "${RUNS_COHORT}/${CAPSULE_ID}" \
        --out-dir "${RUNS_COHORT}/${CAPSULE_ID}/submission" \
        --repo-root "${ROOT}" \
        --spec "${SPEC}" || true
}

clew_assert_run_conditions() {
    local stage="${1:?stage required: preflight | postflight}"
    local asserter="${ROOT}/scripts/cohorts/_shared/verify/assert_run_conditions.py"
    local rc=0
    if [ ! -f "${asserter}" ]; then
        echo "FATAL [run-conditions/${stage}]: asserter missing at ${asserter}." >&2
        echo "  Refusing to run unverified — a missing guard is not a passing guard." >&2
        [ "${stage}" = "preflight" ] && exit 8
        exit 9
    fi
    "${PYTHON}" "${asserter}" \
        --stage "${stage}" \
        --capsule-rundir "${RUNS_COHORT}/${CAPSULE_ID}" \
        --spec "${SPEC}" \
        --arm "${ARM}" \
        --repo-root "${ROOT}" || rc=$?
    return "${rc}"
}

# EOF
