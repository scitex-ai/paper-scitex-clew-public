"""API-key slots: load ONE value, probe liveness with SAC's own functions, rotate.

Secret hygiene: values are read into this process only, never printed or
logged; everything this module returns or records names env VARS only.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ._files import read_json, write_json
from ._layout import SECRETS_FILE, STAGE_ROOT

#: Slots probed alive on 2026-11-16 (03..08). Re-probed before every batch.
DEFAULT_KEY_VARS = tuple(f"OPENCODE_GO_API_KEY_{i:02d}" for i in range(3, 9))
PROVIDER = "opencode-go"
ROTATION_STATE = STAGE_ROOT / "_key_rotation.json"


def key_value(var: str, secrets_file: str | Path = SECRETS_FILE) -> str:
    """The value of ``var``: from this process' env, else sourced from the file.

    Sourcing happens in a child bash that prints ONLY that variable to a pipe
    read here; the value never reaches a terminal or a log.
    """
    if os.environ.get(var):
        return os.environ[var]
    proc = subprocess.run(
        [
            "bash",
            "-c",
            'set -a; . "$1" >/dev/null 2>&1; printf %s "${!2}"',
            "_",
            str(secrets_file),
            var,
        ],
        capture_output=True,
        text=True,
        timeout=20,
        env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())},
    )
    if not proc.stdout:
        raise KeyError(f"{var} is not set in the environment nor in the secrets file")
    return proc.stdout


def _liveness():
    try:
        from scitex_agent_container._account import api_key_liveness as live
    except ImportError as exc:
        raise ImportError(
            "scitex_agent_container._account.api_key_liveness is required for key "
            "probing (SAC >= the version that ships it; e.g. PYTHONPATH="
            "~/proj/scitex-agent-container/src)"
        ) from exc
    return live


def probe_keys(key_vars=DEFAULT_KEY_VARS, timeout_s: float = 15.0) -> dict[str, dict]:
    """{var: {verdict, reason, http_status}} via SAC's _probe_once + classify_status."""
    live = _liveness()
    url = live.LIVENESS_URLS[PROVIDER]
    out = {}
    for var in key_vars:
        try:
            token = key_value(var)
        except KeyError:
            out[var] = {"verdict": "missing", "reason": "unset", "http_status": None}
            continue
        status, body = live._probe_once(url, token, timeout_s)
        verdict, reason = live.classify_status(PROVIDER, status, body)
        out[var] = {"verdict": verdict, "reason": reason, "http_status": status}
    return out


def alive(probe: dict[str, dict]) -> list[str]:
    return [v for v, r in probe.items() if r["verdict"] == "alive"]


def next_key(alive_vars: list[str], state_file: str | Path = ROTATION_STATE) -> str:
    """Round-robin over ``alive_vars`` (persisted), skipping vars no longer alive."""
    if not alive_vars:
        raise RuntimeError("no alive API key slot")
    state_file = Path(state_file)
    last = read_json(state_file).get("last") if state_file.is_file() else None
    order = sorted(alive_vars)
    if last in order:
        choice = order[(order.index(last) + 1) % len(order)]
    else:
        later = [v for v in order if last is not None and v > last]
        choice = later[0] if later else order[0]
    write_json(state_file, {"last": choice})
    return choice
