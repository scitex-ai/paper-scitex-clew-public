"""Numeric coercion utilities shared by the cohort A + B scorers.

Both ``_score_a_numeric`` and ``_score_b_str``/``_score_b_range`` need to
tolerantly coerce agent string answers to floats; centralising those
helpers here prevents drift.
"""

from __future__ import annotations

import math
import re
from typing import Any

_NUM_NORMALIZE_RE = re.compile(r"[, _]")


def _to_float(x: Any) -> float | None:
    """Numeric coercion mirroring CORE-Bench evaluations.py (strip '%').

    Returns ``None`` when ``x`` cannot be coerced. ``bool`` is explicitly
    rejected (CORE-Bench treats numeric strictly even though ``bool`` is
    an ``int`` subclass).
    """
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)) and not (isinstance(x, float) and math.isnan(x)):
        return float(x)
    if isinstance(x, str):
        s = x.strip().replace("%", "")
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _normalize_numeric_string(s: str) -> str:
    """Strip thousands-separators, spaces, underscores from a numeric string.

    Used as the fallback path in cohort-B str-verifier so that
    ``"19,159"`` and ``"19159"`` compare equal under
    ``math.isclose(_to_float(a), _to_float(b))``.
    """
    return _NUM_NORMALIZE_RE.sub("", s.strip())
