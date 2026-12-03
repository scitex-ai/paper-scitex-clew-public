#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/spec/_autonomous.py
"""The ``spec.autonomous`` block + the submission-gate completion sentinel.

Extracted from ``_emit.build_spec`` (2026-07-04, submission-gate PR) to
keep the emitter under the 512-line limit AND to host the ``drive_until``
completion-token policy in one place.

SAC threads ``spec.autonomous.{enabled,drive_until,max_turns,kick_text}``
into the inner runner: the ``_autonomous_loop`` posts the mission text,
awaits the SDK reply, EXITS on a ``drive_until`` substring match in that
reply, otherwise kicks with ``kick_text`` and loops up to ``max_turns``.
"""

from __future__ import annotations

# The completion token the SAC autonomous loop matches to END the run when
# the submission-gate path is active. Printed ONLY by the submit command
# (scripts/cohorts/_shared/prompts/clew_submit.py) AFTER the pre-submission
# gate passes, so the solver cannot self-declare completion with broken
# provenance the way the bare ``DONE`` token allowed. Keep in sync with
# clew_submit.py::COMPLETION_SENTINEL.
COMPLETION_SENTINEL = "CLEW_SUBMISSION_ACCEPTED"

# Legacy self-declared completion token (pre-gate baseline / plain arm).
_LEGACY_DRIVE_UNTIL = "DONE"


def build_autonomous_block(
    max_turns: int | None,
    *,
    submit_gate: bool = False,
) -> dict | None:
    """Return the ``spec.autonomous`` dict, or ``None`` to omit the block.

    ``max_turns=None`` omits the block entirely (SAC falls back to its
    default unconstrained drive-until-natural-completion).

    ``submit_gate`` selects the completion mechanism:
      - ``False`` (default, baseline / plain arm): ``drive_until="DONE"``
        with the historical kick text — the solver ends the run by
        printing ``DONE`` itself.
      - ``True`` (gated scitex arm): ``drive_until`` is the
        :data:`COMPLETION_SENTINEL`, which ONLY the submit command emits
        on a gate-passed submission. The kick text points the solver at
        the submit command instead of at ``DONE``.
    """
    if max_turns is None:
        return None

    if submit_gate:
        drive_until = COMPLETION_SENTINEL
        kick_text = (
            "Not finished yet. Draft submission/submission.json, then run "
            "`python /workdir/.scitex/clew_submit.py /workdir` to submit — "
            "it runs the pre-submission gate and only completes once the "
            "gate passes. If it prints fix hints, fix them and re-run."
        )
    else:
        drive_until = _LEGACY_DRIVE_UNTIL
        kick_text = "Continue. Print DONE when finished."

    return {
        "enabled": True,
        "drive_until": drive_until,
        "max_turns": int(max_turns),
        "kick_text": kick_text,
    }


__all__ = ["COMPLETION_SENTINEL", "build_autonomous_block"]

# EOF
