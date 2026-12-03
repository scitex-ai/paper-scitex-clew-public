"""Map paths recorded elsewhere (e.g. inside a container) onto the host.

A containerised run sees the project at a mount point (``/work/project``)
while its snapshot lives on the host at another directory. Both the strace
log and the Clew store hold the in-container paths, so both sides of the
comparison read them through the same map before canonicalisation.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

PathMap = Sequence[tuple[str, str]]  # (recorded-side prefix, host-side prefix)


def _within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def parse_path_map(specs: Iterable[str]) -> list[tuple[str, str]]:
    """``["/work/project=/host/proj", ...]`` -> prefix pairs, longest first.

    The left side is an absolute prefix as recorded; the right side is the
    host directory it corresponds to (resolved now, so it must be given
    relative to the current directory if not absolute).
    """
    pairs = []
    for spec in specs:
        src, sep, dst = spec.partition("=")
        if not sep or not src.startswith("/") or not dst:
            raise ValueError(f"path map must be ABS_PREFIX=HOST_PREFIX, got {spec!r}")
        pairs.append((src.rstrip("/") or "/", str(Path(dst).resolve())))
    return sorted(pairs, key=lambda p: len(p[0]), reverse=True)


def map_path(path: str, path_map: PathMap | None) -> str:
    """Rewrite ``path`` by the longest recorded-side prefix that owns it.

    Matching is per path component (``/work/project`` does not own
    ``/work/projectX``); paths under no prefix are returned unchanged.
    """
    for src, dst in path_map or ():
        if _within(path, src):
            return dst + path[len(src.rstrip("/")) :]
    return path
