#!/bin/bash
# scripts/cohorts/_shared/launcher/_finalize.sh
#
# Post-solve finalize for spartan_one_capsule.sh. Extracted 2026-07-04
# (grounding-ledger PR) so the launcher stays under the 512-line cap —
# same sourced-helper pattern as _poll_guard.sh / _submit_gate.sh.
#
# `clew_finalize` runs AFTER `sac agents start` returns. It shares the
# caller's shell scope (sourced), so it reads the orchestrator's globals
# (NAME, RUNS_COHORT, CAPSULE_ID, SUBMIT_GATE_ON, ROOT, PYTHON,
# CLEW_MIN_SUBMISSION_MTIME). `exit N` inside the function terminates the
# whole script, exactly as the inline block did (poll-guard rc
# propagation).

clew_finalize() {
    # ------------------------------------------------------------------
    # Poll-guard for SAC #311 --broker-self async return.
    #
    # `sac agents start --broker-self --foreground --one-shot` returns
    # rc=0 the moment the broker acks the spawn (~8s), NOT when the agent
    # actually finishes. Under sbatch, the SLURM step would then end +
    # reap the ssh tunnel (litellm endpoint) + the capsule's mid-flight
    # LLM call would fail with TCP-refused and the capsule would die
    # silently — verified live on bm172 2026-06-06 (v2 diag).
    #
    # Extracted into _poll_guard.sh so the loop is testable in isolation
    # (tests/scripts/cohorts/_shared/launcher/test_poll_guard.sh).
    # ------------------------------------------------------------------
    local RT CLAIMS _POLL_GUARD POLL_RC
    # Per-agent runtime dir = <RUNTIME_DIR>/<name> (SAC state_dir_for).
    # 2026-07-04 inode fix: _node_local_env.sh pins
    # SCITEX_AGENT_CONTAINER_RUNTIME_DIR node-local (the runtime tree was
    # the 1.25M-file GPFS leak), so the poll-guard MUST read heartbeat.json
    # from that SAME root or it never sees the heartbeat and false-positives
    # "capsule died". Fall back to the GPFS default only when unset.
    RT="${SCITEX_AGENT_CONTAINER_RUNTIME_DIR:-${HOME}/.scitex/agent-container/runtime}/${NAME}"
    # Path must match the prompt's instruction (PROMPT_SCITEX_TRANSLATION_
    # FOR_CLEW.md / generic cohort-A submission shape): agent writes
    # /workdir/submission/submission.json, which the workdir bind maps to
    # ${RUNS_COHORT}/${CAPSULE_ID}/submission/submission.json on the host.
    CLAIMS="${RUNS_COHORT}/${CAPSULE_ID}/submission/submission.json"
    # Submission-gate: when the gate is active (either arm), the run is
    # "done" only once the submit command FINALIZES (writes the .accepted
    # marker after `scitex-dev gate` passes) — NOT when a raw draft
    # submission.json first appears. Point the poll-guard at the marker so
    # an ungated / gate-failing submission can never green the run; the
    # marker is freshly cleared in _prepare_workdir, so
    # CLEW_MIN_SUBMISSION_MTIME still guards staleness. The scorer keeps
    # reading submission/submission.json (unchanged), which by finalize
    # time is gate-validated. CLEW_SUBMIT_GATE=0 (baseline) keeps watching
    # submission.json.
    if [ "${SUBMIT_GATE_ON}" = "1" ]; then
        CLAIMS="${RUNS_COHORT}/${CAPSULE_ID}/submission/.accepted"
    fi

    # Source + invoke the poll-guard. Exit codes are propagated as-is:
    #   0 → submission arrived (success)
    #   3 → capsule died (no instance + stale heartbeat) without submission
    #   4 → poll timeout reached without submission
    _POLL_GUARD="${BASH_SOURCE[0]%/*}/_poll_guard.sh"
    if [ ! -f "${_POLL_GUARD}" ]; then
        echo "[spartan_one_capsule] FATAL: poll-guard helper not found at ${_POLL_GUARD}" >&2
        exit 5
    fi
    # shellcheck source=./_poll_guard.sh
    source "${_POLL_GUARD}"
    clew_poll_guard "${NAME}" "${RT}" "${CLAIMS}"
    POLL_RC=$?
    if [ "${POLL_RC}" -ne 0 ]; then
        exit "${POLL_RC}"
    fi

    # ------------------------------------------------------------------
    # Run-conditions POSTFLIGHT assertion (card harness-model-provenance-
    # unasserted). Harvest `message.model` from the persisted session JSONL
    # — the ONLY authoritative record of what the API actually served — into
    # run_manifest.json engine.model, and compare it against the pin.
    #
    # Both cohort-A arms ran 100% opus across 15,927 real assistant messages
    # while the spec pinned haiku, the docs said haiku, and the manifest said
    # null. Three sources disagreed and nothing compared them.
    #
    # Evaluated HERE (right after the submission lands) but the exit is
    # DEFERRED to the end of clew_finalize: the DAG render, the grounding
    # ledger and the cleanup below all still run, so a failed assertion loses
    # no evidence — it only refuses to let the run read as green.
    # ------------------------------------------------------------------
    local ASSERT_RC=0
    source "${BASH_SOURCE[0]%/*}/_run_conditions.sh"
    clew_assert_run_conditions postflight || ASSERT_RC=$?

    # ------------------------------------------------------------------
    # Post-step: render the Clew DAG to submission/dag.{svg,png} so the
    # operator can eyeball the per-capsule provenance graph alongside
    # submission.json by directory listing alone. Operator request msg
    # 1034, lead approval a2a 4899b3aa (candidate ii: host-side
    # post-step, no solver-side change).
    #
    # Non-blocking — render_dag.py always exits 0 and writes a
    # dag_status.txt describing what happened (rendered / render_failed
    # / no_clew_module / no_db). The capsule's submission.json + the
    # clew DB itself are the load-bearing artefacts; the figure is an
    # operator convenience.
    #
    # Set CLEW_SKIP_DAG_RENDER=1 to suppress (e.g. if running an
    # experiment that doesn't want the side-effect; rare).
    # ------------------------------------------------------------------
    if [ "${CLEW_SKIP_DAG_RENDER:-0}" != "1" ]; then
        local _RENDER_DAG="${ROOT}/scripts/cohorts/_shared/verify/render_dag.py"
        if [ -x "${_RENDER_DAG}" ] || [ -f "${_RENDER_DAG}" ]; then
            "${PYTHON}" "${_RENDER_DAG}" \
                --capsule-rundir "${RUNS_COHORT}/${CAPSULE_ID}" \
                --out-dir "${RUNS_COHORT}/${CAPSULE_ID}/submission" ||
                true
        else
            echo "[spartan_one_capsule] WARN: ${_RENDER_DAG} not found; skipping DAG render" >&2
        fi
    fi

    # ------------------------------------------------------------------
    # Post-step: emit the ROW-LEVEL grounding ledger to
    # submission/grounded_claim_ids.json from the PERSISTED per-capsule
    # Clew ledger, so the aggregate scorer + the completeness check read
    # per-claim grounding DIRECTLY instead of INFERRING it from
    # gate-acceptance.
    #
    # The Clew ledger is already GPFS-persisted: the solver's cwd is
    # /workdir, which apptainer binds to the persistent
    # ${RUNS_COHORT}/${CAPSULE_ID}, so
    # /workdir/.scitex/clew/{runtime/,}{db.sqlite,claims.json} survives
    # teardown (verified on the signed capsule-009 run). This step
    # DISTILLS that ledger into a run-dir artefact — and defensively
    # rescues a node-local Clew store (SCITEX_CLEW_DB_PATH) onto GPFS
    # first, should a future layout ever place it off the /workdir bind.
    # The node-local SAC state.db (/tmp/${USER}-sac-state/...) is
    # orchestration state, NOT the Clew claims ledger, so it is
    # intentionally not copied.
    #
    # Non-blocking — emit_grounding_ledger.py always exits 0 and writes a
    # grounding_ledger_status.txt (ledger_written / no_ledger / error).
    # Set CLEW_SKIP_GROUNDING_LEDGER=1 to suppress.
    # ------------------------------------------------------------------
    if [ "${CLEW_SKIP_GROUNDING_LEDGER:-0}" != "1" ]; then
        local _GROUND_LEDGER="${ROOT}/scripts/cohorts/_shared/verify/emit_grounding_ledger.py"
        if [ -x "${_GROUND_LEDGER}" ] || [ -f "${_GROUND_LEDGER}" ]; then
            "${PYTHON}" "${_GROUND_LEDGER}" \
                --capsule-rundir "${RUNS_COHORT}/${CAPSULE_ID}" \
                --out-dir "${RUNS_COHORT}/${CAPSULE_ID}/submission" ||
                true
        else
            echo "[spartan_one_capsule] WARN: ${_GROUND_LEDGER} not found; skipping grounding ledger" >&2
        fi
    fi

    # ------------------------------------------------------------------
    # Post-submission runtime cleanup (inode-incident fix, 2026-07-06;
    # oracle amended 2026-07-28 — ADR-0013).
    # Only reached on poll-guard rc=0 (submission landed) — a failed run
    # already `exit`ed above with its full runtime intact for debugging.
    # Purges REGENERABLE runtime (solver envs, conda/pip caches, stray
    # scratch) from the GPFS run dir so per-capsule small-file churn
    # can't re-wedge punim0264's inode quota. WHICH dirs are regenerable
    # is decided structurally by `scitex-storage find-recipe`, not by a
    # dir-name list. Keeps every result-bearing + post-hoc-analysis
    # artefact (submission/, sessions/, .scitex/clew, data/results).
    # Launcher-level half of the shared fix; neurovista owns the
    # drain-worker session-dir tar.gz.
    #
    # DRY-RUN BY DEFAULT: nothing is deleted unless the operator sets
    # CLEW_POSTRUN_CLEANUP_ARMED=1. CLEW_SKIP_POSTRUN_CLEANUP=1 opts out
    # of the step entirely.
    #
    # rc=6 means the DETECTOR ITSELF is missing / renamed / broken, so
    # nothing was examined and nothing was reclaimed. That must be LOUD
    # — a dead instrument reporting "~0 inodes freed" is precisely the
    # false-green this ADR amendment exists to remove. It is NOT,
    # however, a reason to fail a capsule whose scientific result
    # already landed and is already scored: housekeeping is not the
    # experiment. So by default we shout and continue.
    # Set CLEW_POSTRUN_CLEANUP_STRICT=1 to make it fatal instead.
    # ------------------------------------------------------------------
    local _POSTRUN_CLEANUP="${BASH_SOURCE[0]%/*}/_post_submission_cleanup.sh"
    local _CLEANUP_RC=0
    if [ -f "${_POSTRUN_CLEANUP}" ]; then
        # shellcheck source=./_post_submission_cleanup.sh
        source "${_POSTRUN_CLEANUP}"
        clew_post_submission_cleanup "${RUNS_COHORT}/${CAPSULE_ID}" ||
            _CLEANUP_RC=$?
        if [ "${_CLEANUP_RC}" -ne 0 ]; then
            echo "[spartan_one_capsule] ERROR: post-run cleanup did NOT run (rc=${_CLEANUP_RC}) — the regenerable-detector is unavailable; ZERO inodes were reclaimed for ${CAPSULE_ID}. Do not read this run as 'cleaned'." >&2
            if [ "${CLEW_POSTRUN_CLEANUP_STRICT:-0}" = "1" ]; then
                echo "[spartan_one_capsule] CLEW_POSTRUN_CLEANUP_STRICT=1 → treating the dead cleanup oracle as fatal" >&2
                exit "${_CLEANUP_RC}"
            fi
        fi
    else
        echo "[spartan_one_capsule] WARN: ${_POSTRUN_CLEANUP} not found; skipping post-run cleanup" >&2
    fi

    # Deferred fail-loud: every artefact above is emitted first, THEN the
    # run-conditions verdict decides the capsule's exit status. rc=9.
    if [ "${ASSERT_RC}" -ne 0 ]; then
        echo "[spartan_one_capsule] FAILED ${NAME}: run conditions NOT verified (rc=${ASSERT_RC})." >&2
        echo "[spartan_one_capsule]   artefacts were emitted; see submission/run_manifest.json 'assertions'." >&2
        exit "${ASSERT_RC}"
    fi

    echo "[spartan_one_capsule] DONE ${NAME} at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "[spartan_one_capsule] submission: ${CLAIMS}"
}

# EOF
