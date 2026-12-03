#!/usr/bin/env bash
# local_one_capsule_tui.sh — stand up ONE end-to-end scitex-arm solver run
# on the LOCAL host (SAC runtime=tui), with SUBMIT-GATE parity to the
# Spartan launcher (spartan_one_capsule.sh).
#
# Launches one of the six tracked local specs
#   <repo>/.scitex/agent-container/agents/clew-a-00{1..6}-scitex-haiku-tui/spec.yaml
# (default clew-a-001; select with --agent <name> or $CLEW_LOCAL_AGENT).
#
# It is deliberately NOT the 600-line emitter — one capsule, one attempt —
# but it now runs the SAME pre-run gate seeding + post-run artefact emission
# the Spartan path gets (submission-gate PR 2026-07-04; local parity
# 2026-07-08). Concretely, before `sac agents start`:
#   * mkdir <workspace>/submission/ + clear stale submission.json/.accepted
#     (wrong-green prevention, mirrors _prepare_workdir.sh) and export
#     CLEW_MIN_SUBMISSION_MTIME (parity; nothing local consumes it yet).
#   * verify_gate_available.sh — fail-loud assert that every enforced gate
#     check is registered (CLEW_GATE_REQUIRED=0 is the documented opt-out).
#   * clew_seed_submit_gate (SOURCED from _submit_gate.sh — the same helper
#     Spartan uses): seeds <workspace>/.scitex/clew_submit.py + the per-arm
#     gate config <workspace>/.scitex/dev/config.yaml.
#   * clew_seed_sources (SOURCED from _seed_sources.sh, scitex arm + gate on):
#     registers the DATA-ONLY source anchors in-container. Local namespace:
#     the specs bind the capsule at /capsule (not Spartan's /input) and the
#     workspace at /work (not /workdir), so CLEW_SOURCE_INPUT_PREFIX defaults
#     to /capsule/input and CLEW_SOURCE_PWD to /work here. The safe-sources
#     allow-list must be provided via $CLEW_COHORT_SAFE_SOURCES on this host
#     (the Spartan GPFS default does not exist locally) — _seed_sources.py
#     fails LOUD with that exact hint otherwise. CLEW_SKIP_SOURCE_SEED=1 /
#     CLEW_SIGNED=1 escape hatches pass through unchanged.
#   * stage_skills.py: stage the solver skills from the INSTALLED packages
#     (fail loud), then lint_solver_leaks.py: refuse (rc=10) to launch when
#     any solver-facing text carries benchmark names / capsule ids / dataset
#     paths / the project name (CLEW_SKIP_LEAK_LINT=1 = loud opt-out).
#   * emit_run_manifest.py (run-versioning parity 2026-07-11, mirrors PR
#     #196): non-blocking run-START provenance manifest at
#     <workspace>/submission/run_manifest.json. CLEW_SKIP_RUN_MANIFEST=1
#     opts out, exactly like the Spartan path.
# And after `sac agents start` returns: best-effort, non-fatal emission of
# submission/dag.{svg,png} + submission/grounded_claim_ids.json (mirrors
# _finalize.sh's render_dag.py + emit_grounding_ledger.py post-steps). A TUI
# run usually outlives the start command (detach) — re-run this script with
# --finalize-only AFTER the run completes to emit the artefacts without
# re-clearing or re-seeding anything.
#
# Leak-safety:
#   * The specs mount ONLY their listed binds (/capsule:ro, /work:rw,
#     /opt/tmp:rw, dev-src overlays, sessions) — no whole-home bind.
#   * to_home baselines: the PROJECT baseline resolves to
#     <repo>/.scitex/agent-container/agents/_shared/to_home (a symlink to the
#     CURATED scripts/harness/to_home tree — skills + the clew-verify Stop
#     hook the specs document). We do NOT override it. The USER-level
#     fleet-wide baseline (~/.scitex/agent-container/agents/_shared/to_home —
#     the operator's tree) IS excluded by pointing
#     SAC_USER_TO_HOME_BASELINE at a non-dir (SAC's documented sandboxed-
#     solver opt-out), so a solver can never pull the operator's full skill
#     tree. This replaces the old empty-SAC_TO_HOME_BASELINE trick, which
#     would now also suppress the curated harness baseline the specs need.
#   * eval/{answers.jsonl,evaluate.py} is NEVER bound. Score HOST-SIDE only,
#     after the run (see SCORE below).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"

