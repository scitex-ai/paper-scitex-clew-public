"""Host-side measurements of one unit: files written (classified) and store growth.

Files are compared before/after the unit over the unit's project, home and
``/tmp``. A file is *written* when it is new or its size or mtime changed.
Each written file falls in one class:

* ``rundir``      — a scitex-session run directory, ``<script>_out/{RUNNING,
                    FINISHED_*}/<session>/...`` (logs, CONFIG copies): recording;
* ``clew_project``— ``<project>/.scitex/...`` (Clew's project runtime): recording;
* ``home_scitex`` — ``~/.scitex/...`` (SciTeX logs/state): recording;
* ``outputs``     — every other project file: the scripts' own results;
* ``home_other`` / ``tmp`` — caches and temporaries, reported, not recording.

Symlinks count as files of 0 bytes. The store is the unit's own private
PostgreSQL database: rows of every user table and their total relation size.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from scripts._runner import _store

_RUN_DIR = re.compile(r"^(RUNNING|FINISHED_[A-Z_]+)$")
RECORDING = ("rundir", "clew_project", "home_scitex")


def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    """``rel path -> (bytes, mtime_ns)`` of every file and symlink under ``root``."""
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for name in files + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, name)
            st = os.lstat(p)
            size = 0 if os.path.islink(p) else st.st_size
            out[os.path.relpath(p, root)] = (size, st.st_mtime_ns)
    return out


def classify(area: str, rel: str) -> str:
    parts = Path(rel).parts
    if area == "workdir":
        for i, part in enumerate(parts[:-1]):
            if _RUN_DIR.match(part) and i > 0 and parts[i - 1].endswith("_out"):
                return "rundir"
        return "clew_project" if parts and parts[0] == ".scitex" else "outputs"
    if area == "home":
        return "home_scitex" if parts and parts[0] == ".scitex" else "home_other"
    return "tmp"


def written(before: dict, after: dict, area: str) -> dict[str, dict]:
    """Per class: files and bytes written between two snapshots of one area."""
    out: dict[str, dict] = {}
    for rel, (size, mt) in after.items():
        if before.get(rel) == (size, mt):
            continue
        c = out.setdefault(classify(area, rel), {"files": 0, "bytes": 0})
        c["files"] += 1
        c["bytes"] += size
    return out


def merge(*parts: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in parts:
        for k, v in p.items():
            c = out.setdefault(k, {"files": 0, "bytes": 0})
            c["files"] += v["files"]
            c["bytes"] += v["bytes"]
    return out


def _psql(db: str, sql: str) -> str:
    p = subprocess.run(["psql", *_store._pg_args(), "-d", db, "-At", "-v", "ON_ERROR_STOP=1", "-c", sql],
                       capture_output=True, text=True, timeout=300, env=_store_env())  # fmt: skip
    if p.returncode != 0:
        raise RuntimeError(f"psql on {db} failed: {p.stderr[-500:]}")
    return p.stdout


def _store_env() -> dict:
    """psql needs only a PATH (and a HOME for its rc lookup); never the caller's env."""
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": os.environ.get("HOME", "/nonexistent")}  # fmt: skip


def db_stats(db: str) -> dict:
    """Exact rows per user table and the summed total relation size (bytes)."""
    tables = [t for t in _psql(db, "SELECT quote_ident(schemaname)||'.'||quote_ident(tablename) FROM pg_tables "
                                   "WHERE schemaname NOT IN ('pg_catalog','information_schema')").split() if t]  # fmt: skip
    rows: dict[str, int] = {}
    nbytes = 0
    for t in tables:
        q = f"SELECT count(*), pg_total_relation_size('{t}') FROM {t}"
        n, b = _psql(db, q).strip().split("|")
        rows[t] = int(n)
        nbytes += int(b)
    return {"tables": len(tables), "rows": sum(rows.values()), "bytes": nbytes, "rows_by_table": rows}  # fmt: skip
