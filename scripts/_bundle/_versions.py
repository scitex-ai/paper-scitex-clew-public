"""Versions / environment fingerprint for the bundle.

Collects MODEL, language/runtime versions, package versions and the
git revision of the repo being bundled. NEVER raises on missing tools
or unimportable modules: every probe falls back to a stable string.

The bundle's ``versions.json`` consumer (the paper author) needs a
*complete shape* even when a probe failed — that way the absence of a
field is itself a signal.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


_UNKNOWN = "unknown"


def _safe_run(cmd: list[str], timeout: float = 5.0) -> str:
    """Run ``cmd`` and return stdout stripped; return ``_UNKNOWN`` on any failure."""
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return _UNKNOWN
    out = (res.stdout or "").strip()
    if not out:
        out = (res.stderr or "").strip()
    return out or _UNKNOWN


def _pip_show_version(pkg: str) -> str:
    """Return ``Version: X`` for ``pkg``, or _UNKNOWN if pip can't find it."""
    pip = shutil.which("pip") or shutil.which("pip3")
    if not pip:
        # Fall back to running python -m pip
        cmd = [sys.executable, "-m", "pip", "show", pkg]
    else:
        cmd = [pip, "show", pkg]
    out = _safe_run(cmd)
    if out == _UNKNOWN:
        return _UNKNOWN
    for line in out.splitlines():
        if line.lower().startswith("version:"):
            return line.split(":", 1)[1].strip()
    return _UNKNOWN


def _git_rev(repo: Path) -> str:
    git = shutil.which("git")
    if not git or not repo.exists():
        return _UNKNOWN
    out = _safe_run([git, "-C", str(repo), "rev-parse", "HEAD"])
    return out


def _vllm_reachable(url: str | None) -> dict[str, str]:
    """Best-effort probe of a vLLM/LiteLLM engine's ``/v1/models`` or version.

    Done with ``urllib`` so we don't drag in ``requests``. Times out fast.
    """
    if not url:
        return {"reachable": "no_url"}
    try:
        import urllib.request  # noqa: WPS433 (deliberately local)
    except Exception as exc:  # pragma: no cover - urllib is stdlib
        return {"reachable": "error", "error": repr(exc)}
    for path in ("/version", "/v1/models"):
        full = url.rstrip("/") + path
        try:
            with urllib.request.urlopen(full, timeout=2.0) as resp:  # nosec B310
                body = resp.read(2048).decode("utf-8", errors="replace")
                return {"reachable": "yes", "endpoint": full, "body": body.strip()}
        except Exception:
            continue
    return {"reachable": "no"}


def collect_versions(
    repo: Path,
    *,
    model_env: str | None = None,
    engine_url_env: str | None = None,
) -> dict[str, Any]:
    """Return a JSON-serialisable versions/environment fingerprint dict.

    Parameters
    ----------
    repo
        Path to the repo whose ``git rev-parse HEAD`` we record.
    model_env
        Explicit MODEL string. If None, falls back to ``$ANTHROPIC_MODEL``
        then ``$MODEL`` then the runner default ``qwen36-35b-a3b``.
    engine_url_env
        Explicit vLLM/LiteLLM URL to probe. If None, falls back to
        ``$CLEW_ENGINE_URL`` then ``$ANTHROPIC_BASE_URL``.
    """
    model = (
        model_env
        or os.environ.get("ANTHROPIC_MODEL")
        or os.environ.get("MODEL")
        or "qwen36-35b-a3b"
    )
    engine_url = (
        engine_url_env
        or os.environ.get("CLEW_ENGINE_URL")
        or os.environ.get("ANTHROPIC_BASE_URL")
    )

    info: dict[str, Any] = {
        "model": model,
        "engine_url": engine_url or _UNKNOWN,
        "python": {
            "executable": sys.executable,
            "version": sys.version.split()[0],
            "implementation": platform.python_implementation(),
        },
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "claude_cli": _safe_run(["claude", "--version"]),
        "git": {
            "repo": str(repo),
            "rev": _git_rev(repo),
        },
        "packages": {
            "scitex": _pip_show_version("scitex"),
            "scitex_clew": _pip_show_version("scitex-clew"),
            "scitex-writer": _pip_show_version("scitex-writer"),
        },
        "engine_probe": _vllm_reachable(engine_url),
    }
    return info


def write_versions_json(out_path: Path, **kwargs: Any) -> dict[str, Any]:
    """Collect + write ``versions.json``. Returns the dict written."""
    repo = kwargs.pop("repo")
    info = collect_versions(repo, **kwargs)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(info, indent=2, default=str))
    return info
