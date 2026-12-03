#!/bin/bash
# scripts/cohorts/_shared/launcher/spartan_one_capsule.sh
#
# Run ONE cohort capsule on Spartan via SAC, synchronously.
#
# Args:
#   $1   CAPSULE_ID            (e.g. capsule-0220918)
#
# Env:
#   COHORT                A | B | C     (default: A)
#   PAPER_SCITEX_CLEW_ROOT      (default: $HOME/proj/paper-scitex-clew)
#   CLEW_RUNS_SCRATCH           (default: $PUNIM_ROOT/runs)
#   PUNIM_ROOT                  (default: /data/gpfs/projects/punim0264/$USER/paper-scitex-clew)
#                                — persistent GPFS. Scratch banned 2026-06-09.
#   COHORT_ARM            scitex | plain  (default: scitex). The
#                                          paired-arm comparison runs the
#                                          plain arm as a second wave
#                                          (`sbatch --export=ALL,COHORT_ARM=plain
#                                          spartan_array.sbatch`); both
#                                          arms produce claims.json under
#                                          $CLEW_RUNS_SCRATCH/cohort_a_<arm>/.
#
# Assumes spartan_preamble.sh has ALREADY been sourced this shell —
# the preamble guarantees TMPDIR, PUNIM symlinks, state.db sweep,
# Anthropic creds, and apptainer in PATH. If you skipped the
# preamble, this script will likely surface its own failure but the
# diagnostic will be muddier.
#
# Invocation discipline: invoke via ABSOLUTE PATH from outside the
# repo, or via the configured PAPER_SCITEX_CLEW_ROOT env var. Do NOT
# `cd ~/proj/paper-scitex-clew` before running the preamble or this
# script: a `direnv` `.envrc` in the project root will activate the
# project's `.venv/bin/` and prepend it to PATH, shadowing the
# operator's `~/.env-3.11/bin/apptainer` + `sac` with non-existent
# stubs (FAILED_PATTERNS #8, 2026-06-06 wrapper retry #4). The
# direnv-shadow guard below WARNs if it detects this state.
#
# What this script does, per the staging plan §"Layer 1, Per-task
# wrapper" and lead's known-blocker chain (2026-06-03):
#   (3) Dual-spec drift defense — regenerate the spec EVERY task, into
#       the home-dir search root (~/.scitex/agent-container/agents/),
#       which is the path sac actually reads from on Spartan.
#   (5) server:sac bus token absent — pass `--no-channels` to
#       generate.py so the emitted spec carries an explicit
#       `spec.claude.channels: []`. SAC's ClaudeSpec dataclass already
#       defaults to that, but the explicit form locks the lockout into
#       the spec contract and survives any future SAC default change.
#       (PR #75 added the flag; replaces the awk-strip we used pre-#75.)
#
# Then a synchronous `sac agents start --foreground --one-shot` runs
# the capsule; DONE marker or BLOCKER lands in the SLURM task's
# stdout/stderr (slurm/cap-NN.out/.err). claims.json + summary.json
# land in $CLEW_RUNS_SCRATCH/cohort_<x>/<capsule_id>/data/results/.
#
# Exit codes:
#   0   capsule completed (DONE printed by the agent; claims.json
#       written). Verify after-the-fact with the aggregator + verify.py.
#   1   spec generation failed (logic bug in generate.py or a missing
#       cohort/capsule).
#   2   `sac agents start` failed (apptainer launch / SDK boot error;
#       check $HOME/.scitex/agent-container/runtime/<name>/ for the
#       fail-loud markers from PR-1/2/3 in develop sac).
#   3   capsule ran but never wrote claims.json (likely BLOCKER without
#       a clean exit; the aggregator marks this MALFORMED).
#   7   engine-connectivity preflight failed — LLM engine at CLEW_ENGINE_URL
#       unreachable/unauth BEFORE the solver started (2026-07-04
#       fail-loud-engine-connectivity; else the solver loops ~25min on
#       ConnectionRefused). See _engine_preflight.sh.
#   8   run-conditions PREFLIGHT failed — the emitted spec's arm skill set /
#       arm separation / model pin mismatched this run's declared conditions
#       or could not be determined. Nothing was run. See _run_conditions.sh.
#   9   run-conditions POSTFLIGHT failed — the model the API actually SERVED
#       (harvested from the session JSONL) mismatched the pin or could not
#       be determined. Artefacts are emitted first, then the capsule fails
#       loud so an unverified result never reads as green.

