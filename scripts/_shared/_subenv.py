"""Explicit-allowlist environments for child processes.

Lesson 2026-11-18: a child process must never receive the launching
process' whole environment (``env=os.environ``, ``os.environ.copy()``,
``{**os.environ, ...}``, or a scrubbed copy of it). The operator's shell holds
bot tokens, fleet DSNs and APPTAINER_* binds; a child that inherits them can
leak them into a log or a container, and a scrub list can only remove the
names someone thought of. Every child therefore gets an environment built
from NAMED variables only:

    child_env()                                  # BASE_NAMES only
    child_env("SCITEX_STORE_DSN")                # + named pass-through vars
    child_env(extra={"PYTHONPATH": str(repo)})   # + explicit values
    child_env("VIRTUAL_ENV", extra={"LANG": None})  # None removes a name

Unknown variables are never copied. Values are never printed or logged by
this module; ``tests/test_subprocess_env_allowlist.py`` statically rejects
the copy-the-environment patterns in paper code.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping

#: Passed to every child when set in the parent: what a POSIX tool needs to
#: find executables, a home directory, its identity, a locale and a temp dir.
BASE_NAMES: tuple[str, ...] = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
)

#: Read by apptainer itself on the host (scratch/cache locations). Never
#: APPTAINER_BIND / APPTAINERENV_*: those would reach into the container.
APPTAINER_NAMES: tuple[str, ...] = (
    "APPTAINER_TMPDIR",
    "APPTAINER_CACHEDIR",
    "XDG_RUNTIME_DIR",
)


def _check_names(names: Iterable[str]) -> tuple[str, ...]:
    out = tuple(names)
    for n in out:
        if not isinstance(n, str) or not n or "=" in n or "*" in n:
            raise ValueError(f"not an environment variable name: {n!r}")
    return out


def child_env(
    *names: str,
    extra: Mapping[str, object] | None = None,
    base: Iterable[str] = BASE_NAMES,
    source: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """A child-process environment from an explicit allowlist.

    ``base`` + ``names`` are copied from ``source`` (default: this process'
    environment) when present there; ``extra`` then assigns explicit values
    (``None`` removes the name). Nothing else is ever copied.
    """
    src = os.environ if source is None else source
    env = {k: src[k] for k in _check_names((*base, *names)) if k in src}
    for k, v in (extra or {}).items():
        _check_names((k,))
        if v is None:
            env.pop(k, None)
        else:
            env[k] = os.fspath(v) if isinstance(v, os.PathLike) else str(v)
    return env
