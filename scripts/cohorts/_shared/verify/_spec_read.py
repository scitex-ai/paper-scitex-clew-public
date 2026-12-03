#!/usr/bin/env python3
# File: scripts/cohorts/_shared/verify/_spec_read.py
"""Read the DECLARED intent back out of an emitted capsule ``spec.yaml``.

The spec is the artefact that actually drives SAC, so it — not the generator
that wrote it — is what a run-condition assertion must read. Re-deriving the
expectation from policy and comparing it against this file catches a stale
spec from a prior arm/commit, a hand-edit, an older ``generate.py``, and any
future treatment carrier that forgets its ``if arm``.

Every accessor distinguishes "absent" (``None``) from "declared empty"
(``[]`` / ``""``). Conflating the two is how a could-not-determine silently
becomes a pass.

Deliberately NO hand-rolled YAML fallback: without PyYAML we report
could-not-determine. A guessed parse that returns a plausible-but-wrong value
is precisely the class of bug this package exists to kill.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

_METHOD_TMPL_REL = ("scripts", "cohorts", "_shared", "method_scitex.tmpl")


def read_spec(spec_path: str | Path | None) -> tuple[dict | None, str | None]:
    """Load an emitted ``spec.yaml``.

    Returns ``(spec, unknown_reason)``. On any failure the spec is ``None``
    and the reason explains why, so the caller can emit an explicit
    could-not-determine verdict instead of assuming anything.
    """
    if not spec_path:
        return None, "no spec path supplied"
    path = Path(spec_path)
    if not path.is_file():
        return None, f"spec not found: {path}"
    try:
        import yaml  # type: ignore
    except ImportError:
        return None, (
            "PyYAML is not importable, so the emitted spec cannot be read; "
            "install pyyaml into the launcher python"
        )
    try:
        # The launcher python is a bare python3 on a Spartan compute node
        # with no scitex on its path, and this is a pure read-back of our
        # OWN emitted artefact (no research value to track).
        data = yaml.safe_load(path.read_text())  # stx-allow: STX-IO010
    except Exception as exc:  # noqa: BLE001 - report, never guess
        return None, f"spec unparseable ({path}): {exc!r}"
    if not isinstance(data, dict):
        return None, f"spec is not a mapping: {path}"
    return data, None


def _inner(spec: Mapping[str, Any] | None) -> dict[str, Any]:
    inner = (spec or {}).get("spec")
    return inner if isinstance(inner, dict) else {}


def spec_claude(spec: Mapping[str, Any] | None) -> dict[str, Any]:
    """The ``spec.claude`` block (``{}`` when absent)."""
    claude = _inner(spec).get("claude")
    return claude if isinstance(claude, dict) else {}


def spec_skills(spec: Mapping[str, Any] | None) -> list[str] | None:
    """``spec.claude.skills`` verbatim, or ``None`` when the key is absent.

    Absent (``None``) and explicitly empty (``[]``) are DIFFERENT facts: the
    first is unknown, the second is the plain arm's declared opt-out.
    """
    skills = spec_claude(spec).get("skills", None)
    if skills is None:
        return None
    if isinstance(skills, (list, tuple)):
        return [str(s) for s in skills]
    return [str(skills)]


def spec_model(spec: Mapping[str, Any] | None) -> str | None:
    """``spec.claude.model`` — the PIN, i.e. what the run asked for."""
    model = spec_claude(spec).get("model")
    return str(model) if model else None


def spec_binds(spec: Mapping[str, Any] | None) -> list[str] | None:
    """``spec.apptainer.binds`` verbatim, or ``None`` when absent."""
    appt = _inner(spec).get("apptainer")
    binds = appt.get("binds") if isinstance(appt, dict) else None
    if isinstance(binds, (list, tuple)):
        return [str(b) for b in binds]
    return None


def spec_prompt(spec: Mapping[str, Any] | None) -> str | None:
    """The stamped mission text (``spec.startup_prompts[0]``)."""
    prompts = _inner(spec).get("startup_prompts")
    if isinstance(prompts, (list, tuple)) and prompts:
        return str(prompts[0])
    return None


def scitex_method_marker(repo_root: str | Path | None) -> str | None:
    """A distinctive line lifted from ``method_scitex.tmpl`` itself.

    This is the prompt-side treatment probe. Reading it FROM the partial
    (rather than hard-coding a token) means the probe cannot drift away from
    the actual treatment text when that text is edited. ``None`` when the
    partial is unreadable — reported as could-not-determine, never as absent.
    """
    if not repo_root:
        return None
    try:
        text = Path(repo_root).joinpath(*_METHOD_TMPL_REL).read_text(errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return None


__all__ = [
    "read_spec",
    "scitex_method_marker",
    "spec_binds",
    "spec_claude",
    "spec_model",
    "spec_prompt",
    "spec_skills",
]

# EOF
