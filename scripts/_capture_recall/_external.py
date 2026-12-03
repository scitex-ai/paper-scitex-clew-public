"""Which reads OUTSIDE the project root belong in the E1 truth set.

Since scitex-clew 0.24.0 a session records a regular data file read outside
the project root as an *external input* (scitex-clew skill
``16_unconscious-capture``, "External inputs (the capture boundary)"). The
truth set must hold those reads too, or every correct external record scores
as a false positive. Which outside reads count follows the boundary clew
DOCUMENTS, re-implemented here from that text (clew's code is deliberately
not imported, so the instrument stays an independent check of it):

Never an external input
    * the interpreter: the prefix of every Python the trace executed (and of
      the instrument's own ``sys.prefix`` / ``base_prefix``);
    * ``site-packages`` / ``dist-packages``, ``__pycache__``, ``*.py`` /
      ``*.pyc``;
    * directories of imported packages (editable installs, package data): a
      directory whose ``__init__`` (``.py`` or cached ``.pyc``) the trace read;
    * system trees ``/proc /sys /dev /etc /usr /lib* /bin /sbin /boot /run
      /var /snap /nix /opt`` and macOS ``/System /Library /private``;
    * the temp dir, ``$SCITEX_DIR`` (``~/.scitex``);
    * hidden dot-paths (``~/.cache``, ``~/.config``, ...), except a dot-dir
      that is an ancestor of the project root;
    * directories and other non-regular files.
Overrides
    ``SCITEX_CLEW_EXTERNAL_INCLUDE`` (``:``-separated prefixes) lifts the
    built-in exclusions above for paths under it; ``SCITEX_CLEW_EXTERNAL_
    EXCLUDE`` always wins; ``SCITEX_CLEW_EXTERNAL_CAPTURE=0`` means no
    external inputs at all. Writes outside the root are never outputs.

A path that no longer exists when the truth set is built is NOT excluded as
"non-regular": the kernel let the traced process open it for reading, and a
scorer often runs where the external tree is not mounted.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ._pathmap import _within

SYSTEM_ROOTS: tuple[str, ...] = (
    "/proc", "/sys", "/dev", "/etc", "/usr", "/bin", "/sbin", "/boot", "/run",
    "/var", "/snap", "/nix", "/opt", "/System", "/Library", "/private",
)  # fmt: skip
#: ``/lib``, ``/lib64``, ``/libx32``, ... (the ``/lib*`` of the documented list)
_LIB_ROOT = re.compile(r"^/lib[^/]*(/|$)")
_PKG_TREES = ("site-packages", "dist-packages", "__pycache__")
_INIT = re.compile(r"^(.*?)/(?:__pycache__/)?__init__(?:\.[^/]*)?\.pyc?$")
_PYTHON_EXE = re.compile(r"^(python|pypy)[\d.]*$")


def _prefixes(value: str | None) -> tuple[str, ...]:
    """``a:b:~/c`` -> normalised absolute prefixes (empty entries dropped)."""
    out = []
    for part in (value or "").split(os.pathsep):
        part = part.strip()
        if part:
            out.append(os.path.normpath(os.path.expanduser(part)))
    return tuple(out)


def _env_false(value: str | None) -> bool:
    return (value or "").strip().lower() in ("0", "false", "no", "off")


@dataclass(frozen=True)
class ExternalPolicy:
    """The documented external-input boundary, made concrete for one trace."""

    enabled: bool = True
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    interpreter_prefixes: frozenset[str] = frozenset()
    package_dirs: frozenset[str] = frozenset()
    temp_dirs: tuple[str, ...] = ()
    scitex_dir: str | None = None

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        interpreter_prefixes: Iterable[str] = (),
        package_dirs: Iterable[str] = (),
    ) -> ExternalPolicy:
        env = os.environ if environ is None else environ
        prefixes = {sys.prefix, sys.base_prefix, *interpreter_prefixes}
        temp = {"/tmp", "/var/tmp", "/usr/tmp", tempfile.gettempdir()}
        temp |= {env[k] for k in ("TMPDIR", "TEMP", "TMP") if env.get(k)}
        scitex_dir = env.get("SCITEX_DIR") or os.path.expanduser("~/.scitex")
        return cls(
            enabled=not _env_false(env.get("SCITEX_CLEW_EXTERNAL_CAPTURE")),
            include=_prefixes(env.get("SCITEX_CLEW_EXTERNAL_INCLUDE")),
            exclude=_prefixes(env.get("SCITEX_CLEW_EXTERNAL_EXCLUDE")),
            interpreter_prefixes=frozenset(os.path.normpath(p) for p in prefixes),
            package_dirs=frozenset(os.path.normpath(p) for p in package_dirs),
            temp_dirs=tuple(sorted(os.path.normpath(p) for p in temp)),
            scitex_dir=os.path.normpath(scitex_dir),
        )

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "include": list(self.include),
            "exclude": list(self.exclude),
            "interpreter_prefixes": sorted(self.interpreter_prefixes),
            "package_dirs": sorted(self.package_dirs),
            "temp_dirs": list(self.temp_dirs),
            "scitex_dir": self.scitex_dir,
        }


def interpreter_prefix(exe: str) -> str | None:
    """``<prefix>/bin/python3.12`` -> ``<prefix>``; None for a non-Python exe."""
    if not _PYTHON_EXE.match(os.path.basename(exe)):
        return None
    return os.path.dirname(os.path.dirname(os.path.normpath(exe))) or None


def package_dir(path: str) -> str | None:
    """The package directory an ``__init__`` read reveals, else None."""
    m = _INIT.match(path)
    return m.group(1) if m else None


def _hidden(path: str, root: str) -> bool:
    """A dot-component not lying on the project root's own path."""
    parts = path.split("/")
    for i, part in enumerate(parts):
        if part.startswith(".") and part not in (".", ".."):
            if not _within(root, "/".join(parts[: i + 1])):
                return True
    return False


