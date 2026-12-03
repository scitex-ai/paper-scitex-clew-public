"""Isolated per-fault COPIES of a built base: own workdir, home, /tmp and store.

A copy is ``OUT/<key>/copies/<copy_id>/{workdir,home,work,plan}`` plus database
``e3c_<root tag>_<key>_<n>`` cloned from the base database (``createdb -T``), so a plant or a
verify in one copy can never touch the base or another copy. The base overlay
(restored packages, if any) is mounted read-only.
"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

from scripts._runner import _store
from scripts._runner._files import read_json

from ._build import base_db, ctr

#: ``createdb -T`` refuses a template another clone is reading: clone serially.
_CLONE_LOCK = threading.Lock()


def make_copy(out_root: Path, key: str, copy_id: str, db: str) -> Path:
    base = out_root / key / "base"
    root = out_root / key / "copies" / copy_id
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    for d in ("workdir", "home", "work"):
        shutil.copytree(base / d, root / d, symlinks=True)
    (root / "plan").mkdir()
    with _CLONE_LOCK:
        _store.drop_db(db)
        _store.create_db(db, template=base_db(out_root, key))
    return root


def overlay_ro(out_root: Path, key: str) -> str:
    return f"{out_root / key / 'base' / 'overlay'}:ro"


def run_inner(image: Path, out_root: Path, key: str, root: Path, db: str, cmd: list[str], name: str) -> dict:  # fmt: skip
    """``_inner.py <cmd...> /plan/<name>.json`` in the copy; its JSON (or an error)."""
    rc = ctr(image, root, ["python", "/e3bin/_inner.py", *cmd, f"/plan/{name}.json"], db,
             root / f"{name}.log", overlay_ro(out_root, key), root / "plan")  # fmt: skip
    path = root / "plan" / f"{name}.json"
    return read_json(path) if path.is_file() else {"error": f"inner {name} rc={rc}"}


def drop_copy(root: Path, db: str, keep: bool) -> None:
    _store.drop_db(db)
    if not keep:
        for d in ("workdir", "home", "work"):
            shutil.rmtree(root / d, ignore_errors=True)