# ---------------------------------------------------------------------------
# Args: [--agent <name>] [--finalize-only] [passthrough args -> sac agents start]
# ---------------------------------------------------------------------------
AGENT_NAME="${CLEW_LOCAL_AGENT:-clew-a-001-scitex-haiku-tui}"
FINALIZE_ONLY=0
while [ $# -gt 0 ]; do
    case "$1" in
    --agent)
        AGENT_NAME="${2:?--agent needs a value}"
        shift 2
        ;;
    --finalize-only)
        FINALIZE_ONLY=1
        shift
        ;;
    *)
        break
        ;;
    esac
done

SPEC="$ROOT/.scitex/agent-container/agents/$AGENT_NAME/spec.yaml"
# The six local specs are all the SCITEX arm (labels in each spec.yaml);
# the arm selects the seeded gate config (gate_config/<arm>.yaml).
ARM="scitex"

echo "=== preflight ==="
[ -f "$SPEC" ] || {
    echo "FATAL: spec missing: $SPEC" >&2
    exit 1
}

# Capsule id from the spec's metadata.labels.capsule (SSoT — the specs pin
# their capsule; deriving it here keeps launcher + spec in lockstep).
CAPSULE_ID="$(awk '$1 == "capsule:" {print $2; exit}' "$SPEC")"
[ -n "$CAPSULE_ID" ] || {
    echo "FATAL: could not read metadata.labels.capsule from $SPEC" >&2
    exit 1
}

# Capsule-corpus root. The path SUFFIX below is mirrored from the SSoT,
# ``scripts/cohorts/_shared/spec/_config.py`` COHORTS["A"].capsule_root_rel.
# It is duplicated here rather than sourced because this launcher runs on
# Spartan compute nodes with no guaranteed python import path; the literal
# is kept honest mechanically by
# ``tests/scripts/cohorts/dataset/test_corpus_path_ssot.py``, which fails if
# this line and the SSoT ever diverge. If you change the corpus location,
# change ``_config.py`` FIRST and let that test tell you to update this line.
CAPSULE="$HOME/.scitex/dataset/ai-for-science/corebench/for_solver/$CAPSULE_ID"
EVAL_DIR="$HOME/.scitex/dataset/ai-for-science/corebench/eval"
WORKSPACE="$HOME/.scitex/agent-container/runtime/agents/$AGENT_NAME"
SUBMISSION="$WORKSPACE/submission/submission.json"
ACCEPTED="$WORKSPACE/submission/.accepted"

# Post-step python: repo venv when present (has PyYAML via scitex), else
# python3 — same resolution as _seed_sources.sh.
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
[ -x "$PYTHON" ] || PYTHON="python3"

# ---------------------------------------------------------------------------
# Post-run artefact emission — the minimal local mirror of _finalize.sh's
# render_dag.py + emit_grounding_ledger.py post-steps. Best-effort and
# non-fatal by design (the scripts always exit 0 and write *_status.txt);
# the submission + clew store are the load-bearing artefacts. Honors the
# same CLEW_SKIP_DAG_RENDER / CLEW_SKIP_GROUNDING_LEDGER opt-outs.
# ---------------------------------------------------------------------------
emit_run_artifacts() {
    if [ -f "$ACCEPTED" ]; then
        echo "[local_one_capsule] gate-accepted marker present: $ACCEPTED"
    elif [ -f "$SUBMISSION" ]; then
        echo "[local_one_capsule] draft submission present but NOT gate-accepted (no $ACCEPTED yet)"
    else
        echo "[local_one_capsule] no submission yet under $WORKSPACE/submission/"
        echo "[local_one_capsule]   (TUI runs outlive 'sac agents start' — after the run completes, emit"
        echo "[local_one_capsule]    the DAG + grounding ledger with:"
        echo "[local_one_capsule]    bash ${BASH_SOURCE[0]} --agent $AGENT_NAME --finalize-only)"
        return 0
    fi
    if [ "${CLEW_SKIP_DAG_RENDER:-0}" != "1" ]; then
        "$PYTHON" "$ROOT/scripts/cohorts/_shared/verify/render_dag.py" \
            --capsule-rundir "$WORKSPACE" \
            --out-dir "$WORKSPACE/submission" || true
    fi
    if [ "${CLEW_SKIP_GROUNDING_LEDGER:-0}" != "1" ]; then
        "$PYTHON" "$ROOT/scripts/cohorts/_shared/verify/emit_grounding_ledger.py" \
            --capsule-rundir "$WORKSPACE" \
            --out-dir "$WORKSPACE/submission" || true
    fi
    # Run-conditions POSTFLIGHT — REPORT-ONLY on this path, deliberately.
    # It harvests the served model from the session JSONL into
    # run_manifest.json engine.model and prints the verdict, but does NOT
    # gate: a TUI run outlives `sac agents start`, so this script has no
    # reliable "the solve finished" moment to gate on (see the message
    # emitted above when no submission exists yet). The GATING copy lives on
    # the Spartan experiment path (_finalize.sh, rc=9), which is the path
    # that produces paper results. Verdicts still land in the manifest here,
    # so a local run is never silently assumed verified.
    echo "[local_one_capsule] run-conditions postflight (REPORT-ONLY on the local TUI path)"
    "$PYTHON" "$ROOT/scripts/cohorts/_shared/verify/assert_run_conditions.py" \
        --stage postflight \
        --capsule-rundir "$WORKSPACE" \
        --spec "$SPEC" \
        --arm "$ARM" \
        --repo-root "$ROOT" || true
}

