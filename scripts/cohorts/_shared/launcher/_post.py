"""HTTP POST helper for the cohort launcher.

Split out of ``launch_cohort.py`` so the orchestrator module stays
under the project's per-file line cap. ``launch_cohort`` re-exports
``post_spawn`` and ``_DEFAULT_TIMEOUT_S`` so existing consumers
(`from launch_cohort import post_spawn`) keep working unchanged.

Mirrors SAC's ``_spawn_client.request_spawn`` body shape (name, caller,
spec, overwrite). Stdlib-only on purpose (no ``requests`` dep) — same
constraint as the rest of the cohort tooling.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable
from urllib import error as urlerror
from urllib import request as urlrequest


__all__ = ["post_spawn", "DEFAULT_TIMEOUT_S"]


DEFAULT_TIMEOUT_S = 60.0


def post_spawn(
    *,
    name: str,
    caller: str | None,
    spec: dict[str, Any],
    overwrite: bool = False,
    base_url: str | None = None,
    bearer: str | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    opener: Callable[..., Any] | None = None,
) -> tuple[int, dict[str, Any] | str]:
    """POST one spawn request to ``${base_url}/agents``.

    Returns ``(http_status, parsed_body)`` where ``parsed_body`` is a
    dict when the response is JSON, else a string. Network / transport
    errors raise ``RuntimeError``; HTTP 4xx/5xx are RETURNED as the
    status with the body (caller decides whether to raise).

    ``opener`` is injected for tests — same shape as
    SAC's ``_spawn_client.request_spawn``. Production: pass None and
    we use ``urllib.request.urlopen``.
    """
    base = (base_url or os.environ.get("SAC_LISTEN_BASE_URL") or "").strip().rstrip("/")
    if not base:
        raise RuntimeError(
            "post_spawn: SAC_LISTEN_BASE_URL not set; cannot reach host "
            "listen. (The apptainer runtime injects this for in-SIF "
            "launches; on bare host export it explicitly.)"
        )
    token = bearer if bearer is not None else os.environ.get("SAC_LISTEN_BEARER")
    if not token:
        raise RuntimeError(
            "post_spawn: SAC_LISTEN_BEARER not set; host listen will "
            "reject the request (`missing bearer token`)."
        )
    body: dict[str, Any] = {
        "name": name,
        "spec": spec,
        "overwrite": bool(overwrite),
    }
    if caller:
        body["caller"] = caller
    payload = json.dumps(body).encode("utf-8")
    url = f"{base}/agents"
    req = urlrequest.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    _opener = opener or urlrequest.urlopen
    try:
        with _opener(req, timeout=timeout_s) as r:  # type: ignore[arg-type]
            raw = r.read()
            status = r.status
    except urlerror.HTTPError as e:
        raw = e.read() if hasattr(e, "read") else b""
        status = e.code
    except urlerror.URLError as e:
        raise RuntimeError(
            f"post_spawn: transport error to {url}: {e}"
        ) from e
    try:
        parsed: dict[str, Any] | str = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        parsed = raw.decode("utf-8", errors="replace")
    return status, parsed


# EOF
