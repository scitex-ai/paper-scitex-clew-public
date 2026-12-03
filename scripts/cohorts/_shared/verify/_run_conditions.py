#!/usr/bin/env python3
# File: scripts/cohorts/_shared/verify/_run_conditions.py
"""Declared-intent vs observed-reality checks for one capsule run.

# The disease

The harness declared an intent and never verified the intent took effect.
Two live instances, one shape:

- ``spec.claude.skills`` was hardcoded ``["scitexification"]`` for BOTH arms,
  so the plain BASELINE requested the treatment skill the experiment exists
  to measure — a contaminated control, and a live alternative explanation for
  a null delta.
- ``claude.model`` was pinned to ``haiku`` while the shared OAuth account
  served ``claude-opus-4-8`` for three days. Nothing compared the pin against
  the API-returned ``message.model`` in the session transcript.

# The shape of the fix

Resolve the intended value, record the SERVED value, compare, fail loud on
mismatch. Every check here is THREE-VALUED::

    matched | mismatched | could-not-determine

``could-not-determine`` is NEVER collapsed into ``matched`` — that collapse
IS the bug. An absent session JSONL means unknown, not pass, and unknown does
not green a run (see :func:`summarize`).

# Contract

Pure + injectable: every function takes explicit paths / mappings so tests
drive them with real fixture files (a synthetic session JSONL, a synthetic
spec, a synthetic manifest). No mocks, no network, no environment reads.
Spec reading lives in ``_spec_read``; transcript harvesting in
``_served_model``; both are re-exported here so callers have one import.
"""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_SPEC_DIR = Path(__file__).resolve().parents[1] / "spec"
if str(_SPEC_DIR) not in sys.path:
    sys.path.insert(0, str(_SPEC_DIR))
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from _arm_policy import (
    TREATMENT_MARKERS,
    UnknownArmError,
    marker_problems,
    observe_treatment_markers,
    skills_for_arm,
    undetermined_markers,
)
from _served_model import (
    harvest_served_models,
    models_match,
    normalize_model,
    served_model,
)
from _spec_read import (
    read_spec,
    scitex_method_marker,
    spec_binds,
    spec_model,
    spec_prompt,
    spec_skills,
)

# --- Three-valued verdict vocabulary. ---------------------------------
MATCHED = "matched"
MISMATCHED = "mismatched"
UNKNOWN = "could-not-determine"


def verdict(
    name: str,
    *,
    status: str,
    expected: Any,
    observed: Any,
    source: str | None,
    detail: str,
) -> dict[str, Any]:
    """One check result. ``status`` is MATCHED / MISMATCHED / UNKNOWN."""
    return {
        "check": name,
        "status": status,
        "expected": expected,
        "observed": observed,
        "source": source,
        "detail": detail,
    }


# --- Check 1: the arm's resolved skill set. ---------------------------
def check_skills(
    *,
    arm: str | None,
    spec: Mapping[str, Any] | None,
    source: str | None,
    unknown_reason: str | None = None,
) -> dict[str, Any]:
    """``spec.claude.skills`` must equal the arm's declared policy set."""
    name = "skills_resolved"
    if not arm:
        return verdict(
            name,
            status=UNKNOWN,
            expected=None,
            observed=None,
            source=source,
            detail="arm is unknown, so no per-arm skill policy applies",
        )
    try:
        expected = skills_for_arm(arm)
    except UnknownArmError as exc:
        return verdict(
            name,
            status=MISMATCHED,
            expected=None,
            observed=None,
            source=source,
            detail=str(exc),
        )
    if spec is None:
        return verdict(
            name,
            status=UNKNOWN,
            expected=expected,
            observed=None,
            source=source,
            detail=unknown_reason or "emitted spec could not be read",
        )
    observed = spec_skills(spec)
    if observed is None:
        return verdict(
            name,
            status=UNKNOWN,
            expected=expected,
            observed=None,
            source=source,
            detail=(
                "spec.claude.skills key is absent — the artefact declares "
                "nothing, so what SAC will load cannot be determined"
            ),
        )
    if sorted(observed) == sorted(expected):
        return verdict(
            name,
            status=MATCHED,
            expected=expected,
            observed=observed,
            source=source,
            detail=f"arm={arm} skill set matches policy",
        )
    return verdict(
        name,
        status=MISMATCHED,
        expected=expected,
        observed=observed,
        source=source,
        detail=(
            f"arm={arm} emitted skills {observed!r} but policy declares {expected!r}"
        ),
    )


