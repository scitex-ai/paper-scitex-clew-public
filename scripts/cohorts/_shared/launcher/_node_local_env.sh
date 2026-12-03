#!/bin/bash
# scripts/cohorts/_shared/launcher/_node_local_env.sh
#
# Node-local EPHEMERAL env: per-run caches + the SAC state.db, kept on
# node-local disk ($TMPDIR) instead of GPFS. Sourced by
# spartan_preamble.sh AFTER TMPDIR has been forced node-local (/tmp on
# Spartan sapphire/gpgpu = node-local NVMe). Extracted into this helper
# so spartan_preamble.sh stays under the 512-line cap (same pattern as
# _autocompact.sh / _poll_guard.sh / _isolation_guard.sh).
#
# ======================================================================
# 2026-07-03 INODE / FILE-COUNT-QUOTA INCIDENT — root cause of the ~50%
# startup failure of the 90x2 cohort-A array.
# ======================================================================
# Per-run ephemeral files accumulated on Spartan GPFS until the
# punim0264 project hit its 7,000,000-file quota:
#   - per-run caches leaking to the per-task ~/.cache (= ~/.cache/tmp):
#     387k files,
#   - SAC per-agent runtime state on GPFS: 1.25M files,
#   - SAC state.db on GPFS.
# Once the project inode quota was full, SAC's state.db could no longer
# be created/opened ("sqlite3.OperationalError: unable to open database
# file") and every still-starting array task FAILED at boot.
#
# scitex-hpc's durable prevention: keep ALL per-run ephemeral files
# NODE-LOCAL under $TMPDIR, NEVER on GPFS. This helper implements the
# cache-redirect recipe (TMPDIR / PIP / UV / XDG / HF / MPL node-local)
# plus a node-local state.db default.
#
# 2026-07-04 update — the 1.25M-file per-agent runtime tree is ALSO
# redirected node-local now (section C below) via SAC's SANCTIONED
# SCITEX_AGENT_CONTAINER_RUNTIME_DIR override (verified in
# scitex_agent_container/_runners/_session_state.py: the per-agent state
# dir is `<RUNTIME_DIR>/<name>/`). This is surgical — it moves ONLY the
# runtime tree (heartbeat/pid/logs/home), NOT ${SCITEX_HOME} wholesale, so
# the spec out-dir (agents/) and creds are untouched and the scorer path
# is unaffected (the scorer reads /workdir, never the runtime dir). The
# poll-guard's runtime path is repointed to the SAME override in
# spartan_one_capsule.sh so it still finds heartbeat.json on the node.

if [ -z "${TMPDIR:-}" ]; then
    echo "[node-local-env] FATAL: TMPDIR unset; source spartan_preamble.sh first." >&2
    return 1 2>/dev/null || exit 1
fi

# ----------------------------------------------------------------------
# (A) Per-tool cache redirects. Tools that honour XDG land under
# XDG_CACHE_HOME, but pip / uv / huggingface / matplotlib each read their
# OWN env var and otherwise fall back to ~/.cache or ~/.config on the
# GPFS per-task HOME — those are what leaked (387k files). Point every
# one under node-local $TMPDIR. PYTHONDONTWRITEBYTECODE stops .pyc litter
# in the GPFS-bound host src overlays (scitex / scitex_clew / sac src).
# ----------------------------------------------------------------------
export UV_CACHE_DIR="${TMPDIR}/${USER}-uv-cache"
export XDG_CACHE_HOME="${TMPDIR}/${USER}-xdg-cache"
export PIP_CACHE_DIR="${TMPDIR}/${USER}-pip-cache"
export HF_HOME="${TMPDIR}/${USER}-hf-home"
export MPLCONFIGDIR="${TMPDIR}/${USER}-mplconfig"
# XDG_CONFIG_HOME: some tools (fontconfig, matplotlib font cache) also
# write under ~/.config, not just ~/.cache. Point it node-local too so a
# host-side python step can never touch the GPFS ~/.config either.
export XDG_CONFIG_HOME="${TMPDIR}/${USER}-xdg-config"
# huggingface_hub / transformers read their OWN cache vars in addition to
# HF_HOME on older releases; pin BOTH to the node-local HF dir so a model/
# tokenizer download never lands on the GPFS ~/.cache/huggingface.
export HUGGINGFACE_HUB_CACHE="${HF_HOME}"
export TRANSFORMERS_CACHE="${HF_HOME}"
# fontconfig honours XDG_CACHE_HOME for its font cache (-> node-local
# above); FONTCONFIG_PATH is left at the system default (/etc/fonts) so
# font DISCOVERY is unaffected — only the writable cache is redirected.
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "${UV_CACHE_DIR}" "${XDG_CACHE_HOME}" "${PIP_CACHE_DIR}" \
         "${HF_HOME}" "${MPLCONFIGDIR}" "${XDG_CONFIG_HOME}"

