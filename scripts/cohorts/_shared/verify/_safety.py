"""Mount-discipline guard for the verifier's output paths.

Refuses to write anywhere under any cohort's
``data/cohort_<x>_*/src/benchmark/`` (= the agent-visible
``/questions:ro`` mount). Makes oracle leakage into the SAC/SAC-from-SAC
mount set structurally impossible regardless of how the operator passes
``--out``.
"""

from __future__ import annotations

from pathlib import Path

from _constants import _FORBIDDEN_OUT_SUBSTRINGS


class MountSafetyError(RuntimeError):
    """Raised when the verifier is asked to write into the agent mount set."""


def _assert_safe_out_path(p: Path) -> None:
    """Refuse to write into agent-visible mount-set paths.

    The verifier MAY only write to ``runs/...`` (where the agent's
    claims.json already lives — the agent never reads back from
    ``/workdir``'s mount on the host) or to operator-private locations.
    It MUST NOT write to anything under
    ``data/cohort_<x>_*/src/benchmark/``.
    """
    s = str(p.resolve())
    for bad in _FORBIDDEN_OUT_SUBSTRINGS:
        if bad in s:
            raise MountSafetyError(
                f"verifier refused to write to agent-visible mount: {s} "
                f"(matches forbidden substring {bad!r})"
            )
