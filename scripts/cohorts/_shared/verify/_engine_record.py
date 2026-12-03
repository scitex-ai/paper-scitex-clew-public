#!/usr/bin/env python3
# File: scripts/cohorts/_shared/verify/_engine_record.py
"""Model + engine identity for the run manifest (recording only).

Extracted from ``emit_run_manifest.py`` 2026-07-28 (card
harness-model-provenance-unasserted) so the emitter stays under the 512-line
cap while the engine block gains the fields that make model provenance
checkable. Same sibling-module pattern the spec emitter uses.

# What v1 got wrong, and what the fields mean now

``model`` (v1) was ``$CLEW_CLAUDE_MODEL`` — the OVERRIDE knob, which is unset
whenever a run takes the default. That is precisely why the field was null in
all 177 cohort-A manifests while the runs really executed on
``claude-opus-4-8``. Three sources disagreed and nothing compared them.

    model                 SERVED. Null here at run START; filled at run END
                          from the session JSONL (the only API-returned, and
                          therefore only authoritative, record) by
                          ``assert_run_conditions --stage postflight``.
    model_pinned          the pin read back out of the EMITTED spec — what
                          the run ASKED for, not what the generator intended.
    model_requested_env   the $CLEW_CLAUDE_MODEL override knob, under a name
                          that says what it is. Null means "no override".
    discovery             NON-AUTHORITATIVE by construction, and now read
                          ONLY in provider mode. v1 probed per-user default
                          paths unconditionally, so a stale Qwen record that
                          served zero tokens was stamped onto Anthropic-direct
                          runs. A field that is always wrong is worse than an
                          absent field.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

# Discovery-JSON key aliases (the scitex-hpc writer's schema is owned
# out-of-repo; read defensively across plausible key names).
_DISCOVERY_UPDATED_KEYS = ("updated", "updated_at", "timestamp", "ts", "mtime")
_DISCOVERY_JOBID_KEYS = ("job_id", "jobid", "slurm_job_id", "job", "jobId")
# Substring denylist: redact any discovery key whose lowercase name CONTAINS
# one of these — compound keys (litellm_master_key / vllm_api_token) slip an
# exact match.
_SECRET_SUBSTRINGS = (
    "key",
    "token",
    "secret",
    "password",
    "passwd",
    "credential",
)
_DISCOVERY_ENV_KEYS = ("CLEW_QWEN_ENDPOINT_GPFS", "CLEW_QWEN_ENDPOINT_SCRATCH")

_DISCOVERY_NOT_AUTHORITATIVE = (
    "NON-AUTHORITATIVE: a discovery record describes an endpoint that was "
    "advertised, never a model that served tokens. Read only in provider "
    "mode (CLEW_ENGINE_URL set). The authoritative served model is "
    "engine.model, harvested from the session JSONL at run end."
)


def _resolve_discovery_path(env: Mapping[str, str]) -> Path | None:
    """Locate the Qwen discovery JSON — PROVIDER MODE ONLY.

    Mirrors ``_qwen_endpoint_probe.sh``: explicit
    ``CLEW_QWEN_ENDPOINT_GPFS/SCRATCH`` env (if a real file) -> per-user
    defaults -> the first env-provided path even if missing (so
    ``_read_discovery`` records what was attempted).

    The provider-mode gate is the 2026-07-28 fix: without it, an
    Anthropic-direct run picked up whatever stale ``qwen-endpoint.json``
    happened to sit in the user's GPFS dir and recorded it as this run's
    engine — the "qwen36-35b-a3b" that served zero tokens.
    """
    if not env.get("CLEW_ENGINE_URL"):
        return None
    for key in _DISCOVERY_ENV_KEYS:
        value = env.get(key)
        if value and Path(value).is_file():
            return Path(value)
    user = env.get("USER") or env.get("LOGNAME") or "ywatanabe"
    for cand in (
        Path(f"/data/gpfs/projects/punim0264/{user}/qwen-endpoint.json"),
        Path(f"/data/scratch/projects/punim0264/{user}/qwen-endpoint.json"),
    ):
        if cand.is_file():
            return cand
    for key in _DISCOVERY_ENV_KEYS:
        value = env.get(key)
        if value:
            return Path(value)
    return None


def _read_discovery(discovery_path: str | Path | None) -> dict[str, Any]:
    """Read the Qwen discovery JSON -> ``{..., raw, raw_redacted_keys}``.

    Secret-ish keys (substring denylist) move out of ``raw`` into
    ``raw_redacted_keys`` (names only, never values); never raises. Always
    carries ``authoritative: False`` so no downstream reader can mistake this
    for evidence of what ran.
    """
    info: dict[str, Any] = {
        "authoritative": False,
        "note": _DISCOVERY_NOT_AUTHORITATIVE,
        "path": str(discovery_path) if discovery_path else None,
        "found": False,
        "updated": None,
        "job_id": None,
        "node": None,
        "litellm_port": None,
        "raw": None,
        "raw_redacted_keys": [],
    }
    if not discovery_path:
        return info
    try:
        data = json.loads(Path(discovery_path).read_text())  # stx-allow: STX-IO006
    except Exception:  # noqa: BLE001 - an absent/garbled record is recorded, not raised
        return info
    info["found"] = True
    if not isinstance(data, dict):
        return info

    def _first(keys: tuple[str, ...]) -> Any:
        for key in keys:
            value = data.get(key)
            if value not in (None, ""):
                return value
        return None

    info["updated"] = _first(_DISCOVERY_UPDATED_KEYS)
    info["job_id"] = _first(_DISCOVERY_JOBID_KEYS)
    info["node"] = data.get("node")
    info["litellm_port"] = data.get("litellm_port")
    raw: dict[str, Any] = {}
    redacted: list[str] = []
    for key, value in data.items():
        if any(tok in key.lower() for tok in _SECRET_SUBSTRINGS):
            redacted.append(key)
        else:
            raw[key] = value
    info["raw"] = raw
    info["raw_redacted_keys"] = sorted(redacted)
    return info


def _engine_info(
    env: Mapping[str, str],
    *,
    discovery_path: str | Path | None = None,
    model_pinned: str | None = None,
    model_pinned_source: str | None = None,
) -> dict[str, Any]:
    """Model + engine identity. Records the auth-token env-var NAME only.

    ``model`` is null here BY DESIGN: at run start no model has been served
    yet, and guessing one is how a haiku label ended up on an opus run. It is
    filled at run end from the session transcript.
    """
    disc = _read_discovery(discovery_path)
    raw = disc.get("raw") or {}
    max_model_len: Any = raw.get("max_model_len", raw.get("max-model-len"))
    if max_model_len is None:
        ev = env.get("CLEW_MAX_MODEL_LEN")
        max_model_len = (
            int(ev) if (ev is not None and str(ev).isdigit()) else (ev or None)
        )
    engine_url = env.get("CLEW_ENGINE_URL") or None
    return {
        "model": None,
        "model_source": None,
        "model_observed": None,
        "model_pinned": model_pinned or None,
        "model_pinned_source": model_pinned_source or None,
        "model_requested_env": env.get("CLEW_CLAUDE_MODEL") or None,
        "base_url": engine_url,
        "auth_token_env": env.get("CLEW_AUTH_TOKEN_ENV")
        or ("CLEW_VLLM_TOKEN" if engine_url else None),
        "litellm_host": env.get("CLEW_LITELLM_HOST") or None,
        "litellm_port": env.get("CLEW_LITELLM_PORT") or None,
        "max_model_len": max_model_len,
        "discovery": disc,
    }


__all__ = ["_engine_info", "_read_discovery", "_resolve_discovery_path"]

# EOF
