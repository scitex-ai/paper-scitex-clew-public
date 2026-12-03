"""Render one capsule's SAC v3 spec to a dict via generate.py.

Extracted from ``launch_cohort.py`` 2026-06-04 to keep the orchestrator
under the project's 512-line-per-file limit; pure refactor, no
behaviour change.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable


def render_spec(
    cohort_letter: str,
    capsule_id: str,
    *,
    repo_root: Path,
    host_repo_root: Path | None = None,
    workdir_example: Path | None = None,
    python_bin: str = "/opt/venv-agent/bin/python",
    timeout_s: float = 30.0,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Render one (cohort, capsule)'s v3 spec to a dict.

    Shells ``generate.py --dry-run`` and parses the rendered YAML from
    stdout. Stderr (including the SIF-not-visible warning) is captured
    and surfaced on error only.

    ``repo_root`` is the SIF-/local-visible project root the GENERATOR
    reads from. ``host_repo_root`` is the bare-host project root the
    spec's bind sources reference. Inside a SAC SIF for SAC-from-SAC
    spawn, these MUST differ — the SIF ``/work`` mount is not
    addressable by the bare-host apptainer, which causes a silent
    50-minute hang (verified 2026-06-03 with capsule-0201225). When
    ``host_repo_root`` is None we pass nothing extra and let
    generate.py resolve it from ``$PAPER_SCITEX_CLEW_HOST_ROOT`` env
    or fall back to ``repo_root`` (back-compat for bare-host
    invocations).

    ``workdir_example`` (optional): when set, passed through to
    generate.py ``--workdir-example`` so the emitted spec carries a
    5th bind ``/workdir-example:ro`` (scitex arm). Omitted for the
    no-skill plain arm (operator brief msg 619/624, 2026-06-04).

    Raises ``RuntimeError`` if generate.py exits non-zero or returns
    no spec body (treat empty / unparseable stdout as fatal — never
    POST a malformed spec).
    """
    import yaml  # PyYAML; same dep verify.py relies on

    generate_py = repo_root / "scripts" / "cohorts" / "_shared" / "spec" / "generate.py"
    if not generate_py.is_file():
        raise FileNotFoundError(f"spec emitter not found: {generate_py}")
    cmd = [
        python_bin,
        str(generate_py),
        "--cohort", cohort_letter,
        "--capsule", capsule_id,
        "--repo-root", str(repo_root),
        "--dry-run",
    ]
    if host_repo_root is not None:
        cmd.extend(["--host-repo-root", str(host_repo_root)])
    if workdir_example is not None:
        cmd.extend(["--workdir-example", str(workdir_example)])
    _run = runner or subprocess.run
    proc = _run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"generate.py exited {proc.returncode} for {capsule_id}: "
            f"stderr={proc.stderr!r}"
        )
    spec = yaml.safe_load(proc.stdout)
    if not isinstance(spec, dict) or "spec" not in spec:
        raise RuntimeError(
            f"generate.py produced no usable spec for {capsule_id}: "
            f"stdout={proc.stdout[:300]!r}"
        )
    return spec
