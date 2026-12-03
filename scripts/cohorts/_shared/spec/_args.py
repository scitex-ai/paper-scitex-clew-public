#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/spec/_args.py
"""Argument parser for ``generate.py``.

Extracted from ``generate.py`` (2026-07-04, submission-gate PR) to keep
the generator under the 512-line limit; pure refactor plus the new
``--submit-gate`` flag.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="generate",
        description="Emit a SAC v3 spec.yaml for one (cohort, capsule).",
    )
    p.add_argument("--cohort", required=True, help="Cohort letter (A/B/C).")
    p.add_argument("--capsule", required=True, help="Capsule id (e.g. capsule-001).")
    p.add_argument(
        "--arm",
        choices=("scitex", "plain"),
        default="scitex",
        help="Experiment arm (default: scitex). Threaded into "
        "the agent name as "
        "clew-cohort-<letter>-<arm>-<capsule> so the "
        "scitex and plain arms of the same capsule get "
        "DISTINCT SAC agent names (state.db entries, "
        "/state/<name>/ dirs, OAuth creds).",
    )
    p.add_argument(
        "--runtime",
        choices=("tui", "claude-agent-sdk"),
        default="tui",
        help="SAC runtime for the capsule (default: tui). "
        "Headless batch runs (SLURM) must pass "
        "claude-agent-sdk: the TUI cannot be monitored by "
        "poll_guard (no SDK heartbeat -> false stale-kill "
        "at t+90s, remote-launch test 2026-07-05 job "
        "26821393) and its first-run onboarding can park "
        "on a browser OAuth picker no compute node can "
        "serve. Provider mode (--engine) already forces "
        "the SDK runner regardless of this flag.",
    )
    p.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Override the project root the GENERATOR ITSELF "
        "reads from (prompt template, optional defaults). "
        "Default $PAPER_SCITEX_CLEW_ROOT or 4 levels up "
        "from generate.py. Inside a SAC SIF this is "
        "typically `/work`.",
    )
    p.add_argument(
        "--host-repo-root",
        type=Path,
        default=None,
        help="The project root the HOST's apptainer sees — the "
        "prefix for every bind source the emitted spec "
        "declares. Default $PAPER_SCITEX_CLEW_HOST_ROOT or "
        "same as --repo-root. Inside a SAC SIF for "
        "SAC-from-SAC spawn, set to the bare-host project "
        "root; a SIF-local `/work` bind source FATALs the "
        "host apptainer with `bind source ... doesn't "
        "exist`.",
    )
    p.add_argument(
        "--sif",
        type=Path,
        default=None,
        help="SIF path the spec will reference (default: "
        "sac-scitex sibling of $SINGULARITY_CONTAINER; "
        "cohort agents need scitex in /opt/venv-sac).",
    )
    p.add_argument(
        "--runs-root",
        type=Path,
        default=None,
        help="Per-capsule run dirs root (default <repo>/runs/cohort_<lower>).",
    )
    p.add_argument(
        "--prompts-dir",
        type=Path,
        default=None,
        help="Host dir bound at /prompts:ro (default "
        "<repo>/scripts/cohorts/_shared/prompts).",
    )
    p.add_argument(
        "--no-prompts-bind",
        action="store_true",
        dest="no_prompts_bind",
        help="Do not emit the /prompts:ro bind at all. Used for "
        "the no-skill plain arm (the prompts dir holds "
        "scitex playbook materials that would skill-hint "
        "the baseline). Overrides --prompts-dir.",
    )
    p.add_argument(
        "--workdir-example",
        type=Path,
        default=None,
        dest="workdir_example",
        help="Host dir bound at /workdir-example:ro. Emits a "
        "5th bind mirroring the writable /workdir layout "
        "(scitex arm). Omitted for the plain arm.",
    )
    p.add_argument(
        "--prompt-tmpl",
        type=Path,
        default=None,
        help="Agent prompt template (default "
        "<repo>/scripts/cohorts/_shared/prompt.tmpl).",
    )
    p.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Where the agent dir is written (default "
        "<repo>/.scitex/agent-container/agents).",
    )
    p.add_argument(
        "--claude-model",
        default="haiku",
        help="spec.claude.model alias (default: haiku).",
    )
    p.add_argument(
        "--a2a-port",
        type=int,
        default=None,
        help="If set, also emit spec.a2a.port=<int>.",
    )
    p.add_argument(
        "--no-channels",
        action="store_true",
        help="Emit spec.claude.channels: [] explicitly (the "
        "Spartan SLURM-array path needs the bus lockout "
        "codified in the emitted YAML).",
    )
    p.add_argument(
        "--engine",
        default=None,
        dest="engine_url",
        help="If set, emit spec.claude.provider.base_url=<URL> "
        "+ auth_token_env=<--auth-token-env> so SAC routes "
        "the in-capsule claude SDK to a vendor-agnostic "
        "backend (e.g. Spartan vLLM Qwen via LiteLLM) "
        "instead of Anthropic OAuth. Pair with "
        "--claude-model <engine model id>.",
    )
    p.add_argument(
        "--auth-token-env",
        default="CLEW_VLLM_TOKEN",
        dest="auth_token_env",
        help="NAME of the host env var holding the engine API "
        "key (default: CLEW_VLLM_TOKEN). Only consulted "
        "when --engine is set.",
    )
    p.add_argument(
        "--max-output-tokens",
        type=int,
        default=8192,
        dest="max_output_tokens",
        help="Per-response output-token cap, injected as "
        "spec.apptainer.env.CLAUDE_CODE_MAX_OUTPUT_TOKENS "
        "so it survives --cleanenv. Default 8192. Set to 0 "
        "(or any non-positive value) to omit the cap.",
    )
    p.add_argument(
        "--max-turns",
        type=int,
        default=60,
        dest="max_turns",
        help="Outer mission-round cap, emitted as a "
        "spec.autonomous block with enabled=true and the "
        "given max_turns. Default 60. Set to 0 (or any "
        "non-positive value) to omit the autonomous block.",
    )
    p.add_argument(
        "--submit-gate",
        action="store_true",
        dest="submit_gate",
        help="Emit the submission-gate completion path: "
        "spec.autonomous.drive_until becomes the "
        "CLEW_SUBMISSION_ACCEPTED sentinel (printed ONLY by "
        "the submit command after the pre-submission gate "
        "passes) instead of the self-declared 'DONE' token, "
        "and the kick text points the solver at "
        "`python /workdir/.scitex/clew_submit.py /workdir` "
        "(the launcher seeds the submit script + per-arm "
        "gate config there). Enabled for BOTH arms; only "
        "the enforce-list differs (scitex: clew + dataset; "
        "plain: dataset only).",
    )
    p.add_argument(
        "--host-sac-src",
        type=Path,
        default=None,
        dest="host_sac_src",
        help="Host path to an editable scitex_agent_container "
        "source tree; overlays it ro on top of the SIF "
        "venv's package so the inner sac runs current host "
        "code without a SIF rebuild. Also honours "
        "$PAPER_SCITEX_CLEW_HOST_SAC_SRC (CLI > env > omit).",
    )
    p.add_argument(
        "--host-sac-target",
        default=None,
        dest="host_sac_target",
        help="Container-side mount point for --host-sac-src "
        "(default matches the Python-3.12 venv layout).",
    )
    p.add_argument(
        "--host-scitex-src",
        type=Path,
        default=None,
        dest="host_scitex_src",
        help="Host path to an editable scitex source tree; "
        "overlays it ro on the SIF venv's scitex. Also "
        "honours $PAPER_SCITEX_CLEW_HOST_SCITEX_SRC.",
    )
    p.add_argument(
        "--host-scitex-target",
        default=None,
        dest="host_scitex_target",
        help="Container-side mount point for --host-scitex-src.",
    )
    p.add_argument(
        "--host-scitex-clew-src",
        type=Path,
        default=None,
        dest="host_scitex_clew_src",
        help="Host path to an editable scitex_clew source tree; "
        "overlays it ro on the SIF venv's scitex_clew. Also "
        "honours $PAPER_SCITEX_CLEW_HOST_SCITEX_CLEW_SRC.",
    )
    p.add_argument(
        "--host-scitex-clew-target",
        default=None,
        dest="host_scitex_clew_target",
        help="Container-side mount point for --host-scitex-clew-src.",
    )
    p.add_argument(
        "--gate-venv",
        type=Path,
        default=None,
        dest="gate_venv",
        help="Host path to a container-python submission-gate "
        "venv (e.g. one built with the SIF's /opt/venv-sac "
        "python that carries scitex-dev's `gate` subcommand, "
        "absent from the baked SIF scitex-dev). When set: the "
        "venv is bind-mounted ro into the capsule at the SAME "
        "host path AND "
        "CLEW_GATE_CLI=<gate-venv>/bin/scitex-dev is injected "
        "into spec.apptainer.env so the in-capsule "
        "clew_submit.py resolves `scitex-dev gate` to this "
        "venv instead of the PATH default. Also honours "
        "$CLEW_GATE_VENV (CLI > env > omit). Unset ->  no bind, "
        "no env (strictly back-compat).",
    )
    p.add_argument(
        "--solver-venv",
        type=Path,
        default=None,
        dest="solver_venv",
        help="Host path to a full-scitex-stack ANALYSIS venv "
        "(built with the SIF's container python for ABI "
        "match; carries scitex + scitex-clew + scitex-io/"
        "session/figrecipe etc.). The baked SIF /opt/venv-sac "
        "python is stripped and cannot `import scitex`, so a "
        "solver following the scitexification playbook "
        "(@stx.session, stx.io.save, stx.plt) dies at import. "
        "When set: the venv is bind-mounted ro into the "
        "capsule at the SAME host path AND the apptainer env "
        "gains SOLVER_PYTHON=<solver-venv>/bin/python (the "
        "explicit interpreter the prompt tells the solver to "
        "run its analysis with — bare `python` is left "
        "UNTOUCHED so SAC's own boot / model-driving python "
        "keeps resolving to the SIF /opt/venv-sac) plus "
        "PYTHONNOUSERSITE=1, PYTHONPATH= and "
        "MPLCONFIGDIR=/workdir/.mplconfig (a writable dir under "
        "the punim0264 runs bind; $HOME is read-only "
        "punim2354). Also honours $CLEW_SOLVER_VENV (CLI > env "
        "> omit). Unset -> no bind, no env (strictly "
        "back-compat).",
    )
    p.add_argument(
        "--print", action="store_true", help="Also print the rendered YAML to stdout."
    )
    p.add_argument("--dry-run", action="store_true", help="Render but do not write.")
    return p


__all__ = ["build_argparser"]

# EOF
