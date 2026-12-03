"""Typed result dataclasses for the cohort launcher.

Split out of ``launch_cohort.py`` so the orchestrator module stays under
the project's per-file line cap. ``launch_cohort`` re-exports
``LaunchResult`` and ``LaunchOutcome`` so existing consumers
(`from launch_cohort import LaunchResult, LaunchOutcome`) keep working
unchanged.
"""

from __future__ import annotations

import dataclasses
from typing import Any


__all__ = ["LaunchResult", "LaunchOutcome"]


@dataclasses.dataclass
class LaunchResult:
    """One launch attempt outcome — serialized into the summary JSON."""

    capsule_id: str
    agent_name: str
    status: str  # "started" | "rejected" | "error" | "skipped"
    http_status: int | None = None
    returncode: int | None = None
    started_at: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class LaunchOutcome:
    """Per-cohort aggregate summary."""

    cohort: str
    cohort_slug: str
    n_total: int
    n_started: int
    n_rejected: int
    n_error: int
    n_skipped: int
    rows: list[LaunchResult]

    def to_dict(self) -> dict[str, Any]:
        d = dataclasses.asdict(self)
        d["rows"] = [r.to_dict() if hasattr(r, "to_dict") else r for r in self.rows]
        return d


# EOF