if [ "$FINALIZE_ONLY" = "1" ]; then
    echo "=== finalize-only: emit run artefacts (no re-seed, no start) ==="
    emit_run_artifacts
    exit 0
fi

[ -d "$CAPSULE" ] || {
    echo "FATAL: capsule missing: $CAPSULE" >&2
    exit 1
}
command -v sac >/dev/null || {
    echo "FATAL: sac not on PATH" >&2
    exit 1
}

# Exclude the USER-level fleet-wide to_home baseline (non-dir = SAC's
# documented opt-out) so the solver's $HOME stays spec-pinned; the PROJECT
# baseline (<repo>/.scitex/agent-container/agents/_shared/to_home -> the
# curated scripts/harness/to_home) still applies. See leak-safety header.
export SAC_USER_TO_HOME_BASELINE="${SAC_USER_TO_HOME_BASELINE:-/nonexistent-sac-user-baseline-optout}"

# Pre-create the bind sources the spec mounts (apptainer FATALs on a missing
# bind source before the SDK ever boots): /work workspace, real-disk
# /opt/tmp, and the persisted sessions/ transcript dir.
mkdir -p "$WORKSPACE/.opt-tmp" "$WORKSPACE/sessions"

# ---------------------------------------------------------------------------
# Wrong-green prevention (mirrors _prepare_workdir.sh): clear any stale
# submission + gate-accepted marker from a prior run on the same path, and
# export this run's start timestamp. Nothing local consumes the mtime gate
# yet (no poll-guard here) — exported for parity so a future local poll
# inherits the same staleness contract.
# ---------------------------------------------------------------------------
mkdir -p "$WORKSPACE/submission"
rm -f "$SUBMISSION" "$ACCEPTED"
export CLEW_MIN_SUBMISSION_MTIME="$(date +%s)"
echo "[local_one_capsule] cleared stale submission + CLEW_MIN_SUBMISSION_MTIME=$CLEW_MIN_SUBMISSION_MTIME"

# ---------------------------------------------------------------------------
# Submission gate — seed + verify (parity with spartan_one_capsule.sh).
#
# The submit command + per-arm gate config are seeded UNCONDITIONALLY: the
# local specs' autonomous loop only ends on the CLEW_SUBMISSION_ACCEPTED
# sentinel, which ONLY the seeded clew_submit.py prints — even a
# CLEW_GATE_REQUIRED=0 degrade run needs the script (it then finalizes with
# a loud warning instead of running the gate; see clew_submit.py).
# ---------------------------------------------------------------------------
# shellcheck source=_submit_gate.sh
. "$HERE/_submit_gate.sh"
clew_seed_submit_gate "$WORKSPACE" "$ARM" "$ROOT"