set -euo pipefail

# ----------------------------------------------------------------------
# Mandatory isolation guard (fix/capsule-isolation-harness, 2026-06-10).
# Fails loud (rc=6) if `apptainer` or `sac` is not on PATH. There is
# no escape hatch — the previously-supported pilot_haiku/runner.py
# host-process path was deleted because it leaked the capsule's
# `results/` ground truth to the agent (verified read-through cheat
# on capsule-0220918 transcript.jsonl L19/L63).
# ----------------------------------------------------------------------
_ISO_GUARD="${BASH_SOURCE[0]%/*}/_isolation_guard.sh"
if [ ! -f "${_ISO_GUARD}" ]; then
    echo "FATAL: isolation-guard helper missing at ${_ISO_GUARD}" >&2
    exit 6
fi
# shellcheck source=./_isolation_guard.sh
source "${_ISO_GUARD}"
clew_assert_isolation_tools || exit $?
unset _ISO_GUARD

# ----------------------------------------------------------------------
# Args / env
# ----------------------------------------------------------------------

CAPSULE_ID="${1:?capsule_id required (e.g. capsule-0220918)}"
COHORT="${COHORT:-A}"
COHORT_LC="$(echo "${COHORT}" | tr '[:upper:]' '[:lower:]')"
ARM="${COHORT_ARM:-scitex}"

ROOT="${PAPER_SCITEX_CLEW_ROOT:-${HOME}/proj/paper-scitex-clew}"
# Persistent paths from config/SPARTAN.yaml via the scitex.session loader
# (SPARTAN-paths PR 2026-06-09). Runs under ${ROOT}/.venv/bin/python only —
# operator: "普通に ~/proj/<project>/.venv じゃないの" + "fallback はダメ".
# Scratch-ban is enforced inside _load_spartan_config.py
# (_check_not_scratch); no inline guard needed here.
_LDR="${ROOT}/scripts/cohorts/_shared/launcher/_load_spartan_config.py"
_PYBIN="${ROOT}/.venv/bin/python"
[ -f "${_LDR}" ] || {
    echo "FATAL: helper missing: ${_LDR}" >&2
    exit 1
}
[ -x "${_PYBIN}" ] || {
    echo "FATAL: ${_PYBIN} missing — cd ${ROOT} && python3.11 -m venv .venv && .venv/bin/pip install scitex" >&2
    exit 1
}
# shellcheck disable=SC1090
eval "$("${_PYBIN}" "${_LDR}" --cohort "${COHORT}")"
unset _LDR _PYBIN
PUNIM_ROOT="${CLEW_PUNIM_ROOT}"
SCR="${CLEW_RUNS_DIR}"
# Per-arm runs dir: cohort_a_scitex/ vs cohort_a_plain/, so the two
# paired-arm waves don't overwrite each other's claims.json (each
# task's bind source is unique per (cohort, arm, capsule)).
RUNS_COHORT="${SCR}/cohort_${COHORT_LC}_${ARM}"

# Sanity: don't run without the preamble's env in place.
if [ -z "${TMPDIR:-}" ] || [ ! -d "${UV_CACHE_DIR:-}" ]; then
    echo "FATAL: env not initialised; source spartan_preamble.sh first." >&2
    echo "  TMPDIR=${TMPDIR:-<unset>}" >&2
    echo "  UV_CACHE_DIR=${UV_CACHE_DIR:-<unset>}" >&2
    exit 1
fi

