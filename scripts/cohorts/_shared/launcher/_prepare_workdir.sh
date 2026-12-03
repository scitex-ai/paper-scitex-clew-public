#!/bin/bash
# scripts/cohorts/_shared/launcher/_prepare_workdir.sh
#
# Per-capsule /workdir preparation for spartan_one_capsule.sh. Extracted
# 2026-07-04 (grounding-ledger PR) so the launcher stays under the
# 512-line cap — same sourced-helper pattern as _poll_guard.sh /
# _submit_gate.sh / _autocompact.sh.
#
# `clew_prepare_workdir` runs AFTER spec generation and BEFORE
# `sac agents start`. It shares the caller's shell scope (sourced, not a
# subshell), so it reads the orchestrator's globals (RUNS_COHORT,
# CAPSULE_ID, ARM, ROOT, SPEC, SUBMIT_GATE_ON) and EXPORTS
# CLEW_MIN_SUBMISSION_MTIME for the later poll-guard. `exit N` inside the
# function terminates the whole script, exactly as the inline block did.

clew_prepare_workdir() {
    # ------------------------------------------------------------------
    # Leak-guard: CLEAR the per-capsule /workdir before every run.
    #
    # ${RUNS_COHORT}/${CAPSULE_ID} is a PERSISTENT GPFS dir bound at
    # /workdir AND it is the agent's cwd. A prior run leaves its whole
    # SciTeX project there (data/, results/, scripts/, .scitex/,
    # data/log_*.txt). A fresh agent can then READ the prior run's outputs
    # instead of recomputing -- verified leak on capsule-0220918
    # 2026-06-24: the agent reported "previous run output already present
    # in data/log_evaluate.txt" (a file whose mtime is 2026-06-11 -- never
    # re-run) and submitted those numbers. The leak-safe /input is fine
    # (it symlinks to the scitex-dataset for_solver staging); this is
    # purely the writable scratch retaining state across runs.
    #
    # Archive any non-empty existing run to .old/<capsule>-<ts>
    # (constitution: cleanup -> .old/, never a silent rm) so every run
    # starts from an EMPTY /workdir. Override with CLEW_KEEP_WORKDIR=1 for
    # an intentional resume/debug.
    # ------------------------------------------------------------------
    if [ "${CLEW_KEEP_WORKDIR:-0}" != "1" ] &&
        [ -d "${RUNS_COHORT}/${CAPSULE_ID}" ] &&
        [ -n "$(ls -A "${RUNS_COHORT}/${CAPSULE_ID}" 2>/dev/null)" ]; then
        _WD_ARCHIVE_TS="$(date +%Y%m%dT%H%M%S)"
        mkdir -p "${RUNS_COHORT}/.old"
        mv "${RUNS_COHORT}/${CAPSULE_ID}" \
            "${RUNS_COHORT}/.old/${CAPSULE_ID}-${_WD_ARCHIVE_TS}"
        echo "[spartan_one_capsule] leak-guard: archived stale /workdir -> ${RUNS_COHORT}/.old/${CAPSULE_ID}-${_WD_ARCHIVE_TS}"
        unset _WD_ARCHIVE_TS
    fi

    # Ensure the bind source for /workdir exists. apptainer FATALs on
    # missing mount sources before the SDK ever boots ("mount source ...
    # doesn't exist"). Pre-create the per-capsule writable scratch dir
    # so the first task in an array doesn't race.
    mkdir -p "${RUNS_COHORT}/${CAPSULE_ID}"
    # Pre-create the per-capsule /opt/tmp bind source on host disk so
    # heavy /tmp users (TF/Keras, BERT, ...) don't saturate apptainer's
    # 64 MiB --writable-tmpfs overlay. Mirrors SAC PR #337's planned
    # upstream default. _emit.build_spec emits the bind
    # `<workdir>/.opt-tmp:/opt/tmp:rw`; this mkdir is the matching
    # pre-flight on the host side so apptainer doesn't FATAL on a
    # missing bind source.
    # 2026-07-04 inode fix: source the /opt/tmp bind from the node-local
    # CLEW_OPT_TMP_BASE (set by _node_local_env.sh under $TMPDIR NVMe) when
    # present, so heavy container tmp + the apptainer-env cache redirects
    # never write to the GPFS RUNS_DIR (whose punim0264 inode quota is full
    # — even a single mkdir there EDQUOTs). generate.py emits the matching
    # `<base>/.opt-tmp` bind source. Unset -> GPFS default (CI / bare-host).
    mkdir -p "${CLEW_OPT_TMP_BASE:-${RUNS_COHORT}/${CAPSULE_ID}}/.opt-tmp"
    # Pre-create the per-capsule sessions/ bind source (paired with the
    # emitter's `<workdir>/sessions:/home/agent/.claude/projects:rw` bind,
    # added 2026-07-01 to persist the Claude Code jsonl transcript for
    # post-hoc solver traceability per operator directive). Without this,
    # apptainer FATALs on a missing bind source before the container ever
    # starts — same class of failure as .opt-tmp above.
    mkdir -p "${RUNS_COHORT}/${CAPSULE_ID}/sessions"

    # ------------------------------------------------------------------
    # Wrong-green prevention: clear any stale submission.json from a prior
    # run on the same path AND export this run's start timestamp so the
    # poll-guard rejects any submission older than this moment as stale.
    #
    # Background: 2026-06-06 a leftover submission.json from a morning
    # de-risk caused poll_guard to fire SUCCESS at t+30s on the same path
    # the new run was using. spartan_one_capsule.sh returned rc=0 even
    # though no fresh work had happened. Both defences are cheap and the
    # rm alone fixes the immediate case; the mtime gate covers edge cases
    # where the file is re-introduced mid-run (e.g. an interrupted
    # cleanup, two parallel runs racing the same path).
    #
    # Path mirrors the CLAIMS variable in _finalize.sh — keep in sync if
    # that layout ever changes.
    # ------------------------------------------------------------------
    RUN_START_TS="$(date +%s)"
    mkdir -p "${RUNS_COHORT}/${CAPSULE_ID}/submission"
    rm -f "${RUNS_COHORT}/${CAPSULE_ID}/submission/submission.json"
    # Also clear any stale gate-accepted marker so a prior run's PASS
    # can't green a new run before its own submit command re-runs the gate.
    rm -f "${RUNS_COHORT}/${CAPSULE_ID}/submission/.accepted"
    export CLEW_MIN_SUBMISSION_MTIME="${RUN_START_TS}"
    echo "[spartan_one_capsule] cleared stale submission + CLEW_MIN_SUBMISSION_MTIME=${RUN_START_TS}"

    # Seed the submit command + PER-ARM gate config INSIDE the capsule
    # workdir (submission-gate PR 2026-07-04). Both arms go through the
    # gate; the seeded <workdir>/.scitex/dev/config.yaml carries the arm's
    # enforce list (the in-capsule gate walks UP from /workdir, which has
    # no repo parent, so without this the gate would run warn-default).
    # See _submit_gate.sh.
    if [ "${SUBMIT_GATE_ON}" = "1" ]; then
        # shellcheck source=_submit_gate.sh
        . "${BASH_SOURCE[0]%/*}/_submit_gate.sh"
        clew_seed_submit_gate "${RUNS_COHORT}/${CAPSULE_ID}" "${ARM}" "${ROOT}"
    fi

    # Seed the per-capsule clew SOURCE ANCHORS — SCITEX ARM ONLY, gate-on
    # only (sources-seeding PR 2026-07-04). The scitex gate enforces
    # clew-source-reachability: a value-grounded claim grounds only against
    # a REGISTERED anchor in <workdir>/.scitex/clew/sources.json.
    # stx.io.load records file_hashes (a provenance edge) but NOT the
    # anchor; only `clew register-source` writes sources.json — and the
    # solver must NOT self-register (integrity), so the HOST seeds it here
    # from the DATA-ONLY allow-list. register-source runs INSIDE the
    # container (apptainer exec, reusing this run's spec binds) so the
    # anchor path == the /input path the solver records. The PLAIN arm
    # skips this: plain.yaml enforces only dataset-submission-format (no
    # source-reachability), so it needs no anchors. See _seed_sources.sh /
    # _seed_sources.py for the namespace detail + the deployment note.
    # Runs AFTER the /workdir clear + submit-gate seed, BEFORE the solve.
    if [ "${SUBMIT_GATE_ON}" = "1" ] && [ "${ARM}" = "scitex" ]; then
        # shellcheck source=_seed_sources.sh
        . "${BASH_SOURCE[0]%/*}/_seed_sources.sh"
        clew_seed_sources "${RUNS_COHORT}/${CAPSULE_ID}" "${CAPSULE_ID}" "${ROOT}" "${SPEC}"
    fi
}

# EOF
