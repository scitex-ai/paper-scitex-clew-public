#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/spec/_runtime_env.py
"""Runtime-mode + apptainer env-passthrough for a cohort capsule spec.

Extracted from ``_emit.build_spec`` (2026-07-04, submission-gate PR) to
keep the emitter under the 512-line limit; pure refactor, behaviour is
identical (the spec-emitter tests assert the exact env keys/values).
"""

from __future__ import annotations

from pathlib import Path


def resolve_runtime_and_env(
    *,
    runtime: str,
    engine_url: str | None,
    max_output_tokens: int | None,
    gate_venv: Path | None = None,
    solver_venv: Path | None = None,
) -> tuple[str, dict[str, str]]:
    """Return ``(runtime, apptainer_env)`` for the spec.

    ``apptainer_env`` is surfaced via apptainer's ``--env KEY=VALUE``
    passthrough so the vars survive ``--containall/--cleanenv`` (host env
    is otherwise stripped before the SDK starts):

    - ``TMPDIR=/opt/tmp`` (unconditional): redirect Python ``tempfile`` +
      any $TMPDIR consumer to the real-disk /opt/tmp bind instead of the
      64 MiB tmpfs at /tmp (operator hardened-mission 2026-06-07 after the
      heavy-ML wedge).
    - ``XDG_CACHE_HOME`` / ``PIP_CACHE_DIR`` / ``UV_CACHE_DIR`` /
      ``HF_HOME`` / ``HUGGINGFACE_HUB_CACHE`` / ``TRANSFORMERS_CACHE``
      (unconditional): redirect every per-tool cache under the per-capsule
      ``/opt/tmp`` bind. The container $HOME (/home/agent) is a read-only
      punim2354 GPFS bind, so an in-capsule ~/.cache write would EROFS; and
      on the host side these same defaults EDQUOT'd the punim0264 inode
      quota (2026-07-03 inode incident). Keeping caches in the capsule's
      own real-disk scratch (cleared each run) makes the run
      cache-inode-independent on both sides.
    - ``CLAUDE_CODE_MAX_OUTPUT_TOKENS`` (when ``max_output_tokens`` set):
      per-response output cap; ``None`` omits it.
    - ``CLEW_GATE_CLI=<gate_venv>/bin/scitex-dev`` (when ``gate_venv``
      set): point the in-capsule ``clew_submit.py`` at a container-python
      gate venv instead of the PATH default (the baked SIF scitex-dev
      predates the ``gate`` subcommand). Paired with the identity ro bind
      of the venv (see ``_binds.build_binds``) — the bind alone is inert
      without this env, and vice-versa. ``None`` omits it (back-compat).
    - ``SOLVER_PYTHON=<solver_venv>/bin/python`` + ``PYTHONNOUSERSITE=1`` +
      ``PYTHONPATH=`` + ``MPLCONFIGDIR=/workdir/.mplconfig`` (when
      ``solver_venv`` set): route the solver's ANALYSIS python to a
      full-scitex-stack venv (the baked SIF /opt/venv-sac python cannot
      ``import scitex``). The prompt tells the solver to invoke
      ``$SOLVER_PYTHON`` — bare ``python`` is deliberately left UNTOUCHED
      (no PATH prepend) so SAC's own boot / model-driving python keeps
      resolving to the SIF default; verified live 2026-07-04 that SAC's
      boot python imports fine under these same global env vars, so the
      injection is safe. ``PYTHONNOUSERSITE=1`` + ``PYTHONPATH=`` keep the
      venv's ``import scitex`` from being shadowed by leaked paths;
      ``MPLCONFIGDIR`` points matplotlib at a writable dir under the
      punim0264 /workdir bind ($HOME is read-only punim2354). Paired with
      the identity ro bind of the venv (see ``_binds.build_binds``).
      ``None`` omits them all (back-compat).

    Provider mode (``engine_url`` set, e.g. Qwen via LiteLLM) forces the
    headless SDK runner instead of the interactive TUI (the TUI's first-run
    onboarding shows a browser OAuth picker even with ANTHROPIC_API_KEY set
    — no browser on a compute node) and enables SAC's proactive
    compaction (``SAC_AUTO_COMPACT_TOKENS=90000``) since the CLI can't
    auto-compact a proxied model whose context window it can't know.
    """
    apptainer_env: dict[str, str] = {"TMPDIR": "/opt/tmp"}
    # Per-tool cache redirects INTO the capsule. apptainer runs with
    # --cleanenv/--containall (host env stripped) and the container $HOME
    # (/home/agent) is a read-only punim2354 GPFS bind, so any in-capsule
    # pip / uv / huggingface / xdg cache write to ~/.cache would EROFS (and
    # on the host side the same defaults EDQUOT'd the punim0264 inode
    # quota, 2026-07-03). Point every one under the per-capsule real-disk
    # /opt/tmp bind (= <workdir>/.opt-tmp, writable + cleared each run,
    # already TMPDIR above) so the gate CLI + solver analysis never write a
    # cache outside the capsule's own scratch. matplotlib's writable dir is
    # set separately (MPLCONFIGDIR, below, only in the solver-venv path).
    apptainer_env["XDG_CACHE_HOME"] = "/opt/tmp/.cache"
    apptainer_env["PIP_CACHE_DIR"] = "/opt/tmp/.pip"
    apptainer_env["UV_CACHE_DIR"] = "/opt/tmp/.uv"
    apptainer_env["HF_HOME"] = "/opt/tmp/.hf"
    apptainer_env["HUGGINGFACE_HUB_CACHE"] = "/opt/tmp/.hf"
    apptainer_env["TRANSFORMERS_CACHE"] = "/opt/tmp/.hf"
    if max_output_tokens is not None:
        apptainer_env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(int(max_output_tokens))

    if gate_venv is not None:
        apptainer_env["CLEW_GATE_CLI"] = f"{gate_venv}/bin/scitex-dev"

    if solver_venv is not None:
        apptainer_env["SOLVER_PYTHON"] = f"{solver_venv}/bin/python"
        apptainer_env["PYTHONNOUSERSITE"] = "1"
        apptainer_env["PYTHONPATH"] = ""
        apptainer_env["MPLCONFIGDIR"] = "/workdir/.mplconfig"

    if engine_url:
        runtime = "claude-agent-sdk"
        apptainer_env["SAC_AUTO_COMPACT_TOKENS"] = "90000"

    return runtime, apptainer_env


__all__ = ["resolve_runtime_and_env"]

# EOF
