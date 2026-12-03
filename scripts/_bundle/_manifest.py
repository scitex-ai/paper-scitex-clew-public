"""Manifest builder for the bundle directory.

Walks the bundle root and emits ``manifest.json`` with an entry per
file: relative path, byte size, sha256. The walk is deterministic
(sorted) so two bundles of the same inputs produce identical manifests
modulo timestamps.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


_CHUNK = 1024 * 1024  # 1 MiB


def sha256_file(path: Path) -> str:
    """Stream-hash a single file. Returns the hex digest."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def iter_files(root: Path, *, exclude: set[str] | None = None) -> list[Path]:
    """Return all regular files under ``root``, sorted, excluding by basename.

    By default the manifest file itself (``manifest.json``) is excluded
    so we don't try to hash a file mid-write.
    """
    exclude = exclude if exclude is not None else {"manifest.json"}
    out: list[Path] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if p.name in exclude:
            continue
        # Don't follow symlinks blindly; the runs root has problem/ ->
        # external symlinks. Bundle layout writes only regular files.
        if p.is_symlink():
            continue
        out.append(p)
    return out


def build_manifest(bundle_root: Path) -> dict[str, Any]:
    """Build a manifest dict for the bundle directory."""
    files = iter_files(bundle_root)
    entries = []
    total = 0
    for f in files:
        try:
            sz = f.stat().st_size
        except OSError:
            sz = -1
        try:
            digest = sha256_file(f)
        except OSError as exc:
            digest = f"error:{exc}"
        rel = str(f.relative_to(bundle_root))
        entries.append({"path": rel, "bytes": sz, "sha256": digest})
        if sz > 0:
            total += sz
    return {
        "bundle_root": str(bundle_root),
        "n_files": len(entries),
        "total_bytes": total,
        "files": entries,
    }


def write_manifest(bundle_root: Path) -> Path:
    """Compute + write ``<bundle_root>/manifest.json``. Returns the path."""
    manifest = build_manifest(bundle_root)
    out = bundle_root / "manifest.json"
    out.write_text(json.dumps(manifest, indent=2))
    return out
