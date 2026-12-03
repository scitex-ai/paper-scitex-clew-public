"""Small file helpers for the runner (infrastructure, not research I/O).

The runner's own bookkeeping (result.json, env_assert.json, manifests) must
NOT go through stx.io: that would register the runner's files into a Clew
store and contaminate the very provenance the experiment measures. All JSON
/YAML touches are funnelled through here so the exemption lives in one place.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import yaml

#: Directories never part of a workdir manifest.
MANIFEST_SKIP_DIRS = {".git", "__pycache__"}


def read_json(path: str | Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)  # stx-allow: STX-IO006


def write_json(path: str | Path, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    kw = {"indent": 1, "sort_keys": True, "default": str}
    text = json.dumps(obj, **kw)  # stx-allow: STX-IO006
    path.write_text(text + "\n", encoding="utf-8")
    return path


def read_yaml(path: str | Path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)  # stx-allow: STX-IO010


def dump_yaml(obj) -> str:
    return yaml.safe_dump(obj, sort_keys=False)  # stx-allow: STX-IO010


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(root: str | Path) -> dict[str, str]:
    """{relative path: sha256} for every regular file under ``root``.

    Symlinks are recorded as ``symlink:<target>`` (stx.io's symlink_from_cwd
    creates them and their target is the information).
    """
    root = Path(root)
    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in MANIFEST_SKIP_DIRS)
        for name in sorted(filenames):
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                out[rel] = "symlink:" + os.readlink(p)
            elif p.is_file():
                out[rel] = sha256_file(p)
    return out


def manifest_diff(
    before: dict[str, str], after: dict[str, str]
) -> dict[str, list[str]]:
    return {
        "added": sorted(set(after) - set(before)),
        "deleted": sorted(set(before) - set(after)),
        "modified": sorted(
            k for k in set(before) & set(after) if before[k] != after[k]
        ),
    }