def _builtin_exclusion(path: str, root: str, pol: ExternalPolicy) -> str | None:
    # system trees first: the most specific name for e.g. /usr/lib/python3*
    for sysroot in SYSTEM_ROOTS:
        if _within(path, sysroot):
            return f"system:{sysroot}"
    if _LIB_ROOT.match(path):
        return "system:/lib*"
    for p in sorted(pol.interpreter_prefixes):
        if p not in ("", "/") and _within(path, p) and not _within(root, p):
            return f"interpreter:{p}"
    parts = path.split("/")
    for tree in _PKG_TREES:
        if tree in parts:
            return f"package-tree:{tree}"
    if path.endswith((".py", ".pyc")):
        return "python-code"
    for d in sorted(pol.package_dirs):
        if _within(path, d) and not _within(root, d):
            return f"imported-package:{d}"
    for t in pol.temp_dirs:
        if _within(path, t):
            return f"temp-dir:{t}"
    if pol.scitex_dir and _within(path, pol.scitex_dir):
        return f"scitex-dir:{pol.scitex_dir}"
    if _hidden(path, root):
        return "hidden-path"
    return None


def external_exclusion(path: str, root: str, pol: ExternalPolicy) -> str | None:
    """Why the outside-root read ``path`` is NOT an external input, or None.

    ``path`` and ``root`` are canonical absolute paths with ``path`` outside
    ``root``. Returned reasons are prefixed ``external-`` for the report.
    """
    if not pol.enabled:
        return "external-capture-disabled"
    for p in pol.exclude:
        if _within(path, p):
            return f"external-exclude:{p}"
    if os.path.lexists(path) and not os.path.isfile(path):
        return "external-non-regular"
    if any(_within(path, p) for p in pol.include):
        return None
    why = _builtin_exclusion(path, root, pol)
    return f"external-{why}" if why else None
