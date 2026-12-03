"""In-container environment probe (stdlib only; runs under the login-shell python).

Prints one JSON object: which python/clew a login shell resolves, the
installed distribution versions, and the image's /opt/agent-versions.json.
The host side (scripts/_runner/_env.py) compares this against the lock.
"""

import importlib.metadata as md
import json
import os
import shutil
import sys


def _image_versions():
    try:
        # stdlib-only in-container probe; must not touch the store:
        with open("/opt/agent-versions.json") as fh:
            data = json.load(fh)  # stx-allow: STX-IO006
        return data
    except OSError:
        return None


def _imports():
    out = {}
    for mod in ("scitex", "scitex_clew", "scitex_io", "scitex_session"):
        try:
            m = __import__(mod)
            out[mod] = {"ok": True, "file": getattr(m, "__file__", None)}
        except Exception as exc:  # stx-allow: fallback (reason: the probe REPORTS import failures; the host fails the run on them)
            out[mod] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    # The umbrella's submodules are lazy: resolve the attributes a SciTeX
    # script actually uses (a bare `import scitex` succeeds even when
    # `stx.io` cannot load).
    for attr in ("io.load", "io.save", "session.INJECTED"):
        name = "scitex." + attr
        try:
            obj = __import__("scitex")
            for part in attr.split("."):
                obj = getattr(obj, part)
            module = getattr(obj, "__module__", None)
            out[name] = {"ok": True, "module": module}
            # stx.io must BE the scitex_io leaf (whose clew observers record
            # outputs); a stale umbrella-internal copy records nothing.
            if attr.startswith("io.") and not str(module).startswith("scitex_io"):
                out[name] = {"ok": False, "error": f"stx.{attr} is {module}"}
        except Exception as exc:  # stx-allow: fallback (reason: the probe REPORTS failures; the host fails the run on them)
            out[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return out


print(
    json.dumps(  # stx-allow: STX-IO006 (stdlib-only in-container probe; stdout JSON)
        {
            "command_v_python": shutil.which("python"),
            "command_v_clew": shutil.which("clew"),
            "sys_executable": sys.executable,
            "python_version": sys.version.split()[0],
            "path": os.environ.get("PATH", "").split(":"),
            "virtual_env": os.environ.get("VIRTUAL_ENV"),
            "scitex_store_dsn_set": bool(os.environ.get("SCITEX_STORE_DSN")),
            "packages": {
                d.metadata["Name"].lower(): d.version for d in md.distributions()
            },
            "imports": _imports(),
            "image_versions": _image_versions(),
        },
        indent=1,
        sort_keys=True,
    )
)