# --- Check 2: arm separation (the POSITIVE CONTROL). ------------------
def check_arm_separation(
    *,
    arm: str | None,
    spec: Mapping[str, Any] | None,
    repo_root: str | Path | None,
    source: str | None,
    unknown_reason: str | None = None,
) -> dict[str, Any]:
    """The baseline must FAIL every scitex-only probe; the treatment passes.

    Positive control: if the plain arm can carry a marker only the treatment
    should carry, the arms are not separated and the comparison is void. The
    markers are read off the EMITTED spec — skills, the ``/prompts`` bind,
    the ``/workdir-example`` bind, and the scitex method block in the stamped
    startup prompt.
    """
    name = "arm_separation"
    if not arm:
        return verdict(
            name,
            status=UNKNOWN,
            expected=None,
            observed=None,
            source=source,
            detail="arm is unknown, so arm separation cannot be judged",
        )
    if spec is None:
        return verdict(
            name,
            status=UNKNOWN,
            expected=None,
            observed=None,
            source=source,
            detail=unknown_reason or "emitted spec could not be read",
        )
    markers = observe_treatment_markers(
        skills=spec_skills(spec),
        binds=spec_binds(spec),
        prompt=spec_prompt(spec),
        scitex_method_marker=scitex_method_marker(repo_root),
    )
    expected = {m: (False if arm == "plain" else None) for m in TREATMENT_MARKERS}
    try:
        problems = marker_problems(arm, markers)
    except UnknownArmError as exc:
        return verdict(
            name,
            status=MISMATCHED,
            expected=expected,
            observed=markers,
            source=source,
            detail=str(exc),
        )
    if problems:
        return verdict(
            name,
            status=MISMATCHED,
            expected=expected,
            observed=markers,
            source=source,
            detail="; ".join(problems),
        )
    undetermined = undetermined_markers(arm, markers)
    if undetermined:
        return verdict(
            name,
            status=UNKNOWN,
            expected=expected,
            observed=markers,
            source=source,
            detail=f"treatment markers could not be determined: {undetermined}",
        )
    return verdict(
        name,
        status=MATCHED,
        expected=expected,
        observed=markers,
        source=source,
        detail=(
            "baseline carries zero treatment markers"
            if arm == "plain"
            else "treatment carries its required markers"
        ),
    )


