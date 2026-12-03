"""Mount-discipline guard for the per-capsule SAC spec.

Refuses to let the spec emitter declare a bind whose host source
contains any oracle-shaped substring. Mirrors the same forbidden list
the host-side verifier (``scripts/cohorts/_shared/verify/_constants.py``)
uses for its ``_assert_safe_out_path`` check, so the two enforcement
points stay aligned.

This is the structural backstop behind the agent's prompt-level
guarantee that ``/questions/`` carries the masked manifest only and
no oracle is reachable.
"""

from __future__ import annotations

from pathlib import Path


FORBIDDEN_HOST_SUBSTRINGS: tuple[str, ...] = (
    ".scitex/oracles",
    "/oracles/",
    "/oracle/",
    "score.json",
    "score_summary",
    "ground_truth",
    "answer_key",
)


class MountDisciplineError(RuntimeError):
    """Raised when a proposed bind source contains a forbidden substring."""


def assert_safe_bind(label: str, host_path: str | Path) -> None:
    """Refuse to mount any host path that smells like an oracle artifact.

    ``label`` is just for the error message (e.g. ``"capsule"``,
    ``"questions"``); the actual check is purely substring against
    ``str(host_path)``.
    """
    s = str(host_path)
    for needle in FORBIDDEN_HOST_SUBSTRINGS:
        if needle in s:
            raise MountDisciplineError(
                f"mount-discipline violation: {label} bind source {s!r} "
                f"contains forbidden substring {needle!r} — agents must "
                "not have OS-level access to oracle / scoring artifacts."
            )


def assert_safe_bind_set(binds: dict[str, str | Path]) -> None:
    """Convenience: validate every bind in a label -> host_path dict."""
    for label, host_path in binds.items():
        assert_safe_bind(label, host_path)
