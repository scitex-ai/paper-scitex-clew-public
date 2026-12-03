"""Tolerant loader + lookup for the agent's ``claims.json`` artefact.

The agent's canonical output is documented in
``docs/CLAIMS_CONTRACT.md`` as
``{"capsule_id": "...", "claims": [{"question": "...", "answer": "..."}]}``,
but historically the verifier has accepted several alternative shapes
(list-at-top-level, ``results``/``answers`` keys, plain dict). We keep
that tolerance so that pre-contract agent runs still score; the
``--validate-only`` mode (see ``_shape.py``) is the strict gate.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _load_claims_json(claims_path: Path) -> dict | None:
    """Return parsed JSON, ``None`` if file missing, or an error stub on read failure."""
    try:
        with claims_path.open() as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        return {"__error__": f"failed to read claims.json: {exc}"}
    return data


def _extract_claims_list(claims_blob: Any) -> list[dict]:
    """Best-effort flatten of the agent's claims.json into ``[{question, answer}, ...]``.

    Accepts:
      - ``{"claims": [...]}``
      - ``{"results": [...]}``
      - ``{"answers": [...]}``
      - top-level list of ``{question, answer}``
      - dict[question -> answer]  (cohort-A friendly)
    """
    if claims_blob is None:
        return []
    if isinstance(claims_blob, list):
        return [c for c in claims_blob if isinstance(c, dict)]
    if not isinstance(claims_blob, dict):
        return []
    for key in ("claims", "results", "answers"):
        v = claims_blob.get(key)
        if isinstance(v, list):
            return [c for c in v if isinstance(c, dict)]
    # Plain dict of {question: answer}
    flat = []
    for k, v in claims_blob.items():
        if k in ("capsule_id", "__error__"):
            continue
        if isinstance(v, (str, int, float, list, bool)):
            flat.append({"question": k, "answer": v})
    return flat


def _find_answer_for_key(
    claims: list[dict],
    key: str,
    key_aliases: tuple[str, ...] = ("question", "question_id", "id", "key",
                                    "task_id"),
) -> tuple[Any, str | None]:
    """Locate the agent's answer for ``key``, matching on common claim fields.

    Returns ``(answer_value, note)``. ``note`` is non-empty only when
    matching used a fallback heuristic.
    """
    norm_key = (key or "").strip().lower()
    for c in claims:
        for alias in key_aliases:
            v = c.get(alias)
            if isinstance(v, str) and v.strip().lower() == norm_key:
                return c.get("answer", c.get("value", c.get("result"))), None
    # Loose fallback: substring match on the question text (symmetric, so
    # the agent's claim text may be shorter or longer than the oracle key
    # — e.g. "What organism ..." vs "What organism does this crystal ...").
    for c in claims:
        q = c.get("question")
        if isinstance(q, str) and norm_key:
            qn = q.strip().lower().rstrip(".?!")
            kn = norm_key.rstrip(".?!")
            if not kn:
                continue
            # Strict head-prefix match in either direction, with a small
            # cutoff so we don't false-positive on short prefixes.
            if len(kn) >= 8 and len(qn) >= 8:
                head = min(len(kn), len(qn))
                if kn[:head] == qn[:head]:
                    return c.get("answer", c.get("value", c.get("result"))), "matched-via-prefix"
            if kn in qn or qn in kn:
                return c.get("answer", c.get("value", c.get("result"))), "matched-via-substring"
    return None, "no-matching-claim"