# --- Check 3: the model PIN (pre-flight, before compute is burnt). ----
def check_model_pin(
    *,
    spec: Mapping[str, Any] | None,
    declared: str | None,
    source: str | None,
    unknown_reason: str | None = None,
) -> dict[str, Any]:
    """PRE-FLIGHT: the emitted pin must match the run's declared model.

    ``declared`` is this run's stated intent (``$CLEW_EXPECTED_MODEL``, else
    ``$CLEW_CLAUDE_MODEL``). Running BEFORE any compute is burnt, it catches a
    spec that drifted from the run conditions: a stale ``spec.yaml``, a wrong
    ``--claude-model``, an override that silently fell back to a default.

    It CANNOT catch a server that ignores the pin — nothing local can, short
    of an API probe — which is exactly why the postflight ``model_served``
    check exists and why an un-observed served model is reported as
    could-not-determine rather than as a pass.
    """
    name = "model_pin"
    if spec is None:
        return verdict(
            name,
            status=UNKNOWN,
            expected=declared,
            observed=None,
            source=source,
            detail=unknown_reason or "emitted spec could not be read",
        )
    pinned = spec_model(spec)
    if not pinned:
        return verdict(
            name,
            status=MISMATCHED,
            expected=declared,
            observed=None,
            source=source,
            detail=(
                "spec.claude.model is absent/empty — the run carries no model "
                "pin at all"
            ),
        )
    if not declared:
        return verdict(
            name,
            status=UNKNOWN,
            expected=None,
            observed=pinned,
            source=source,
            detail=(
                f"spec pins {pinned!r} but no declared model was supplied "
                "($CLEW_EXPECTED_MODEL / $CLEW_CLAUDE_MODEL unset), so the pin "
                "cannot be checked against the run's stated intent"
            ),
        )
    if models_match(declared, pinned):
        return verdict(
            name,
            status=MATCHED,
            expected=declared,
            observed=pinned,
            source=source,
            detail=f"spec pin {pinned!r} matches declared intent {declared!r}",
        )
    return verdict(
        name,
        status=MISMATCHED,
        expected=declared,
        observed=pinned,
        source=source,
        detail=f"spec pins {pinned!r} but the run declares {declared!r}",
    )


# --- Check 4: the SERVED model (post-flight, the authoritative one). --
def check_model_served(
    *, pinned: str | None, harvest: Mapping[str, Any], source: str | None
) -> dict[str, Any]:
    """The SERVED model must satisfy the pin. Absent evidence is UNKNOWN."""
    name = "model_served"
    counts = dict(harvest.get("counts") or {})
    observed = {
        "models": counts,
        "assistant_messages": harvest.get("assistant_messages"),
        "synthetic_messages": harvest.get("synthetic_messages"),
        "files_scanned": harvest.get("files_scanned"),
    }
    if not pinned:
        return verdict(
            name,
            status=UNKNOWN,
            expected=None,
            observed=observed,
            source=source,
            detail="no pinned model recorded, so there is nothing to compare",
        )
    if not counts:
        return verdict(
            name,
            status=UNKNOWN,
            expected=pinned,
            observed=observed,
            source=source,
            detail=(
                "no API-served model found in the session transcripts "
                f"({harvest.get('files_scanned')} jsonl file(s), "
                f"{harvest.get('assistant_messages')} assistant message(s), "
                f"{harvest.get('synthetic_messages')} synthetic). Absent "
                "evidence is UNKNOWN, not a pass."
            ),
        )
    bad = sorted(m for m in counts if not models_match(pinned, m))
    if bad:
        return verdict(
            name,
            status=MISMATCHED,
            expected=pinned,
            observed=observed,
            source=source,
            detail=(
                f"pinned model {pinned!r} but the API served {bad!r} "
                f"(message counts: {counts}). The pin never took effect."
            ),
        )
    return verdict(
        name,
        status=MATCHED,
        expected=pinned,
        observed=observed,
        source=source,
        detail=f"all served models satisfy pin {pinned!r}",
    )


def summarize(checks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Roll up checks. ONLY ``matched`` passes — unknown never greens a run."""
    mismatched = [str(c.get("check")) for c in checks if c.get("status") == MISMATCHED]
    unknown = [str(c.get("check")) for c in checks if c.get("status") == UNKNOWN]
    return {
        "ok": not mismatched and not unknown,
        "mismatched": mismatched,
        "undetermined": unknown,
        "counts": dict(Counter(str(c.get("status")) for c in checks)),
    }


__all__ = [
    "MATCHED",
    "MISMATCHED",
    "UNKNOWN",
    "check_arm_separation",
    "check_model_pin",
    "check_model_served",
    "check_skills",
    "harvest_served_models",
    "models_match",
    "normalize_model",
    "read_spec",
    "scitex_method_marker",
    "served_model",
    "spec_binds",
    "spec_model",
    "spec_prompt",
    "spec_skills",
    "summarize",
    "verdict",
]

# EOF