# Direnv-shadow guard. If `apptainer` or `sac` resolves to a path
# under the project's own .venv/bin (or any sibling .venv inside the
# repo tree), the operator probably `cd`'d into the repo before
# sourcing the preamble and direnv silently swapped the PATH
# (FAILED_PATTERNS #8). Resolving to a venv inside the repo means the
# subsequent `sac agents start` will fail-loud with
# "sac: command not found" or "apptainer: command not found" — same
# behaviour as before, but the WARN here lets the operator see the
# direnv trap directly in stdout instead of debugging upstream. Set
# CLEW_SKIP_DIRENV_GUARD=1 to silence (e.g. an intentional in-repo
# venv that DOES bundle sac/apptainer).
if [ "${CLEW_SKIP_DIRENV_GUARD:-0}" != "1" ]; then
    _apptainer_resolved="$(command -v apptainer 2>/dev/null || true)"
    _sac_resolved="$(command -v sac 2>/dev/null || true)"
    _repo_real="$(cd "${ROOT}" 2>/dev/null && pwd -P || echo "${ROOT}")"
    for _tool_path in "${_apptainer_resolved}" "${_sac_resolved}"; do
        case "${_tool_path}" in
        "${_repo_real}"/*.venv/* | "${_repo_real}"/.venv/*)
            echo "[spartan_one_capsule] WARN: $(basename "${_tool_path%%/*venv*}") resolves to ${_tool_path}" >&2
            echo "[spartan_one_capsule]   which is INSIDE the project repo — direnv probably activated" >&2
            echo "[spartan_one_capsule]   ${ROOT}/.envrc when you cd'd in, shadowing the operator's" >&2
            echo "[spartan_one_capsule]   ~/.env-3.11/bin tooling. Recovery: cd out of the repo and re-run" >&2
            echo "[spartan_one_capsule]   from an absolute path. Override this WARN via CLEW_SKIP_DIRENV_GUARD=1." >&2
            break 2
            ;;
        esac
    done
    unset _apptainer_resolved _sac_resolved _repo_real _tool_path
fi

mkdir -p "${RUNS_COHORT}"

# Arm-aware agent name (must match generate.py / _emit.build_spec):
# clew-cohort-<letter>-<arm>-<capsule_id>. Inserting ${ARM} makes the
# SAC agent name — and thus the state.db entry, /state/<name>/ dir, and
# OAuth creds under it — unique per arm, so the scitex and plain waves
# can run concurrently without clobbering each other (first full cohort-A
# wave 2026-07-02: shared name -> credentials clobber, pid.tmp race).
NAME="clew-cohort-${COHORT_LC}-${ARM}-${CAPSULE_ID}"

# ----------------------------------------------------------------------
# Prompt template — FAIR SHARED BASE (fair-shared-prompt, operator
# 2026-07-03). BOTH arms render from the SAME base
# `scripts/cohorts/_shared/prompt_base.tmpl`, which holds everything the
# arms share — task framing, mount description, the canonical BARE-ARRAY
# submission contract + task_id keying, honest-abstention, the
# reproduce-not-copy source rules — with a single `{{METHOD_BLOCK}}` slot.
# generate.py inlines the per-arm method partial there, selected by --arm:
#
#   scitex (default): method_scitex.tmpl — the SciTeX/Clew treatment
#                     (scitexification skill, @stx.session / clew lineage,
#                     /prompts + /workdir-example).
#   plain           : method_plain.tmpl  — the neutral method slot
#                     ("solve it however you like; no required method").
#
# So the scitex- and plain-arm prompts are BYTE-IDENTICAL except for the
# method block — the treatment. Any other wording/answer-spec/keying
# difference would be a CONFOUND (a prior per-arm submission-contract
# divergence scored scitex 0/12 vs plain 12/12; this shared base removes
# it). --arm (already passed to generate.py below) selects the partial, so
# PROMPT_TMPL points at the shared base for BOTH arms. The stamped
# {{TREE_*}} / {{CAPSULE_ID}} / {{COHORT}} / {{BENCHMARK}} /
# {{QUESTION_FILES_BLOCK}} placeholders are filled by the spec emitter.
# ----------------------------------------------------------------------

case "${ARM}" in
scitex | plain) PROMPT_TMPL="${ROOT}/scripts/cohorts/_shared/prompt_base.tmpl" ;;
*)
    echo "FATAL: unknown COHORT_ARM='${ARM}'. Expected: scitex | plain." >&2
    exit 1
    ;;
esac

if [ ! -f "${PROMPT_TMPL}" ]; then
    echo "FATAL: arm=${ARM} but ${PROMPT_TMPL} not found." >&2
    echo "  Did your repo clone get truncated, or did you point" >&2
    echo "  --repo-root at the wrong tree?" >&2
    exit 1
fi

# ----------------------------------------------------------------------
# (3) Dual-spec drift defense: regenerate the spec into the home-dir
# search root that sac actually reads on Spartan. Don't trust a
# pre-existing spec.yaml; it may be stale from a prior arm or commit.
# ----------------------------------------------------------------------

PYTHON="${PYTHON:-python3}"

# Provider mode (the canonical Spartan path): emit
# spec.claude.provider so the in-capsule SDK targets the LiteLLM Qwen
# shim. The preamble has already fail-loud-checked CLEW_ENGINE_URL +
# the auth-token env value; the cohort default model is qwen36-35b-a3b
# (override via CLEW_CLAUDE_MODEL for ad-hoc Spartan re-tests).

GEN_EXTRA=()
# Arm-aware agent name: generate.py threads --arm into
# clew-cohort-<letter>-<arm>-<capsule> so ${NAME} above matches the
# emitted spec's per-agent dir. Distinct names let the scitex + plain
# waves run concurrently without sharing SAC state.
GEN_EXTRA+=(--arm "${ARM}")
# Model/engine args — extracted to _gen_model_args.sh (512-line cap);
# adds the Anthropic-direct CLEW_CLAUDE_MODEL branch (e.g. sonnet[1m]).
source "${BASH_SOURCE[0]%/*}/_gen_model_args.sh"
clew_gen_model_args
# Headless batch context (SLURM): default to the SDK runner. The TUI has
# no poll_guard heartbeat (false stale-kill at t+90s, job 26821393) and
# its onboarding can park on a browser OAuth picker. CLEW_RUNTIME=tui
# restores the old behavior for supervised debugging.
GEN_EXTRA+=(--runtime "${CLEW_RUNTIME:-claude-agent-sdk}")

# M2a/M2b — stall-mitigation caps. Defaults mirror v0 honor runner
# (scripts/clew_real_runner.py) AND generate.py's argparse defaults
# (8192 / 60), so the explicit pass-through here is mostly a no-op for
# the production knobs. The env-var overrides exist so the operator
# can re-run a single capsule with relaxed caps via
#   CLEW_MAX_TURNS=0 bash spartan_one_capsule.sh <id>
# without editing generate.py defaults.
GEN_EXTRA+=(--max-output-tokens "${CLEW_MAX_OUTPUT_TOKENS:-8192}")
GEN_EXTRA+=(--max-turns "${CLEW_MAX_TURNS:-60}")

# Scitex arm gets a 5th bind /workdir-example:ro pointing at the
# cohort-A workdir-example tree (operator brief msg 619/624 + msg
# 732/733, 2026-06-04). The mirror name communicates "this is what
# /workdir should look like when you're done" without needing extra
# prose. The dir is paper-scitex-clew-owned (the cohort-A submission
# shape — submission/submission-example.json + validate_submission_
# file.py — is benchmark-schema-specific and can't live in the
# generic scitex-template). The "scitex project layout" hint
# (src/, scripts/, data/, results/, ...) is supplied by the
# playbook at /prompts/CLEW_EVAL_ADAPTER.md.
# Operator can override via CLEW_WORKDIR_EXAMPLE=<path> to bind a
# different tree (e.g. scitex-template/templates/research for the
# pre-msg-732 visual scaffold). The plain arm intentionally does
# NOT get this bind — the no-skill baseline must derive the output
# shape from the JSON spec + the explicit example reference in the
# prompt alone.
if [ "${ARM}" = "scitex" ]; then
    # Per-cohort workdir-example (G2, SPARTAN-paths PR 2026-06-09): was
    # hardcoded to cohort_a's tree which overwrote B/C's bind under
    # COHORT=B/C. Helper exports CLEW_WORKDIR_EXAMPLE from SPARTAN.yaml
    # for the active COHORT; operator env override still wins; relative
    # paths anchor at ROOT.
    _wde="${CLEW_WORKDIR_EXAMPLE:-./data/cohort_${COHORT_LC}_corebench/workdir-example}"
    case "${_wde}" in
    /*) WORKDIR_EXAMPLE="${_wde}" ;;
    ./*) WORKDIR_EXAMPLE="${ROOT}/${_wde#./}" ;;
    *) WORKDIR_EXAMPLE="${ROOT}/${_wde}" ;;
    esac
    unset _wde
    if [ -d "${WORKDIR_EXAMPLE}" ]; then
        GEN_EXTRA+=(--workdir-example "${WORKDIR_EXAMPLE}")
    else
        echo "[spartan_one_capsule] WARN: scitex arm but workdir-example not found at ${WORKDIR_EXAMPLE}" >&2
        echo "[spartan_one_capsule]   override with CLEW_WORKDIR_EXAMPLE=<path> if it lives elsewhere." >&2
    fi
elif [ "${ARM}" = "plain" ]; then
    # Plain (no-skill) arm: drop the /prompts:ro bind entirely. The
    # prompts dir holds the SciTeX playbook (PROMPT_SCITEX_TRANSLATION
    # _FOR_CLEW.md); just having the bind listable from inside the
    # capsule would skill-hint the baseline.
    GEN_EXTRA+=(--no-prompts-bind)
fi

# Submission-gate completion path — BOTH arms (submission-gate PR
# 2026-07-04, operator refinement). generate.py emits
# spec.autonomous.drive_until=CLEW_SUBMISSION_ACCEPTED (the sentinel the
# submit command prints ONLY after `scitex-dev gate --stage=pre-submission`
# passes) instead of the self-declared 'DONE' token, and the poll-guard
# below waits for the gate-passed marker instead of a raw submission.json.
# BOTH arms run the SAME submit command + pre-gate and differ ONLY in the
# per-arm enforce list seeded into <workdir>/.scitex/dev/config.yaml
# (scitex: clew-source-reachability + dataset-submission-format;
#  plain:  dataset-submission-format only — plain has no provenance to
#  check, but its submission FORMAT/task_id keying must still be valid).
# Toggle: CLEW_SUBMIT_GATE=0 reverts to the pre-gate 'DONE' path (a
# baseline-style run, or before #285 is on the solver SIF — pair with
# CLEW_GATE_REQUIRED=0 so clew_submit finalizes without the CLI).
SUBMIT_GATE_ON=0
if [ "${CLEW_SUBMIT_GATE:-1}" != "0" ]; then
    GEN_EXTRA+=(--submit-gate)
    SUBMIT_GATE_ON=1
fi

# Host-editable sac overlay (lead msg 6e615462f5bd, 2026-06-05):
# bind the host's scitex_agent_container src on top of the SIF's
# /opt/venv-sac/lib/python3.12/site-packages/scitex_agent_container,
# so the in-SIF sac always runs current host code without rebuilding
# the SIF. Going-forward cohort standard. Identical for both arms —
# the bind is a runtime-correctness control, not a measurement
# variable.
#
# Resolution order:
#   1. CLEW_HOST_SAC_SRC env (operator override for ad-hoc retests)
#   2. PAPER_SCITEX_CLEW_HOST_SAC_SRC env (matches generate.py's
#      env fallback name; lets the operator set it once globally)
#   3. canonical Spartan path
# Skipped (warning) if the resolved dir doesn't exist — the bind
# would FATAL apptainer otherwise.
HOST_SAC_SRC="${CLEW_HOST_SAC_SRC:-${PAPER_SCITEX_CLEW_HOST_SAC_SRC:-/data/gpfs/projects/punim0264/${USER:-$(id -un)}/scitex-agent-container/src/scitex_agent_container}}"
if [ -d "${HOST_SAC_SRC}" ]; then
    GEN_EXTRA+=(--host-sac-src "${HOST_SAC_SRC}")
else
    echo "[spartan_one_capsule] WARN: host-sac-src not found at ${HOST_SAC_SRC}" >&2
    echo "[spartan_one_capsule]   inner sac will fall back to the SIF's baked package" >&2
    echo "[spartan_one_capsule]   override with CLEW_HOST_SAC_SRC=<path> or clone the dev repo there" >&2
fi

# scitex + scitex_clew host-src overlays (scitex arm only) — extracted to
# _host_scitex_overlays.sh (host-clew-overlay-opt-in PR 2026-07-07) so the
# launcher stays under the 512-line cap, matching the _gen_model_args.sh
# pattern. Appends --host-scitex-src / --host-scitex-clew-src to GEN_EXTRA.
# NB: the scitex_clew overlay is now OPT-IN (default OFF) — the SIF bakes
# clew 0.17.0 with register-source since the 2026-07-07 rebuild, so
# overlaying a stale host checkout would re-introduce the clew-drift.
source "${BASH_SOURCE[0]%/*}/_host_scitex_overlays.sh"
clew_host_scitex_overlays

"${PYTHON}" "${ROOT}/scripts/cohorts/_shared/spec/generate.py" \
    --cohort "${COHORT}" \
    --capsule "${CAPSULE_ID}" \
    --repo-root "${ROOT}" \
    --host-repo-root "${ROOT}" \
    --runs-root "${RUNS_COHORT}" \
    --prompt-tmpl "${PROMPT_TMPL}" \
    --out-dir "${HOME}/.scitex/agent-container/agents" \
    --no-channels \
    "${GEN_EXTRA[@]}" ||
    {
        echo "FATAL: generate.py failed for ${NAME}." >&2
        exit 1
    }

SPEC="${HOME}/.scitex/agent-container/agents/${NAME}/spec.yaml"
if [ ! -f "${SPEC}" ]; then
    echo "FATAL: generate.py succeeded but ${SPEC} not found." >&2
    exit 1
fi

# Auto-compaction settings — operator directive 2026-06-08 (lead msg
# 674896a1814b4369aa9fed04f44479a8). Extracted to _autocompact.sh
# 2026-06-10 (fix/capsule-isolation-harness refactor) so the launcher
# stays under the 512-line cap; see _autocompact.sh for rationale,
# plumbing notes, and override knobs.
_AUTOCOMPACT="${BASH_SOURCE[0]%/*}/_autocompact.sh"
# The auto-compaction threshold MUST sit below the model's context
# window. The 205000 default fits Claude (200k); a provider backend
# (CLEW_ENGINE_URL, e.g. Qwen36 at 128k = 131072) overflows long before
# 205000 ever triggers — cohort-A Qwen de-risk 2026-06-23: 122881 input
# + 8192 output > 131072 -> ContextWindowExceededError, the agent died
# without a submission. Default to a 128k-safe 110000 when a provider is
# active so the context compacts before the model rejects it; operator
# can still override CLEW_AUTOCOMPACT_THRESHOLD either way.
if [ -n "${CLEW_ENGINE_URL:-}" ]; then
    _autocompact_default=110000
else
    _autocompact_default=205000
fi
if [ -f "${_AUTOCOMPACT}" ]; then
    # shellcheck source=./_autocompact.sh
    source "${_AUTOCOMPACT}"
    clew_emit_autocompact_settings "${NAME}" "${CLEW_AUTOCOMPACT_THRESHOLD:-${_autocompact_default}}"
else
    echo "[spartan_one_capsule] WARN: _autocompact.sh helper missing — skipping autocompact emission" >&2
fi
unset _AUTOCOMPACT _autocompact_default

# ----------------------------------------------------------------------
# (5) server:sac bus token absent on compute → `--no-channels` above
# emits `spec.claude.channels: []` explicitly. SAC's ClaudeSpec
# dataclass already defaults to that, so this is functionally a no-op
# for the runtime, but pinning it into the emitted YAML protects
# against any future SAC default change to non-empty and makes the
# lockout visible to anyone reviewing the spec offline. Replaces the
# pre-#75 CLEW_SPARTAN_HACK awk strip (PR #76).
# ----------------------------------------------------------------------

# ----------------------------------------------------------------------
# Synchronous foreground launch. `--one-shot` exits after the SDK
# completes the startup_prompts mission (DONE / BLOCKER). `--foreground`
# attaches stdio so SLURM's per-task .out captures everything.
# `--broker-self` (SAC #311) bootstraps a per-invocation ephemeral
# `sac listen` on a free loopback port and brokers the spawn through
# it — the nested SAC-from-SAC (L2) design. Required on the cohort
# launcher because we set SINGULARITY_CONTAINER (so generate.py can
# derive the child SIF), which trips sac's in-SIF-broker detection
# even on bare compute nodes. Without --broker-self the broker raises
# InSifBrokerError "spawn request requires SAC_LISTEN_BASE_URL ...
# Got empty/unset." (verified live on bm172 2026-06-06).
#
# Verified against installed sac v0.21.9-44-g3ff5da64:
#   _start.py:103   click.option("--one-shot", "one_shot", ...)
#   _start.py:200+  click.option("--broker-self", "broker_self", ...)
#   _start_single.py:39  foreground bool param
# ----------------------------------------------------------------------

echo "[spartan_one_capsule] starting ${NAME} (arm=${ARM}) at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "[spartan_one_capsule] spec=${SPEC}"
echo "[spartan_one_capsule] runs=${RUNS_COHORT}/${CAPSULE_ID}"

# ----------------------------------------------------------------------
# Prepare the per-capsule /workdir: leak-guard clear, bind pre-creation,
# stale-submission clear, submit-gate + source-anchor seeding. Extracted
# to _prepare_workdir.sh (grounding-ledger PR 2026-07-04) so the launcher
# stays under the 512-line cap. Exports CLEW_MIN_SUBMISSION_MTIME for the
# poll-guard in _finalize.sh. Runs BEFORE the solve.
# ----------------------------------------------------------------------
_PREPARE_WORKDIR="${BASH_SOURCE[0]%/*}/_prepare_workdir.sh"
if [ ! -f "${_PREPARE_WORKDIR}" ]; then
    echo "[spartan_one_capsule] FATAL: prepare-workdir helper not found at ${_PREPARE_WORKDIR}" >&2
    exit 5
fi
# shellcheck source=./_prepare_workdir.sh
source "${_PREPARE_WORKDIR}"
clew_prepare_workdir
unset _PREPARE_WORKDIR

# Run-START provenance manifest + the run-conditions PREFLIGHT assertion
# (cards clew-harness-run-versioning, harness-plain-arm-carries-treatment-
# skill, harness-model-provenance-unasserted). The manifest RECORDS the
# run-start-KNOWABLE versions (harness git commit, SIF image + build-stamp,
# engine, SLURM start fields, staged skill hashes) PLUS the resolved per-arm
# config read back out of ${SPEC}; the preflight then ASSERTS it — arm skill
# set, arm separation (positive control), model pin — and exits 8 on any
# mismatch OR could-not-determine, before a second of compute is burnt.
# Recording without asserting is what let the plain arm request the treatment
# skill for weeks. Helpers in _run_conditions.sh; knobs in its header.
# local_one_capsule_tui.sh carries the parity block — keep the two in sync.
source "${BASH_SOURCE[0]%/*}/_run_conditions.sh"
clew_emit_run_manifest
clew_assert_run_conditions preflight || exit $?

# FAIL-FAST engine-connectivity PREFLIGHT (fail-loud-engine-connectivity,
# 2026-07-04). Probe CLEW_ENGINE_URL/v1/models from THIS node BEFORE the
# container starts; rc=7 + actionable hints if dead — so the capsule fails
# fast instead of the in-solver Claude Code CLI looping ~25min on
# ConnectionRefused. Closes the gap _qwen_endpoint_probe.sh left on the
# direct-node (tunnel-dropped) path. No-op on Anthropic-direct. See helper.
_ENGINE_PREFLIGHT="${BASH_SOURCE[0]%/*}/_engine_preflight.sh"
if [ ! -f "${_ENGINE_PREFLIGHT}" ]; then
    echo "[spartan_one_capsule] FATAL: engine-preflight helper not found at ${_ENGINE_PREFLIGHT}" >&2
    exit 5
fi
# shellcheck source=./_engine_preflight.sh
source "${_ENGINE_PREFLIGHT}"
clew_engine_preflight
unset _ENGINE_PREFLIGHT

if ! sac agents start "${NAME}" --broker-self --foreground --one-shot; then
    echo "[spartan_one_capsule] FAILED: sac agents start returned non-zero for ${NAME}." >&2
    echo "[spartan_one_capsule]   look under ${SCITEX_AGENT_CONTAINER_RUNTIME_DIR:-${HOME}/.scitex/agent-container/runtime}/${NAME}/" >&2
    echo "[spartan_one_capsule]   for PR-1/2/3 fail-loud STARTUP_FAILED markers." >&2
    exit 2
fi

# ----------------------------------------------------------------------
# Post-solve finalize: poll-guard (async-return guard + submission wait),
# DAG render, grounding-ledger emit, DONE. Extracted to _finalize.sh
# (grounding-ledger PR 2026-07-04) so the launcher stays under the
# 512-line cap. Poll-guard exit codes propagate as the script's own.
# ----------------------------------------------------------------------
_FINALIZE="${BASH_SOURCE[0]%/*}/_finalize.sh"
if [ ! -f "${_FINALIZE}" ]; then
    echo "[spartan_one_capsule] FATAL: finalize helper not found at ${_FINALIZE}" >&2
    exit 5
fi
# shellcheck source=./_finalize.sh
source "${_FINALIZE}"
clew_finalize

# EOF