if [ "${CLEW_GATE_REQUIRED:-1}" != "0" ]; then
    # Fail-loud pre-run verify: every id the cohort ENFORCES must be
    # registered in the gate env, else the gate would run half-enforced.
    # GATE_CMD may point at the SIF's scitex-dev for the authoritative
    # in-container check (see verify_gate_available.sh header).
    echo "[local_one_capsule] pre-run gate verify (CLEW_GATE_REQUIRED=0 to skip)"
    bash "$HERE/verify_gate_available.sh" || {
        rc=$?
        echo "[local_one_capsule] FATAL: submission gate is not fully registered (rc=$rc) — aborting launch." >&2
        echo "[local_one_capsule]   Install scitex-dev + scitex-clew + scitex-dataset (requirements-gate.txt)," >&2
        echo "[local_one_capsule]   or set CLEW_GATE_REQUIRED=0 for a deliberate, ungated (baseline-style) run." >&2
        exit "$rc"
    }

    # Per-capsule clew SOURCE ANCHORS — scitex arm only (the gate's
    # clew-source-reachability grounds claims only against registered
    # anchors). Local bind namespace: /capsule/input + /work (see header).
    if [ "$ARM" = "scitex" ]; then
        export CLEW_SOURCE_INPUT_PREFIX="${CLEW_SOURCE_INPUT_PREFIX:-/capsule/input}"
        export CLEW_SOURCE_PWD="${CLEW_SOURCE_PWD:-/work}"
        # shellcheck source=_seed_sources.sh
        . "$HERE/_seed_sources.sh"
        clew_seed_sources "$WORKSPACE" "$CAPSULE_ID" "$ROOT" "$SPEC"
    fi
else
    echo "[local_one_capsule] WARNING: CLEW_GATE_REQUIRED=0 — skipping the pre-run gate verify" >&2
    echo "[local_one_capsule]   and the source-anchor seeding. clew_submit.py will finalize UNGATED" >&2
    echo "[local_one_capsule]   (baseline-style). This is the documented degrade path, opt-in only." >&2
    # Forward the opt-out into the container (spec env is static; apptainer
    # injects APPTAINERENV_* into the container env even under --cleanenv).
    export APPTAINERENV_CLEW_GATE_REQUIRED="0"
fi

# ---------------------------------------------------------------------------
# Solver skills — staged from the INSTALLED packages (no tracked copies, so
# no drift): scitexification from scitex-dev, companions from their own
# packages, into the gitignored scripts/harness/to_home/.claude/skills/.
# Fail loud (exit 2) if a package or its skill dir is missing. Runs before
# the run manifest so the manifest hashes exactly what the solver receives.
# ---------------------------------------------------------------------------
"$PYTHON" "$ROOT/scripts/harness/stage_skills.py" || {
    rc=$?
    echo "[local_one_capsule] FATAL: could not stage solver skills from installed packages (rc=$rc)." >&2
    exit "$rc"
}

# ---------------------------------------------------------------------------
# Solver-facing LEAK LINT (card exp-p0-strip-task-specific-20261116): the
# spec mission, templates, /prompts, gate config and the staged $HOME tree
# must carry no benchmark names, capsule ids, dataset paths or this
# project's name. GATING (rc=10). CLEW_SKIP_LEAK_LINT=1 is a deliberate,
# loud opt-out — a run launched with it is NOT a clean-principle run.
# ---------------------------------------------------------------------------
if [ "${CLEW_SKIP_LEAK_LINT:-0}" = "1" ]; then
    echo "[local_one_capsule] WARNING: CLEW_SKIP_LEAK_LINT=1 — solver-facing leak lint SKIPPED;" >&2
    echo "[local_one_capsule]   this run may hand task-specific text to the solver." >&2
else
    "$PYTHON" "$ROOT/scripts/cohorts/_shared/verify/lint_solver_leaks.py" \
        --repo-root "$ROOT" || {
        echo "[local_one_capsule] FATAL: solver-facing materials leak task-specific terms — aborting launch." >&2
        exit 10
    }
fi

