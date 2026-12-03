"""What Clew recorded for a run: {unit: {(path, role)}} read from the store.

Read-only by construction: it only calls ``list_runs`` and ``run`` (hash
comparison, no writes), and it pins Clew's project scope explicitly through
``SCITEX_CLEW_PROJECT`` taken from the project's existing id file — so a
query can never mint a new scope inside the measured project.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterable, Iterator
from pathlib import Path

from ._pathmap import PathMap, map_path
from ._strace import ROOT_UNIT, Units

PathLike = str | Path


def project_scope(cwd: PathLike) -> str | None:
    """Clew project id for the project containing ``cwd``, or None.

    Mirrors ``scitex_clew._db._paths._find_project_root`` (walk up to the
    first directory holding ``.git`` or ``pyproject.toml``, else ``cwd``)
    and reads ``<root>/.scitex/clew/project-id`` without creating it.
    """
    if os.environ.get("SCITEX_CLEW_PROJECT"):
        return os.environ["SCITEX_CLEW_PROJECT"]
    here = Path(cwd).resolve()
    root = here
    for parent in [here, *here.parents]:
        if (parent / ".git").exists() or (parent / "pyproject.toml").exists():
            root = parent
            break
    id_file = root / ".scitex" / "clew" / "project-id"
    if not id_file.is_file():
        return None
    return id_file.read_text().strip() or None


@contextlib.contextmanager
def _clew_env(dsn: str | None, scope: str) -> Iterator[object]:
    """Point scitex_clew at ``dsn`` and ``scope`` for the duration."""
    import scitex_clew as clew

    wanted: dict[str, str | None] = {"SCITEX_CLEW_PROJECT": scope}
    if dsn is not None:
        wanted["SCITEX_STORE_DSN"] = dsn
    saved = {k: os.environ.get(k) for k in wanted}
    try:
        os.environ.update({k: v for k, v in wanted.items() if v is not None})
        clew.reset_db()
        yield clew
    finally:
        clew.reset_db()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def list_session_ids(dsn: str | None, cwd: PathLike) -> set[str]:
    """All session ids Clew holds for the project containing ``cwd``."""
    scope = project_scope(cwd)
    if scope is None:
        return set()
    with _clew_env(dsn, scope) as clew:
        return {r["session_id"] for r in clew.list_runs(limit=10**9)}


def _canon(path: str, base: Path, path_map: PathMap | None = None) -> str:
    return os.path.realpath(map_path(os.path.join(str(base), path), path_map))


def clew_records(
    session_ids: Iterable[str] | None = None,
    script: PathLike | None = None,
    dsn: str | None = None,
    cwd: PathLike = ".",
    path_map: PathMap | None = None,
) -> Units:
    """Return what Clew recorded, keyed by canonical script path.

    Parameters
    ----------
    session_ids : sessions to read; default every session of the project.
    script : keep only sessions whose ``script_path`` is this file.
    dsn : store DSN (``SCITEX_STORE_DSN``); default the environment's store.
    cwd : a directory inside the measured project (scope resolution and
        base for relative recorded paths).
    path_map : recorded-side -> host prefix pairs
        (:func:`._pathmap.parse_path_map`), for a store written inside a
        container whose project mount differs from the host snapshot.
    """
    base = Path(cwd).resolve()
    scope = project_scope(base)
    if scope is None:
        return {}
    want = os.path.realpath(str(script)) if script is not None else None
    out: Units = {}
    with _clew_env(dsn, scope) as clew:
        ids: list[str]
        if session_ids is None:
            ids = [r["session_id"] for r in clew.list_runs(limit=10**9)]
        else:
            ids = list(session_ids)
        for sid in ids:
            rv = clew.run(sid)
            # a `python -c` session has no script file: the trace attributes
            # its accesses to no project script, so score it under that unit
            unit = _canon(rv.script_path, base, path_map) if rv.script_path else ROOT_UNIT  # fmt: skip
            if want is not None and unit != want:
                continue
            items = out.setdefault(unit, set())
            for f in rv.files:
                # symlink checks (clew >= 0.24.3) are not file records
                if getattr(f, "link", False):
                    continue
                items.add((_canon(f.path, base, path_map), f.role))
    return out
