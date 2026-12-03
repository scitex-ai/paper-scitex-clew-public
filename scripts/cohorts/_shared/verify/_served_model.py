#!/usr/bin/env python3
# File: scripts/cohorts/_shared/verify/_served_model.py
"""Harvest the model the API ACTUALLY served, from the session transcripts.

# Why the transcript is the only authoritative source

For the July cohort-A runs, four sources disagreed about which model ran and
nothing compared them:

    run_manifest.json engine.model         -> null in ALL 177 manifests
    run_manifest.json engine.discovery.raw -> "qwen36-35b-a3b" (a stale Qwen
                                              discovery record that served
                                              zero tokens on that path)
    RUN_CONDITIONS_*.md                    -> "Haiku"
    session JSONL message.model            -> "claude-opus-4-8"

Only the last is API-RETURNED: Claude Code writes each assistant turn's
``message.model`` exactly as the API reported it. Everything else is an
intention, a default, or a leftover. Both cohort-A arms ran 100% opus across
15,927 real assistant messages while the spec pinned haiku — the pin silently
never took effect, and an opus run wore a haiku label for three days.

Injected (non-API) assistant turns carry the ``<synthetic>`` sentinel; they
are counted separately and never treated as evidence of a served model.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

# Claude alias families: a pin may name a FAMILY ("haiku", "opus[1m]") while
# the API returns a concrete id ("claude-opus-4-8"), so family containment is
# the correct comparison for those.
_ALIAS_FAMILIES = ("haiku", "sonnet", "opus", "fable")
_SYNTHETIC_MODEL = "<synthetic>"
_BRACKET_SUFFIX_RE = re.compile(r"\[[^\]]*\]")


def normalize_model(value: str | None) -> str:
    """Lowercase and strip a bracketed context suffix (``sonnet[1m]``)."""
    return _BRACKET_SUFFIX_RE.sub("", (value or "").strip().lower()).strip()


def models_match(pinned: str | None, served: str | None) -> bool:
    """Does an API-returned model id satisfy the pin?

    A pin naming an alias FAMILY matches any served id carrying that family
    token (``haiku`` vs ``claude-haiku-4-5-20251001``). Otherwise
    exact-or-containment, which is what provider ids round-trip as.

    Deliberately strict: an unrecognised pairing reads as a MISMATCH — loud,
    with both strings printed — rather than as a pass. An empty value on
    either side is never a match; the caller reports that as
    could-not-determine.
    """
    pin, srv = normalize_model(pinned), normalize_model(served)
    if not pin or not srv:
        return False
    if pin == srv:
        return True
    for family in _ALIAS_FAMILIES:
        if family in pin:
            return family in srv
    return pin in srv or srv in pin


def harvest_served_models(sessions_dir: str | Path | None) -> dict[str, Any]:
    """Scan ``<sessions_dir>/**/*.jsonl`` for API-served model ids.

    Returns counts plus the scan statistics that make an empty result
    interpretable::

        {"sessions_dir", "files_scanned", "assistant_messages",
         "synthetic_messages", "unparseable_lines", "counts": {model: n}}

    An empty ``counts`` means UNKNOWN — no transcript, no assistant turns, or
    synthetic-only — and must never be read as agreement with the pin.
    """
    info: dict[str, Any] = {
        "sessions_dir": str(sessions_dir) if sessions_dir else None,
        "files_scanned": 0,
        "assistant_messages": 0,
        "synthetic_messages": 0,
        "unparseable_lines": 0,
        "counts": {},
    }
    if not sessions_dir:
        return info
    root = Path(sessions_dir)
    if not root.is_dir():
        return info
    counts: Counter[str] = Counter()
    for path in sorted(p for p in root.rglob("*.jsonl") if p.is_file()):
        info["files_scanned"] += 1
        _scan_file(path, info, counts)
    info["counts"] = dict(sorted(counts.items()))
    return info


def _scan_file(path: Path, info: dict[str, Any], counts: Counter) -> None:
    """Accumulate one transcript's assistant turns into ``counts``/``info``."""
    try:
        handle = path.open(errors="replace")
    except OSError:
        return
    with handle:
        for line in handle:
            # Cheap prefilter: every assistant record carries the literal
            # "assistant" role/type token. Skipping the rest keeps a
            # multi-MB transcript scan to one json.loads per real turn.
            if '"assistant"' not in line:
                continue
            try:
                obj = json.loads(line)  # stx-allow: STX-IO006 (jsonl scan)
            except Exception:  # noqa: BLE001 - a truncated tail is normal
                info["unparseable_lines"] += 1
                continue
            if not isinstance(obj, dict) or obj.get("type") != "assistant":
                continue
            info["assistant_messages"] += 1
            message = obj.get("message")
            model = message.get("model") if isinstance(message, dict) else None
            if not model or model == _SYNTHETIC_MODEL:
                info["synthetic_messages"] += 1
                continue
            counts[str(model)] += 1


def served_model(harvest: Mapping[str, Any]) -> str | None:
    """The single served model id, or ``None`` when zero or several appear.

    ``None`` on a multi-model run is deliberate: collapsing several served
    models into one "the" model would fabricate a fact. The full breakdown
    stays in ``harvest["counts"]``.
    """
    counts = harvest.get("counts") or {}
    return next(iter(counts)) if len(counts) == 1 else None


__all__ = [
    "harvest_served_models",
    "models_match",
    "normalize_model",
    "served_model",
]

# EOF