# ----------------------------------------------------------------------
# (B) SAC state.db node-local (was GPFS ${SCITEX_HOME}/agent-container/
# runtime/state.db). GPFS was originally chosen (2026-06-07) to dodge an
# NFSv4 SQLite lock race when ~/.scitex pointed at NFS; but on 2026-07-03
# the GPFS pin turned the state.db into a VICTIM of the project inode
# quota — it could not be opened once punim0264 filled up. Node-local
# disk is neither NFS nor GPFS: SQLite POSIX locking is reliable and the
# db no longer counts against the GPFS quota. Keyed per array-task (+arm)
# so concurrent %16 tasks never share a db file — this is also the
# per-task state.db isolation that spartan_array.sbatch documents.
#
# Override chain preserved (operator can revert to GPFS if ever needed):
#   SCITEX_AGENT_CONTAINER_STATE_DB  (explicit, wins)
#     -> CLEW_STATE_DB               (repo-level override)
#       -> node-local per-task default (below)
# The scorer/aggregator never reads state.db (it reads submission.json +
# data/results/summary.json), so an ephemeral node-local db is safe.
# ----------------------------------------------------------------------
export SCITEX_AGENT_CONTAINER_STATE_DB="${SCITEX_AGENT_CONTAINER_STATE_DB:-${CLEW_STATE_DB:-${TMPDIR}/${USER}-sac-state/${COHORT_ARM:-scitex}-task-${SLURM_ARRAY_TASK_ID:-0}/state.db}}"
mkdir -p "$(dirname "${SCITEX_AGENT_CONTAINER_STATE_DB}")"

# ----------------------------------------------------------------------
# (C) SAC per-agent RUNTIME dir node-local (was GPFS
# ${HOME}/.scitex/agent-container/runtime/<name>/ via the ~/.scitex ->
# ${SCITEX_HOME} symlink). This tree — heartbeat.json, pid, the state
# machine, per-agent home/ + logs — was the BIGGEST per-run inode source
# (1.25M files) that filled the punim0264 7M quota on 2026-07-03. SAC
# reads SCITEX_AGENT_CONTAINER_RUNTIME_DIR as the state root and keys each
# agent at `<root>/<name>/` (scitex_agent_container/_runners/
# _session_state.py:DEFAULT_STATE_ROOT + state_dir_for). Point it
# node-local per array-task so the runtime tree never touches GPFS; it is
# ephemeral (session:fresh every run) and NOT read by the scorer (which
# reads /workdir), so a node-local, node-cleaned tree is safe. The
# poll-guard in spartan_one_capsule.sh derives its runtime path from this
# SAME var so it still finds heartbeat.json on the compute node.
#
# Override chain (operator can revert to GPFS):
#   SCITEX_AGENT_CONTAINER_RUNTIME_DIR (explicit, wins)
#     -> CLEW_RUNTIME_DIR              (repo-level override)
#       -> node-local per-task default (below)
# ----------------------------------------------------------------------
export SCITEX_AGENT_CONTAINER_RUNTIME_DIR="${SCITEX_AGENT_CONTAINER_RUNTIME_DIR:-${CLEW_RUNTIME_DIR:-${TMPDIR}/${USER}-sac-runtime/${COHORT_ARM:-scitex}-task-${SLURM_ARRAY_TASK_ID:-0}}}"
mkdir -p "${SCITEX_AGENT_CONTAINER_RUNTIME_DIR}"

# ----------------------------------------------------------------------
# (D) Container /opt/tmp bind source node-local (was GPFS
# <workdir>/.opt-tmp under RUNS_DIR). /opt/tmp is the real-disk scratch
# the operator hardened-mission (2026-06-07) added so heavy TF/Keras/BERT
# temp can write past apptainer's 64 MiB tmpfs overlay cap; it is also
# where the apptainer-env cache redirects (XDG/PIP/UV/HF, see
# _runtime_env.resolve_runtime_and_env) point INSIDE the capsule. On GPFS
# RUNS_DIR both would EDQUOT once punim0264 hit its inode quota
# (2026-07-03) — AND even a single mkdir fails at a full quota. $TMPDIR
# (/tmp on Spartan sapphire/gpgpu) is node-local NVMe: real disk (satisfies
# the heavy-tmp need) AND off the GPFS quota. generate.py reads this base
# and emits the bind source ``<base>/.opt-tmp``; spartan_one_capsule.sh
# mkdirs the SAME path before ``sac agents start``. Keyed per array-task
# (= per-capsule in the array wave), matching the state.db/runtime keying.
#   CLEW_OPT_TMP_BASE (repo-level override) -> node-local per-task default.
export CLEW_OPT_TMP_BASE="${CLEW_OPT_TMP_BASE:-${TMPDIR}/${USER}-clew-opttmp/${COHORT_ARM:-scitex}-task-${SLURM_ARRAY_TASK_ID:-0}}"

# EOF
