#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/spec/_binds.py
"""Apptainer bind-list construction for a cohort capsule spec.

Extracted from ``_emit.build_spec`` (2026-07-04, submission-gate PR) to
keep the emitter under the 512-line limit; pure refactor, bind ORDER and
contents are byte-for-byte identical to the prior inline construction
(the spec-emitter tests assert exact bind strings + order).

The bind set IS the capsule's isolation boundary (``access="capsule"``,
SAC 2026-06-23 "whatever binds lists is exactly what mounts"): only
``/input:ro`` / ``/questions:ro`` / ``/prompts:ro`` /
``/workdir-example:ro`` / ``/workdir:rw`` + the host-code overlays are
mounted, so a blind capsule never sees ground-truth keys, sibling
capsules, or the eval pipeline.

Host-code overlay params (``host_sac_src`` / ``host_scitex_src`` /
``host_scitex_clew_src`` + their ``*_target`` mount points): when set,
each emits an extra ro bind that overlays the host's editable source on
top of the SIF venv's installed package, so the in-SIF sac / scitex /
scitex_clew run current host code without a SIF rebuild (lead msgs
6e615462f5bd 2026-06-05 + ff6b6953 / SAC owner 0fe078b0 2026-06-06).
Caveat: host editable deps MUST be ⊆ SIF venv deps — the bind is a
code-overlay, not a dep-overlay. ``None`` (default) omits the bind
(back-compat for CI / bare-host smokes / the plain no-skill arm).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping


def sessions_target(agent_name: str, engine_url: str | None) -> str:
    """Container-side mount point for the persisted Claude Code jsonl.

    WHERE Claude Code writes the transcript depends on the runtime mode
    (SAC diagnosis 2026-07-02, runtimes/_apptainer_provider.py:155):
      - provider mode (``engine_url`` set — the Spartan/Qwen path): SAC
        forces ``CLAUDE_CONFIG_DIR=/tmp/sac-<agent>-provider-cfg`` and
        ``--containall`` makes /tmp a fresh tmpfs, so the jsonl lands at
        ``$CLAUDE_CONFIG_DIR/projects/`` and is lost on exit unless we
        bind the host sessions dir AT that projects path. Bind ONLY the
        projects/ SUBDIR — the parent also carries the per-agent
        conflict-breaker credentials and must stay tmpfs.
      - OAuth mode (``engine_url`` unset): Claude Code writes under
        ``$HOME/.claude/projects`` as usual.
    """
    if engine_url is not None:
        return f"/tmp/sac-{agent_name}-provider-cfg/projects"
    return "/home/agent/.claude/projects"


def build_binds(
    *,
    paths: Mapping[str, Any],
    agent_name: str,
    prompts_dir: Path | None,
    workdir_example_dir: Path | None,
    engine_url: str | None,
    host_sac_src: Path | None,
    host_sac_target: str,
    host_scitex_src: Path | None,
    host_scitex_target: str,
    host_scitex_clew_src: Path | None,
    host_scitex_clew_target: str,
    gate_venv: Path | None = None,
    solver_venv: Path | None = None,
    opt_tmp_dir: Path | None = None,
) -> list[str]:
    """Return the ordered ``spec.apptainer.binds`` list for one capsule.

    ``paths`` is the ``_resolve_paths`` mapping (capsule / questions /
    prompts / workdir / sif). ``questions`` may be ``None`` (cohort A on
    the per-capsule ``task.jsonl`` layout drops the /questions bind).
    """
    binds = [f"{paths['capsule']}:/input:ro"]
    # /questions:ro only when the cohort still declares a separate
    # questions dir (cohorts B/C). Cohort A ships task.jsonl inside each
    # capsule dir and drops the bind (paths["questions"] is None).
    if paths["questions"] is not None:
        binds.append(f"{paths['questions']}:/questions:ro")
    if prompts_dir is not None:
        binds.append(f"{paths['prompts']}:/prompts:ro")
    # /workdir-example:ro — a 5th ro bind mirroring the writable /workdir
    # layout under a parallel name (operator brief msg 619/624). Omitted
    # for the plain no-skill arm.
    if workdir_example_dir is not None:
        binds.append(f"{workdir_example_dir}:/workdir-example:ro")
    binds.append(f"{paths['workdir']}:/workdir")
    # Identity bind of the SAME per-capsule runs dir at its own host path.
    # SAC's TUI/tmux runtime uses spec.workdir as BOTH the host tmux
    # launch cwd AND the in-container --pwd, so it must resolve on both
    # sides; the /workdir bind above still serves the prompt's hard-coded
    # /workdir paths.
    binds.append(f"{paths['workdir']}:{paths['workdir']}:rw")
    # /opt/tmp on host disk (not the 64 MiB --writable-tmpfs overlay) so
    # heavy /tmp users can write past apptainer's overlay cap. Per-capsule
    # so cap-A's tmp never collides with cap-B's.
    #
    # Source: ``opt_tmp_dir`` when provided (the launcher pins it NODE-LOCAL
    # via CLEW_OPT_TMP_DIR — 2026-07-04 inode fix: the default
    # ``<workdir>/.opt-tmp`` lives on GPFS RUNS_DIR, so heavy in-run tmp +
    # the container cache redirects would EDQUOT once punim0264 hit its
    # inode quota; node-local $TMPDIR/... is real-disk NVMe on Spartan
    # sapphire/gpgpu AND off the GPFS quota). ``None`` keeps the GPFS
    # default (back-compat for CI / bare-host smokes).
    opt_tmp_src = str(opt_tmp_dir) if opt_tmp_dir is not None else f"{paths['workdir']}/.opt-tmp"
    binds.append(f"{opt_tmp_src}:/opt/tmp:rw")
    # Persist Claude Code session transcripts to host for post-hoc review
    # (operator directive 2026-07-01/02). Target depends on runtime mode.
    binds.append(
        f"{paths['workdir']}/sessions:{sessions_target(agent_name, engine_url)}:rw"
    )
    # Host-editable code overlays, appended LAST so the "host code
    # overlays" cluster stays contiguous at the end, distinct from the
    # cohort-data binds at the front (see module docstring for the SAC
    # owner caveat: host deps ⊆ SIF deps).
    if host_sac_src is not None:
        binds.append(f"{host_sac_src}:{host_sac_target}:ro")
    if host_scitex_src is not None:
        binds.append(f"{host_scitex_src}:{host_scitex_target}:ro")
    if host_scitex_clew_src is not None:
        binds.append(f"{host_scitex_clew_src}:{host_scitex_clew_target}:ro")
    # Submission-gate venv: bound ro at the SAME host path (an identity
    # bind) so the CLEW_GATE_CLI=<gate_venv>/bin/scitex-dev env var
    # injected alongside (see _runtime_env) resolves inside the capsule.
    # The bind list is an ALLOWLIST and apptainer strips host env, so
    # BOTH the bind and the env are required for the gate to reach the
    # in-capsule clew_submit.py. Appended last; None omits it.
    if gate_venv is not None:
        binds.append(f"{gate_venv}:{gate_venv}:ro")
    # Solver ANALYSIS venv: bound ro at the SAME host path (identity bind),
    # exactly like gate_venv. The SOLVER_PYTHON=<solver_venv>/bin/python env
    # injected alongside (see _runtime_env) points the solver's analysis at
    # this interpreter WITHOUT touching bare `python` (so SAC's own boot
    # python is unaffected). The venv identity bind ALONE suffices for
    # `import scitex` (verified live 2026-07-04: its base interpreter is the
    # SIF /usr/bin/python3.12 and its site-packages live under the bound
    # venv dir) — so NO broad punim0264 bind is added here; a broad bind
    # would breach the capsule isolation boundary AND trip the
    # mount-discipline guard. Appended last; None omits it.
    if solver_venv is not None:
        binds.append(f"{solver_venv}:{solver_venv}:ro")
    return binds


__all__ = ["build_binds", "sessions_target"]

# EOF
