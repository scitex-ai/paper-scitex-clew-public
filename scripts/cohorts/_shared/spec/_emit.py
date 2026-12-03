"""Stamp a SAC v3 ``spec.yaml`` for one capsule.

Cohort-agnostic orchestrator: per-cohort knobs come from
``_config.CohortInfo``; the actual work is delegated to focused
sibling modules:

- ``_spec_paths._resolve_paths``      — host-path computation for the binds
- ``_binds.build_binds``              — ordered apptainer bind list
- ``_runtime_env.resolve_runtime_and_env`` — runtime mode + apptainer env
- ``_autonomous.build_autonomous_block``   — spec.autonomous + drive_until
- ``_tree._render_directory_tree`` /
  ``_tree._render_multi_root_tree``   — "Directory Structure" tree
- ``_prompt_stamp._stamp_prompt``     — placeholder substitution
- ``_yaml.emit_yaml``                 — serialization + v0.20.0 hint injection

Those names are re-exported below so existing callers and tests that
reach into ``_emit._stamp_prompt`` / ``_emit._render_directory_tree`` /
``_emit.build_binds`` / etc. keep working.

The emitted spec:

- Mounts the capsule-isolation bind set (input:ro, workdir:rw, + optional
  questions/prompts/workdir-example/host-code overlays) — see ``_binds``.
- Stays under SAC's hardened defaults (``relaxed: false``).
- Pins ``claude.model: haiku`` for dev-iteration cost (overridable).
- Inlines the stamped agent prompt under ``spec.startup_prompts[0]``
  (NOT startup_commands; the latter goes through ``bash -c`` and dies
  with "command not found" — verified live 2026-06-03 by lead).

``access="capsule"`` isolation is now enforced by the restricted bind set
ALONE (SAC removed ``spec.access`` 2026-06-23: "whatever binds lists is
exactly what mounts"); the ``access`` param is retained for CLI
back-compat but no longer emitted.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from _arm_policy import skills_for_arm
from _autonomous import COMPLETION_SENTINEL, build_autonomous_block
from _binds import build_binds, sessions_target
from _capsule_structure import (
    CapsuleStructureError,
    assert_capsule_structure,
    assert_prompt_no_host_paths,
    policy_from_env,
)
from _config import CohortInfo, validate_capsule_id
from _explicit_fields import fill_explicit_fields
from _guard import assert_safe_bind, assert_safe_bind_set
from _prompt_stamp import _stamp_prompt
from _runtime_env import resolve_runtime_and_env
from _spec_paths import _resolve_paths
from _tree import _render_directory_tree, _render_multi_root_tree
from _yaml import emit_yaml

# Re-export helpers so any existing caller / test that did
# ``from _emit import _stamp_prompt`` (etc.) keeps working after the
# 2026-06-04 / 2026-07-04 file splits.
__all__ = [
    "COMPLETION_SENTINEL",
    "CapsuleStructureError",
    "_render_directory_tree",
    "_render_multi_root_tree",
    "_resolve_paths",
    "_stamp_prompt",
    "build_autonomous_block",
    "build_binds",
    "build_spec",
    "emit_yaml",
    "resolve_runtime_and_env",
    "sessions_target",
]


def build_spec(
    *,
    cohort: CohortInfo,
    capsule_id: str,
    repo_root: Path,
    sif_path: Path,
    runs_root: Path,
    prompts_dir: Path | None,
    prompt_tmpl: str,
    arm: str = "scitex",
    claude_model: str = "haiku",
    runtime: str = "tui",
    access: str = "capsule",
    a2a_port: int | None = None,
    no_channels: bool = False,
    engine_url: str | None = None,
    auth_token_env: str = "CLEW_VLLM_TOKEN",
    credentials_file: Path | None = None,
    workdir_example_dir: Path | None = None,
    max_output_tokens: int | None = 8_192,
    max_turns: int | None = 60,
    submit_gate: bool = False,
    host_sac_src: Path | None = None,
    host_sac_target: str = "/opt/venv-sac/lib/python3.12/site-packages/scitex_agent_container",
    host_scitex_src: Path | None = None,
    host_scitex_target: str = "/opt/venv-sac/lib/python3.12/site-packages/scitex",
    host_scitex_clew_src: Path | None = None,
    host_scitex_clew_target: str = "/opt/venv-sac/lib/python3.12/site-packages/scitex_clew",
    gate_venv: Path | None = None,
    solver_venv: Path | None = None,
    opt_tmp_dir: Path | None = None,
) -> tuple[dict[str, Any], str]:
    """Build the spec dict + return ``(spec, agent_name)``.

    ``agent_name`` follows ``clew-cohort-<letter>-<arm>-<capsule_id>`` so
    the SAC ``state.db`` entry, the per-agent ``/state/<name>/`` dir, and
    the OAuth ``.credentials.json`` under it stay UNIQUE per experiment arm
    (the scitex and plain arms of the same capsule must not share a name or
    they clobber each other's runtime state when run concurrently).

    Key params:

    - ``arm`` (default ``"scitex"``): the experiment arm. Gates the agent
      name AND — since 2026-07-28 — ``spec.claude.skills`` via
      ``_arm_policy.skills_for_arm`` (scitex: ``["scitexification"]``;
      plain: ``[]``). An unknown arm raises ``UnknownArmError`` rather than
      defaulting to the treatment set.
    - ``runtime`` (default ``"tui"``) / ``engine_url``: provider mode
      (``engine_url`` set) forces the headless SDK runner — see
      ``_runtime_env.resolve_runtime_and_env``.
    - ``max_output_tokens`` (default 8192) / ``max_turns`` (default 60):
      stall-mitigation caps mirroring the v0 honor runner. ``None`` omits
      the respective cap.
    - ``submit_gate`` (default ``False``): when ``True``, the emitted
      ``spec.autonomous.drive_until`` is the submission-gate
      :data:`COMPLETION_SENTINEL` (only the submit command emits it, after
      the pre-submission gate passes) instead of the self-declared
      ``"DONE"`` token. The launcher enables this for the gated scitex
      arm; the plain baseline arm keeps ``submit_gate=False`` (``DONE``).
    - ``host_sac_src`` / ``host_scitex_src`` / ``host_scitex_clew_src``
      (+ ``*_target``): host-code overlay binds — see ``_binds``.
    - ``gate_venv`` (default ``None``): when set, a container-python
      submission-gate venv is bind-mounted ro at its own host path AND
      ``CLEW_GATE_CLI=<gate_venv>/bin/scitex-dev`` is injected into the
      apptainer env so the in-capsule ``clew_submit.py`` resolves
      ``scitex-dev gate`` to it. ``None`` omits both (back-compat).
    - ``solver_venv`` (default ``None``): when set, a full-scitex-stack
      ANALYSIS venv is bind-mounted ro at its own host path (an identity
      bind, exactly like ``gate_venv``; empirically the venv identity bind
      ALONE suffices for ``import scitex`` — its base interpreter is the
      SIF ``/usr/bin/python3.12`` and its site-packages live under the
      bound venv dir, so NO broad punim bind is needed) AND the apptainer
      env gains ``SOLVER_PYTHON=<solver_venv>/bin/python`` plus
      ``PYTHONNOUSERSITE=1`` / ``PYTHONPATH=`` /
      ``MPLCONFIGDIR=/workdir/.mplconfig``. The prompt tells the solver to
      run its analysis with ``$SOLVER_PYTHON`` — bare ``python`` is left
      untouched so SAC's own boot / model-driving python is unaffected
      (routing option (b): explicit env var, NOT a PATH prepend). ``None``
      omits both (back-compat).
    - ``no_channels`` / ``a2a_port`` / ``auth_token_env``: bus + a2a +
      provider-token wiring (emitted explicitly for offline spec review).
    """
    validate_capsule_id(cohort, capsule_id)
    paths = _resolve_paths(
        cohort,
        capsule_id,
        repo_root,
        sif_path,
        runs_root,
        prompts_dir,
    )

    # Arm-aware agent name (single source): the SAC state.db entry,
    # /state/<name>/ dir, OAuth creds, AND the provider-mode
    # CLAUDE_CONFIG_DIR (/tmp/sac-<name>-provider-cfg) all derive from it.
    agent_name = f"clew-cohort-{cohort.letter.lower()}-{arm}-{capsule_id}"

    # bind_sources — the guard view (a NAME->host-path mapping). The
    # ordered bind STRINGS come from build_binds below; the guards only
    # need the set of host sources.
    bind_sources = {
        "capsule": paths["capsule"],
        "workdir": paths["workdir"],
    }
    if paths["questions"] is not None:
        bind_sources["questions"] = paths["questions"]
    if prompts_dir is not None:
        bind_sources["prompts"] = paths["prompts"]
    if workdir_example_dir is not None:
        bind_sources["workdir_example"] = workdir_example_dir
    if host_sac_src is not None:
        bind_sources["host_sac_src"] = host_sac_src
    if host_scitex_src is not None:
        bind_sources["host_scitex_src"] = host_scitex_src
    if host_scitex_clew_src is not None:
        bind_sources["host_scitex_clew_src"] = host_scitex_clew_src
    if gate_venv is not None:
        bind_sources["gate_venv"] = gate_venv
    if solver_venv is not None:
        bind_sources["solver_venv"] = solver_venv
    assert_safe_bind_set(bind_sources)
    assert_safe_bind("sif", paths["sif"])
    # Capsule-structure validator (fix/capsule-isolation-harness): fails
    # loud if the /input bind contains a top-level ``results/`` ground-
    # truth tree, if any declared bind resolves into it, or — under the
    # strict ``leak`` policy — if a code/{dump,cache,_internal}/ copy of
    # the eval-pipeline output is present.
    assert_capsule_structure(
        capsule_dir=paths["capsule"],
        bind_sources=bind_sources,
    )

    binds = build_binds(
        paths=paths,
        agent_name=agent_name,
        prompts_dir=prompts_dir,
        workdir_example_dir=workdir_example_dir,
        engine_url=engine_url,
        host_sac_src=host_sac_src,
        host_sac_target=host_sac_target,
        host_scitex_src=host_scitex_src,
        host_scitex_target=host_scitex_target,
        host_scitex_clew_src=host_scitex_clew_src,
        host_scitex_clew_target=host_scitex_clew_target,
        gate_venv=gate_venv,
        solver_venv=solver_venv,
        opt_tmp_dir=opt_tmp_dir,
    )

    # Plumb all host paths through to _stamp_prompt so the agent's
    # Directory Structure section shows the FULL inventory it can access.
    stamped_prompt = _stamp_prompt(
        prompt_tmpl,
        capsule_id=capsule_id,
        cohort=cohort,
        capsule_dir=paths["capsule"],
        questions_dir=paths["questions"],
        prompts_dir=(paths["prompts"] if prompts_dir is not None else None),
        workdir=paths["workdir"],
        workdir_example_dir=workdir_example_dir,
    )
    # Refuse any host-absolute path or ``results/`` substring in the
    # agent-visible text ({{TREE_*}} render with the virtual-mount root).
    assert_prompt_no_host_paths(stamped_prompt)

    runtime, apptainer_env = resolve_runtime_and_env(
        runtime=runtime,
        engine_url=engine_url,
        max_output_tokens=max_output_tokens,
        gate_venv=gate_venv,
        solver_venv=solver_venv,
    )

    spec: dict[str, Any] = {
        "apiVersion": "scitex-agent-container/v3",
        "kind": "Agent",
        "metadata": {
            "labels": {
                "project": "paper-scitex-clew",
                "cohort": cohort.letter,
                "capsule": capsule_id,
                "benchmark": cohort.benchmark,
                "purpose": "preliminary-experiment-2026-05-25",
                # A batch solver opting out of bus channels
                # (``channels: []``) MUST also carry SAC's builtin-
                # control-plane opt-out label, or SAC's loader re-adds
                # ``server:sac`` and fails loud on the absent bus token on
                # Spartan compute (operator directive 2026-06-16).
                **({"sac-builtin": "off"} if no_channels else {}),
            },
        },
        "spec": {
            # Placement + lifecycle, emitted EXPLICITLY (SAC v0.21.12 "no
            # hidden defaults"): host/health/restart are REQUIRED; the
            # loader fails validation loud without them.
            #   host: ${HOSTNAME} — resolved by sac at LOAD time to the
            #                    node that runs `sac agents start` (the
            #                    srun compute node). Literal "local" is
            #                    rejected fail-loud by sac >=0.21.13
            #                    (host-field routing); ${HOSTNAME} is the
            #                    sac-prescribed form that works on both
            #                    pre- and post-rejection versions and
            #                    pins the spec to a REAL host name per
            #                    the operator's placement policy.
            #   health 30s     — under the poll_guard's 90s stale window.
            #   restart: never — a crashed solve fails LOUD for a re-run;
            #                    a silent auto-restart would confound the
            #                    scitex-vs-plain accuracy comparison.
            "host": "${HOSTNAME}",
            "health": {"enabled": True, "interval": 30},
            "restart": {"policy": "never", "max_retries": 0},
            # No a2a sidecar: the cohort solver is one-shot with
            # channels: [] (no inbound turns), so the per-agent a2a HTTP
            # endpoint is dead weight AND its auto-port COLLIDES when a
            # crashed prior run leaks the bound port. port: null disables
            # the sidecar entirely.
            "a2a": {"port": None},
            # runtime: tui (OAuth/subscription) unless provider mode
            # switched it to the headless SDK above. workdir is the host-
            # writable per-capsule runs dir, identity-bound so the host
            # tmux cwd AND the in-container --pwd agree.
            "runtime": runtime,
            "workdir": str(paths["workdir"]),
            "apptainer": {
                "image": str(paths["sif"]),
                "binds": binds,
                "relaxed": False,
                # env only when non-empty (back-compat: no ``env: {}``).
                **({"env": apptainer_env} if apptainer_env else {}),
            },
            "claude": {
                "model": claude_model,
                # SOLVER ISOLATION — empty the MCP surface.
                # --strict-mcp-config makes the CLI honour ONLY the
                # explicitly-passed (empty) --mcp-config, ignoring the
                # plugin/.mcp.json cascade SAC materializes, so the solver
                # has ZERO fleet MCP. --mcp-config + its JSON value are
                # TWO separate argv tokens. Keep
                # --dangerously-skip-permissions (solvers run unattended).
                "flags": [
                    "--dangerously-skip-permissions",
                    "--strict-mcp-config",
                    "--mcp-config",
                    '{"mcpServers": {}}',
                ],
                # Independent trials: pin a FRESH session every launch —
                # the arm-aware name is reused across RE-RUNS of one
                # (cohort,arm,capsule) where resume-latest would hit a
                # dead session.
                "session": "fresh",
                # ARM-GATED skill set (_arm_policy.skills_for_arm) — the
                # scitex arm auto-loads the GENERAL scitexification skill so
                # the translation METHOD comes from the canonical skill, not
                # a per-project prompt (no overfitting); the cohort eval
                # contract layers on via /prompts/CLEW_EVAL_ADAPTER.md.
                #
                # The plain BASELINE gets an EXPLICIT empty list. Until
                # 2026-07-28 this line was the hardcoded literal
                # ["scitexification"] with no arm conditional, so the
                # no-skill baseline ALSO requested the treatment skill the
                # experiment exists to measure — a contaminated baseline,
                # and a live alternative explanation for a null delta. The
                # empty list is emitted (not omitted) so the opt-out is
                # visible in the artefact and assertable offline, exactly
                # like the ``channels: []`` bus lockout below.
                #
                # The conditional is NOT the fix — the run-start assertion
                # is (verify/assert_run_conditions.py --stage preflight
                # re-reads THIS emitted spec and fails the run when the
                # resolved set disagrees with the arm's policy). A pin that
                # is not asserted is a comment.
                "skills": skills_for_arm(arm),
                # Anthropic-direct auth (no engine): pin the OAuth creds
                # snapshot EXPLICITLY. Relying on SAC's implicit live
                # ~/.claude/.credentials.json staging dropped the Spartan
                # capsule to the interactive OAuth screen (remote-launch
                # test 2026-07-05, jobs 26821100/26821216: solver died at
                # t+90s unauthenticated) — the same broken code path the
                # local clew-a-001 spec works around. SAC validates expiry
                # at start (CredentialExpiredError), so a stale snapshot
                # fails loud, not as an empty pane. Provider mode needs no
                # creds (token env bridges auth), so this key is
                # intentionally absent there.
                **(
                    {"credentials_file": str(credentials_file)}
                    if credentials_file is not None and engine_url is None
                    else {}
                ),
                **({"channels": []} if no_channels else {}),
                # provider block only when an engine URL is passed (SAC
                # v0.21 ProviderSpec): injects ANTHROPIC_BASE_URL + bridges
                # SAC_ANTHROPIC_API_KEY -> ANTHROPIC_API_KEY + forces a
                # clean CLAUDE_CONFIG_DIR. Required for the Spartan Qwen /
                # LiteLLM path.
                **(
                    {
                        "provider": {
                            "base_url": engine_url,
                            "auth_token_env": auth_token_env,
                        },
                    }
                    if engine_url
                    else {}
                ),
            },
            # startup_prompts = the agent's first user message(s) — the
            # mission text. (startup_commands would send it through
            # ``bash -c`` and FATAL "You: command not found".)
            "startup_prompts": [stamped_prompt],
        },
    }
    if a2a_port is not None:
        spec["spec"]["a2a"] = {"port": int(a2a_port), "host": "127.0.0.1"}

    # spec.autonomous — outer mission-round cap + the drive_until
    # completion token. ``submit_gate`` selects the gate sentinel vs the
    # legacy ``DONE`` token (see _autonomous.build_autonomous_block).
    autonomous = build_autonomous_block(max_turns, submit_gate=submit_gate)
    if autonomous is not None:
        spec["spec"]["autonomous"] = autonomous

    # SAC red-start ruling: every remaining spec field written explicitly
    # at SAC's default (never overriding a value decided above).
    fill_explicit_fields(spec["spec"])

    return spec, agent_name
