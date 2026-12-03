#!/usr/bin/env python3
# File: scripts/cohorts/_shared/spec/_arm_policy.py
"""Per-arm TREATMENT policy — the single source of truth for what the
``scitex`` (treatment) and ``plain`` (baseline) arms may carry.

# Why this module exists

The paper's headline is a paired scitex-vs-plain comparison. The manipulation
is "does the solver get the SciTeX/Clew method or not", so every treatment
carrier must be arm-gated AND the gating must be verifiable from the emitted
artefact — not merely intended in the generator.

It was not. Until 2026-07-28 ``_emit.build_spec`` hardcoded
``spec.claude.skills = ["scitexification"]`` with NO arm conditional, so the
PLAIN baseline requested the very skill the experiment exists to measure,
while every OTHER carrier (prompt method block, ``/prompts`` bind,
``/workdir-example`` bind, per-arm gate config, host scitex overlay) WAS
correctly gated. A partly-applied manipulation is the worst case: the spec
reads as correctly separated until you check that one line.

# What lives here

- ``skills_for_arm``            — the declared skill set per arm (the fix).
- ``observe_treatment_markers`` — what the EMITTED spec actually carries.
- ``REQUIRED_SCITEX_MARKERS``   — the treatment markers that are
  unconditional (env-conditional ones are recorded, never required).

The observation half is deliberately separate from the declaration half:
``_emit`` WRITES the spec from ``skills_for_arm``; the run-start assertion
(``verify/_run_conditions.py``) re-derives the expectation from this same
policy and compares it against the spec FILE on disk. That is not a
tautology — it catches a stale spec from a prior arm/commit, a hand-edit, an
older generate.py, and any future carrier that forgets its ``if arm``.

Markers are TRI-STATE (``True`` / ``False`` / ``None`` = could-not-determine).
``None`` must never be read as "absent"; the caller turns it into an explicit
could-not-determine verdict.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

ARMS: tuple[str, ...] = ("scitex", "plain")

# The declared skill set per arm. The plain baseline gets NO scitex skill —
# an EXPLICIT empty list (not an omitted key) so the opt-out is visible in
# the emitted YAML and assertable offline, mirroring the ``channels: []``
# discipline already used for the bus lockout.
_SKILLS_BY_ARM: dict[str, tuple[str, ...]] = {
    "scitex": ("scitexification",),
    "plain": (),
}

# --- Treatment markers observable in the emitted spec. -----------------
MARKER_SKILL = "skills_scitexification"
MARKER_PROMPTS_BIND = "prompts_bind"
MARKER_WORKDIR_EXAMPLE_BIND = "workdir_example_bind"
MARKER_METHOD_BLOCK = "scitex_method_block"

TREATMENT_MARKERS: tuple[str, ...] = (
    MARKER_SKILL,
    MARKER_PROMPTS_BIND,
    MARKER_WORKDIR_EXAMPLE_BIND,
    MARKER_METHOD_BLOCK,
)

# Markers the scitex arm carries UNCONDITIONALLY. The two bind markers are
# environment-conditional by design (the launcher WARNs and continues when
# the workdir-example tree is absent; --no-prompts-bind is arm-driven but a
# caller may legitimately omit the prompts dir), so they are RECORDED for
# both arms but only REQUIRED for neither. The plain arm must carry ZERO of
# all four — that asymmetry is the positive control.
REQUIRED_SCITEX_MARKERS: tuple[str, ...] = (MARKER_SKILL, MARKER_METHOD_BLOCK)


class UnknownArmError(ValueError):
    """Raised for an arm outside :data:`ARMS` — never defaulted."""


def skills_for_arm(arm: str) -> list[str]:
    """The ``spec.claude.skills`` list for ``arm``.

    ``scitex`` -> ``["scitexification"]`` (auto-load the GENERAL method
    skill, so the translation method comes from the canonical skill rather
    than a per-project prompt). ``plain`` -> ``[]``.

    Fails loud on an unknown arm: silently defaulting to the treatment set
    is exactly the failure this module exists to prevent.
    """
    try:
        return list(_SKILLS_BY_ARM[arm])
    except KeyError:
        raise UnknownArmError(
            f"unknown experiment arm {arm!r}; expected one of {ARMS}. "
            "Refusing to guess a skill set — an un-gated treatment skill on "
            "the baseline arm invalidates the paired comparison."
        ) from None


def _bind_has_target(binds: Iterable[Any], target: str) -> bool:
    """True when any ``src:target[:mode]`` bind string mounts ``target``."""
    for raw in binds:
        parts = str(raw).split(":")
        if len(parts) >= 2 and parts[1] == target:
            return True
    return False


def observe_treatment_markers(
    *,
    skills: Sequence[str] | None,
    binds: Sequence[Any] | None,
    prompt: str | None,
    scitex_method_marker: str | None,
) -> dict[str, bool | None]:
    """Observe the treatment markers actually present in an emitted spec.

    Every argument may be ``None`` for "the artefact did not tell us", which
    maps to a ``None`` marker (could-not-determine) rather than ``False``.

    ``scitex_method_marker`` is a distinctive line lifted from
    ``method_scitex.tmpl`` itself (see ``_run_conditions.scitex_method_marker``)
    — never a hand-typed token, so the probe cannot drift from the partial.
    """
    markers: dict[str, bool | None] = {}
    markers[MARKER_SKILL] = (
        None if skills is None else any(s == "scitexification" for s in skills)
    )
    if binds is None:
        markers[MARKER_PROMPTS_BIND] = None
        markers[MARKER_WORKDIR_EXAMPLE_BIND] = None
    else:
        markers[MARKER_PROMPTS_BIND] = _bind_has_target(binds, "/prompts")
        markers[MARKER_WORKDIR_EXAMPLE_BIND] = _bind_has_target(
            binds, "/workdir-example"
        )
    if prompt is None or not scitex_method_marker:
        markers[MARKER_METHOD_BLOCK] = None
    else:
        markers[MARKER_METHOD_BLOCK] = scitex_method_marker in prompt
    return markers


def marker_problems(arm: str, markers: Mapping[str, bool | None]) -> list[str]:
    """Policy violations for ``arm`` given observed ``markers``.

    Returns a list of human-readable problems; empty means "separated as
    designed". ``None`` markers are NOT problems here — the caller reports
    them as could-not-determine, which is a distinct (and also non-passing)
    outcome. Raises :class:`UnknownArmError` for an unknown arm.
    """
    if arm not in ARMS:
        raise UnknownArmError(f"unknown experiment arm {arm!r}; expected {ARMS}")
    problems: list[str] = []
    if arm == "plain":
        for name in TREATMENT_MARKERS:
            if markers.get(name) is True:
                problems.append(
                    f"baseline arm carries treatment marker {name!r} — the "
                    "plain arm must carry ZERO treatment markers"
                )
        return problems
    for name in REQUIRED_SCITEX_MARKERS:
        if markers.get(name) is False:
            problems.append(
                f"treatment arm is MISSING required marker {name!r} — the "
                "scitex arm must carry the treatment it is measuring"
            )
    return problems


def undetermined_markers(arm: str, markers: Mapping[str, bool | None]) -> list[str]:
    """Marker names that matter for ``arm`` but could not be determined."""
    relevant = TREATMENT_MARKERS if arm == "plain" else REQUIRED_SCITEX_MARKERS
    return [n for n in relevant if markers.get(n) is None]


__all__ = [
    "ARMS",
    "MARKER_METHOD_BLOCK",
    "MARKER_PROMPTS_BIND",
    "MARKER_SKILL",
    "MARKER_WORKDIR_EXAMPLE_BIND",
    "REQUIRED_SCITEX_MARKERS",
    "TREATMENT_MARKERS",
    "UnknownArmError",
    "marker_problems",
    "observe_treatment_markers",
    "skills_for_arm",
    "undetermined_markers",
]

# EOF
