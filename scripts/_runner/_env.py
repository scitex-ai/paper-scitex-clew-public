"""Environment assertion: the agent-side login shell must see exactly the lock."""

from __future__ import annotations

import re
from pathlib import Path

from ._files import sha256_file
from ._layout import AGENT_VENV, LOCK_FILE


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_lock(path: str | Path = LOCK_FILE) -> dict[str, str]:
    """{normalised name: version} from a uv/pip-compile ``name==version`` lock."""
    pins = {}
    for line in Path(path).read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?==([^\s;]+)", line)
        if m:
            pins[norm(m.group(1))] = m.group(3)
    return pins


def assert_env(probe: dict, lock_path: str | Path = LOCK_FILE) -> dict:
    """Compare one in-container probe (probe_env.py output) with the lock."""
    checks = []

    def check(name, ok, expected, actual):
        checks.append(
            {"check": name, "ok": bool(ok), "expected": expected, "actual": actual}
        )

    py = f"{AGENT_VENV}/bin/python"
    check(
        "login-shell python",
        probe.get("command_v_python") == py,
        py,
        probe.get("command_v_python"),
    )
    exe = probe.get("sys_executable") or ""
    check(
        "interpreter in agent venv",
        exe.startswith(AGENT_VENV + "/"),
        AGENT_VENV + "/...",
        exe,
    )
    clew = f"{AGENT_VENV}/bin/clew"
    check(
        "clew CLI",
        probe.get("command_v_clew") == clew,
        clew,
        probe.get("command_v_clew"),
    )

    lock_sha = sha256_file(lock_path)
    image = probe.get("image_versions") or {}
    check(
        "image built from this lock",
        image.get("lock_sha256") == lock_sha,
        lock_sha,
        image.get("lock_sha256"),
    )

    installed = {norm(k): v for k, v in (probe.get("packages") or {}).items()}
    pins = parse_lock(lock_path)
    mismatched = {
        n: {"lock": v, "installed": installed.get(n)}
        for n, v in pins.items()
        if installed.get(n) != v
    }
    check(
        "every lock pin installed",
        not mismatched,
        f"{len(pins)} pins",
        mismatched or "all match",
    )

    bad_imports = {
        m: r for m, r in (probe.get("imports") or {}).items() if not r.get("ok")
    }
    check(
        "scitex imports",
        not bad_imports and probe.get("imports"),
        "all ok",
        bad_imports or "all ok",
    )
    check(
        "SCITEX_STORE_DSN set",
        probe.get("scitex_store_dsn_set"),
        True,
        probe.get("scitex_store_dsn_set"),
    )

    scitex_versions = {
        n: installed.get(n) for n in sorted(installed) if n.startswith("scitex")
    }
    return {
        "pass": all(c["ok"] for c in checks),
        "checks": checks,
        "lock_sha256": lock_sha,
        "scitex_versions": scitex_versions,
        "python_version": probe.get("python_version"),
    }


def drift(pre: dict, post: dict) -> dict:
    """Packages the agent added/removed/changed during the run (e.g. pip install)."""
    a = {norm(k): v for k, v in (pre.get("packages") or {}).items()}
    b = {norm(k): v for k, v in (post.get("packages") or {}).items()}
    return {
        "added": {k: b[k] for k in sorted(set(b) - set(a))},
        "removed": {k: a[k] for k in sorted(set(a) - set(b))},
        "changed": {k: [a[k], b[k]] for k in sorted(set(a) & set(b)) if a[k] != b[k]},
        "login_python_changed": pre.get("command_v_python")
        != post.get("command_v_python"),
    }
