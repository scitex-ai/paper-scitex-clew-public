"""In-container half of the manipulation check (runs under the agent venv).

Reads the run's Clew store (SCITEX_STORE_DSN; the host points it at a CLONE
of the run database, and /work/project at a COPY of the workdir, so the
evidence itself is never mutated) and prints one JSON object:

* claims registered (id, type, value, source_file) and runs recorded;
* ``clew verify --strict --json``: exit code + parsed output.

Clew stores absolute paths, which is why this half must run with the
workdir at the same in-container path the agent used (/work/project).
"""

import json
import subprocess
import sys


def _claims():
    import scitex_clew as clew

    return [
        {
            "claim_id": c.claim_id,
            "claim_type": c.claim_type,
            "claim_value": c.claim_value,
            "file_path": c.file_path,
            "source_file": c.source_file,
            "source_session": c.source_session,
            "status": c.status,
        }
        for c in clew.list_claims(limit=100000, include_superseded=True)
    ]


def _runs():
    import scitex_clew as clew

    return [
        r if isinstance(r, dict) else getattr(r, "__dict__", str(r))
        for r in clew.list_runs(limit=100000)
    ]


def _verify_strict():
    proc = subprocess.run(
        ["clew", "verify", "--strict", "--json"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    try:
        # CLI stdout, not a data file:
        parsed = json.loads(proc.stdout)  # stx-allow: STX-IO006
    except ValueError:
        parsed = None
    return {
        "exit_code": proc.returncode,
        "json": parsed,
        "stdout_tail": proc.stdout[-4000:] if parsed is None else None,
        "stderr_tail": proc.stderr[-2000:],
    }


def main():
    out = {"python": sys.executable}
    for key, fn in (
        ("claims", _claims),
        ("runs", _runs),
        ("verify_strict", _verify_strict),
    ):
        try:
            out[key] = fn()
        except Exception as exc:  # stx-allow: fallback (reason: each section reports its own failure; the host records it, never silently passes it)
            out[key + "_error"] = f"{type(exc).__name__}: {exc}"
    text = json.dumps(out, indent=1, default=str)  # stx-allow: STX-IO006
    print(text)


if __name__ == "__main__":
    main()