# ---------------------------------------------------------------------------
# Run-START provenance manifest (card clew-harness-run-versioning — local
# parity with spartan_one_capsule.sh, PR #196): stamp
# submission/run_manifest.json with the run-start-KNOWABLE versions (harness
# git commit, spec-pinned SIF image + model, staged skill hashes) BEFORE
# `sac agents start`, so the manifest exists even if the solver never
# submits. Spartan-only facts (SLURM job/node, Qwen engine discovery) stay
# explicit nulls — the emitter's null/_deferred discipline never fabricates
# them; we pass only what THIS host genuinely knows: the agent name, the
# spec's cohort/arm/capsule identity, and the spec-pinned image + model.
# Non-blocking: the emitter always exits 0 and `|| true` means a manifest
# failure never aborts the run. Opt out with CLEW_SKIP_RUN_MANIFEST=1.
# ---------------------------------------------------------------------------
if [ "${CLEW_SKIP_RUN_MANIFEST:-0}" != "1" ]; then
    _RUN_MANIFEST="$ROOT/scripts/cohorts/_shared/verify/emit_run_manifest.py"
    if [ -f "$_RUN_MANIFEST" ]; then
        # Cohort / image / model from the spec (SSoT — same awk idiom as
        # CAPSULE_ID above); a leading ~ in the image path is expanded so
        # the emitter's exists-probe checks the real path. Empty values
        # are fine: the emitter records explicit nulls, never guesses.
        _COHORT_LABEL="$(awk '$1 == "cohort:" {print $2; exit}' "$SPEC")"
        _SIF_IMAGE="$(awk '$1 == "image:" {print $2; exit}' "$SPEC")"
        _SIF_IMAGE="${_SIF_IMAGE/#\~/$HOME}"
        _SPEC_MODEL="$(awk '$1 == "model:" {print $2; exit}' "$SPEC")"
        NAME="$AGENT_NAME" COHORT="$_COHORT_LABEL" COHORT_ARM="$ARM" \
            CAPSULE_ID="$CAPSULE_ID" \
            CLEW_SOLVER_SIF="${CLEW_SOLVER_SIF:-$_SIF_IMAGE}" \
            CLEW_CLAUDE_MODEL="${CLEW_CLAUDE_MODEL:-$_SPEC_MODEL}" \
            "$PYTHON" "$_RUN_MANIFEST" \
            --capsule-rundir "$WORKSPACE" \
            --out-dir "$WORKSPACE/submission" \
            --repo-root "$ROOT" \
            --spec "$SPEC" || true
        unset _COHORT_LABEL _SIF_IMAGE _SPEC_MODEL
    else
        echo "[local_one_capsule] WARN: $_RUN_MANIFEST not found; skipping run manifest" >&2
    fi
    unset _RUN_MANIFEST
fi

# Run-conditions PREFLIGHT — GATING here too (rc=8), because it needs only
# the emitted spec and so is fully determinable on this path: the arm's skill
# set, arm separation (the plain baseline must carry ZERO scitex-only
# markers), and the model pin. Skip with CLEW_SKIP_RUN_ASSERT=1.
"$PYTHON" "$ROOT/scripts/cohorts/_shared/verify/assert_run_conditions.py" \
    --stage preflight \
    --capsule-rundir "$WORKSPACE" \
    --spec "$SPEC" \
    --arm "$ARM" \
    --repo-root "$ROOT" || exit $?

echo "spec        : $SPEC"
echo "agent       : $AGENT_NAME"
echo "capsule     : $CAPSULE (ro -> /capsule)"
echo "workspace   : $WORKSPACE (rw -> /work)"
echo "arm         : $ARM (gate config seeded under $WORKSPACE/.scitex/)"
echo "sac version : $(sac --version 2>&1)"

cat <<EOF
=== SCORE (host-side, AFTER the run; gate-accepted submission required) ===
The run is complete when $ACCEPTED
exists (written by clew_submit.py after 'scitex-dev gate' passes) — not when
a raw submission.json first appears. evaluate.py joins by task_id over ALL of
answers.jsonl, so isolate THIS capsule's rows (task_ids: see
$CAPSULE/task.jsonl) first, then:

  python "$EVAL_DIR/evaluate.py" \\
      --submission "$SUBMISSION" \\
      --answers   /tmp/${CAPSULE_ID}_answers.jsonl \\
      --mode numeric
EOF

echo "=== start (TUI; Ctrl-b d to detach the tmux pane) ==="
# --force: if a stale instance of this name exists, stop then start fresh.
# (No exec: the post-run artefact emission below must run after start returns.)
sac agents start "$SPEC" --force "$@"

echo "=== post-run (best-effort artefact emission) ==="
emit_run_artifacts
