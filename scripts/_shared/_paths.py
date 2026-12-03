#!/usr/bin/env python3
"""Repository-root anchor — the SSoT for every path this repo writes or reads.

WHY THIS MODULE EXISTS: NEVER COUNT PARENTS
===========================================

Do **not** write ``Path(__file__).resolve().parents[N]``,
``os.path.dirname(os.path.dirname(os.path.abspath(__file__)))``, or any
other expression that derives the project root from *how deep the calling
file happens to sit*. A parent count is not a fact about the project — it
is a fact about one file's current location, and it goes wrong the moment
that file moves, silently.

The incident this module was written for (measured 2026-07-28): eleven
files carried the identical line

    PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

which means "two directory levels up". For ``scripts/register_claims.py``
(depth 1) that lands on the repo root and is correct. For the ten
experiment producers under ``scripts/clew_demos/`` and
``scripts/scitex_packages/`` (depth 2) it lands on ``<repo>/scripts``.
Re-running ``scripts/clew_demos/exp_07_grouper_dedup.py`` therefore wrote
its ``summary.json`` to ``<repo>/scripts/data/exp_07_grouper_dedup/`` —
while printing ``EXP-07 VERDICT: PASS`` and exiting 0. The manuscript's
claims point at ``<repo>/data/...``, so the producers passed loudly while
producing nothing anyone reads. Two of them also read from the wrong
place: ``exp_scholar_citations.py`` looked for the bibliography under
``<repo>/scripts/paper/...`` (absent), and
``exp_meta_self_verification.py`` meta-verified ``<repo>/scripts/data/*``,
i.e. an empty set.

Note that "correct by luck" is the same bug asleep. A count that matches
today's depth is one ``git mv`` away from the failure above, with no test,
no exception and no log line to mark the moment it broke.

WHAT THIS MODULE DOES INSTEAD
=============================

It anchors on a *stable fact about the project*: the repository root is
the directory that carries a root marker. Resolution order:

1. ``$PAPER_SCITEX_CLEW_ROOT`` — this repo's established override
   (``scripts/cohorts/_shared/verify/_paths.py``,
   ``_load_spartan_config.py``, ``launch_cohort.py``). Honoured only when
   it names an existing directory; a non-directory value is reported on
   stderr and skipped, because ``scitex_config``'s ``.env`` autoloader is
   known to hand us the *literal* string ``"$(pwd)"`` (documented at
   ``scripts/cohorts/_shared/launcher/_load_spartan_config.py``).
2. Upward search from ``start`` for ``.git``.
3. Upward search from ``start`` for ``pyproject.toml``, and only if step 2
   found nothing anywhere in the ascent.
4. ``ProjectRootNotFound`` — a raise, never a guess.

The two-pass ordering in 2/3 is deliberate. This repo has **no root
``pyproject.toml``**; the only one in the tree is
``<repo>/.scitex/writer/pyproject.toml``. A single combined pass would
therefore resolve callers under ``.scitex/writer/`` to that subdirectory.
``.git`` is checked with ``.exists()`` and never ``.is_dir()``: in a
``git worktree`` checkout ``.git`` is a *file* containing ``gitdir: ...``.
The ``pyproject.toml`` pass exists for the no-``.git`` case (an exported
tarball or zip), which is a real, previously observed condition here.

There is deliberately no fallback to ``Path.cwd()``. Anchoring on the
caller's working directory trades "wrong because of the file's depth" for
"wrong because of the caller's cwd" — the same class of loud-pass /
wrong-output defect. That is why the public SciTeX resolvers
(``scitex_path.find_git_root``, ``scitex_clew._db._core._find_project_root``)
are not used here: both anchor on ``git.Repo(".")`` / ``Path.cwd()`` and
take no ``start`` argument, and the latter returns ``Path.cwd()`` silently
when it finds no marker at all. A public, start-anchored, fail-loud
``find_project_root`` in ``scitex-path`` would let this module collapse to
a one-line delegation; until then it is local.

USAGE
=====

::

    PROJECT_ROOT = project_root(__file__)          # in a script
    OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_07_grouper_dedup")

Always pass ``__file__``. Passing nothing anchors on *this* module, which
is right for the repo but wrong the day someone vendors a copy elsewhere.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

__all__ = [
    "FALLBACK_MARKER",
    "PRIMARY_MARKER",
    "PROJECT_ROOT_ENV",
    "ProjectRootNotFound",
    "project_root",
]

#: Established repo-wide override, honoured before any filesystem search.
PROJECT_ROOT_ENV = "PAPER_SCITEX_CLEW_ROOT"

#: Checked first, across the whole ascent. ``.exists()``, not ``.is_dir()``:
#: in a linked worktree ``.git`` is a file holding ``gitdir: <path>``.
PRIMARY_MARKER = ".git"

#: Checked only when ``PRIMARY_MARKER`` is absent from the entire ascent
#: (exported tarball / zip with no VCS metadata).
FALLBACK_MARKER = "pyproject.toml"


class ProjectRootNotFound(RuntimeError):
    """No project marker above the start path. Raised, never swallowed."""


def _as_start_dir(start: str | os.PathLike[str] | None) -> Path:
    """Normalise ``start`` to an existing directory to begin the ascent from.

    ``start`` is normally ``__file__``. A path that names a file (or that
    does not exist yet) contributes its parent; a directory contributes
    itself.
    """
    raw = Path(__file__) if start is None else Path(os.fspath(start))
    resolved = raw.resolve()
    return resolved if resolved.is_dir() else resolved.parent


def _ascend_for(start_dir: Path, marker: str) -> Path | None:
    """First directory at or above ``start_dir`` containing ``marker``."""
    for candidate in (start_dir, *start_dir.parents):
        if (candidate / marker).exists():
            return candidate
    return None


def _root_from_env() -> Path | None:
    """The ``$PAPER_SCITEX_CLEW_ROOT`` override, or ``None`` if unusable."""
    raw = os.environ.get(PROJECT_ROOT_ENV)
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.is_dir():
        return candidate.resolve()
    print(
        f"WARNING: ${PROJECT_ROOT_ENV}={raw!r} is not an existing directory; "
        "ignoring it and searching upward for a project marker instead. "
        "(scitex_config's .env autoloader is known to pass through the "
        'literal string "$(pwd)".)',
        file=sys.stderr,
    )
    return None


def project_root(start: str | os.PathLike[str] | None = None) -> Path:
    """Absolute repository root for the file at ``start``.

    Parameters
    ----------
    start
        Normally the caller's ``__file__``. May be a file or a directory.
        Defaults to this module, which is correct for in-repo use but is
        not what a caller should rely on — pass ``__file__`` explicitly.

    Returns
    -------
    Path
        The resolved directory carrying ``.git`` (or, absent any ``.git``
        in the ascent, ``pyproject.toml``).

    Raises
    ------
    ProjectRootNotFound
        When neither marker is found at or above ``start``. The message
        names the start path and every marker that was looked for, so the
        failure is actionable rather than a mystery empty directory.

    Notes
    -----
    Never derives the answer from how deep ``start`` sits. See this
    module's docstring for the incident that rule comes from.
    """
    env_root = _root_from_env()
    if env_root is not None:
        return env_root

    start_dir = _as_start_dir(start)
    for marker in (PRIMARY_MARKER, FALLBACK_MARKER):
        found = _ascend_for(start_dir, marker)
        if found is not None:
            return found

    raise ProjectRootNotFound(
        f"no project root above {start_dir}: searched that directory and "
        f"every parent up to {start_dir.anchor!r} for "
        f"{PRIMARY_MARKER!r} then {FALLBACK_MARKER!r}, and found neither. "
        f"Set ${PROJECT_ROOT_ENV} to the repository root, or run from a "
        f"complete checkout. Do NOT 'fix' this by counting parent "
        f"directories — that is the defect this module exists to remove."
    )


# EOF
