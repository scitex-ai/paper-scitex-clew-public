#!/usr/bin/env python3
"""Stage a capsule into a leak-stripped copy under a tmp/sandbox dir.

CORE-Bench capsules ship with pre-computed eval-pipeline outputs
inside the tarball — ``results/`` at the capsule root and
``code/{dump,cache,_internal}/{log_evaluate.txt,log_predict.txt,
_evaluate*,_predict*}`` siblings. These files ARE THE ANSWERS the
agent is supposed to derive by running the code (CORE-Bench paper,
2409.11363v1, §"Each task requires an agent to … run the code …
search through all outputs to answer"). Binding the canonical
capsule directly at ``/input`` lets the agent read those answer
files instead of running anything; jobid 26002134 (capsule-0220918,
2026-06-11) self-admitted exactly this in the submission.notes:
"Answers were extracted from /input/code/dump/log_evaluate.txt …".

The fix lead (lead-learnings/14, 2026-06-11) is staging:

  1. NEVER mutate ``data/cohort_<x>/src/capsules_extracted/<id>/`` —
     that is the canonical scoring ground-truth.
  2. ``rsync`` the canonical capsule into a stripped staging dir
     with ``--exclude``/``--delete-excluded`` for the leak files.
  3. Bind the STAGING dir at ``/input``, not the canonical.

This script does step 2. It owns the leak-exclude set as the SSoT
(mirrored from `_capsule_structure._CODE_COPY_*` so future updates
to the validator's leak list propagate naturally — we re-import the
constants here rather than hand-duplicate them).

CLI:

    python stage_capsule.py \\
        --cohort A \\
        --capsule-id capsule-0220918 \\
        --stage-root /tmp/clew-stage

Prints the absolute path to the stripped staged capsule on success.
Exits non-zero on any rsync/permission/missing-canonical error.

Idempotent: ``rsync --delete-excluded`` ensures a re-run produces a
byte-identical stripped tree (excluded files are removed from any
stale staging dir from a prior version of the exclude list).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

# Mirror the validator's leak-pattern SSoT. Use the same constants so
# the exclude list cannot drift if the validator gains a new name.
_SPEC_DIR = Path(__file__).resolve().parent.parent / "spec"
if str(_SPEC_DIR) not in sys.path:
    sys.path.insert(0, str(_SPEC_DIR))

# Repo-root anchor SSoT. NEVER count parent directories -- see
# scripts/_shared/_paths.py for the rule and the incident behind it.
_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from _shared._paths import project_root as _project_root  # noqa: E402

# Importable; falls back to a frozen mirror if the validator is
# unimportable in the staging-only minimal env.
try:
    from _capsule_structure import (
        _CODE_COPY_DIRS,
        _CODE_COPY_NAMES,
        _CODE_COPY_PREFIXES,
    )
except Exception:  # pragma: no cover — defensive fallback
    _CODE_COPY_NAMES = ("log_evaluate.txt", "log_predict.txt")
    _CODE_COPY_PREFIXES = ("_evaluate", "_predict")
    _CODE_COPY_DIRS = ("dump", "cache", "_internal")


# capsule_root_rel per cohort — read from spec/_config as the SSoT so
# a switch (e.g. cohort A moving from the legacy
# ``data/cohort_a_corebench/src/capsules_extracted`` to the modern
# ``.scitex/dataset/ai-for-science/corebench/for_solver`` tree,
# 2026-07-01 operator directive) propagates here automatically without
# a parallel edit in the launcher. ``_SPEC_DIR`` was already put on
# ``sys.path`` above for ``_capsule_structure`` — reuse it for _config.
try:
    from _config import get_cohort as _get_cohort  # type: ignore[import-not-found]
except Exception:  # pragma: no cover — defensive fallback for OOB use
    _get_cohort = None  # type: ignore[assignment]


def _build_rsync_excludes() -> list[str]:
    """Build the ``--exclude`` arg list for rsync.

    Patterns are relative to the rsync ``SRC`` root (the canonical
    capsule dir). rsync globs work in shell-style on each path
    component, anchored at the SRC root when the pattern starts
    with ``/``.
    """
    excludes: list[str] = []
    # 1. Top-level ``results/`` — the standard CORE-Bench reference
    #    outputs directory. Strip the whole subtree.
    excludes.extend(["--exclude=/results/", "--exclude=/results"])
    # 2. ``code/{dump,cache,_internal}/<leak-name>`` — explicit
    #    filename hits.
    for sub in _CODE_COPY_DIRS:
        for name in _CODE_COPY_NAMES:
            excludes.append(f"--exclude=/code/{sub}/{name}")
        # Wildcard for the _evaluate*/_predict* prefixes.
        for pref in _CODE_COPY_PREFIXES:
            excludes.append(f"--exclude=/code/{sub}/{pref}*")
    return excludes


def _resolve_canonical(repo_root: Path, cohort: str, capsule_id: str) -> Path:
    if _get_cohort is None:
        raise SystemExit(
            "stage_capsule: could not import spec/_config.get_cohort; "
            "run from the repo tree with scripts/cohorts/_shared/spec on sys.path."
        )
    try:
        info = _get_cohort(cohort)
    except ValueError as exc:
        raise SystemExit(f"stage_capsule: {exc}") from None
    p = repo_root / info.capsule_root_rel / capsule_id
    if not p.is_dir():
        raise SystemExit(
            f"stage_capsule: canonical capsule not found at {p}. "
            f"Run scripts/cohorts/{cohort.lower()}_*/dataset/extract.sh first."
        )
    return p


def stage(
    repo_root: Path,
    cohort: str,
    capsule_id: str,
    stage_root: Path,
    use_rsync: bool | None = None,
) -> Path:
    """Materialise the stripped staging dir; return its absolute path.

    The staged path is ``<stage_root>/<cohort>/<capsule_id>``. We
    nest under cohort so concurrent stages of A/B/C don't collide.

    ``use_rsync`` controls the staging backend:

    - ``None`` (default): auto-detect — use ``rsync`` if it is on
      ``$PATH``, else fall through to the pure-Python ``shutil``
      walk. Production callers leave this unset.
    - ``True``: insist on ``rsync``; raises ``SystemExit`` if it is
      not installed.
    - ``False``: force the Python walk. Used by the test suite to
      drive the fallback branch deterministically without monkey-
      patching, and by callers running inside minimal SIFs where
      ``rsync`` is intentionally not provided.
    """
    src = _resolve_canonical(repo_root, cohort, capsule_id)
    dst = stage_root / cohort.upper() / capsule_id
    dst.mkdir(parents=True, exist_ok=True)

    if use_rsync is None:
        use_rsync = shutil.which("rsync") is not None
    if use_rsync:
        cmd = [
            "rsync",
            "-a",
            "--delete",
            "--delete-excluded",
            *_build_rsync_excludes(),
            f"{src}/",
            f"{dst}/",
        ]
        try:
            rc = subprocess.run(cmd, check=False)
        except FileNotFoundError as exc:
            # ``use_rsync=True`` on a host where rsync is not on
            # ``$PATH``: surface a SystemExit at the same call site
            # as a non-zero rc so callers don't have to discriminate
            # the two failure modes.
            raise SystemExit(
                f"stage_capsule: rsync executable not found: {exc}"
            ) from exc
        if rc.returncode != 0:
            raise SystemExit(
                f"stage_capsule: rsync exited {rc.returncode}; cmd={cmd}"
            )
    else:
        _python_fallback_copy(src, dst)

    # Belt-and-suspenders: assert no leak file survived. This is a
    # defence-in-depth check, not a substitute for the validator at
    # spec-emit time — but catches an rsync exclude typo immediately
    # rather than 4 minutes into a SLURM array task.
    _assert_no_leak(dst)
    return dst


def _python_fallback_copy(src: Path, dst: Path) -> None:
    """Pure-Python staging path for envs without rsync.

    Walks ``src``, mirrors files to ``dst``, skipping the leak set.
    Wipes ``dst`` first to mirror rsync's ``--delete --delete-excluded``
    semantics (idempotent re-stage).
    """
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src):
        rel_root = Path(root).relative_to(src)
        # Skip the top-level results/ subtree entirely.
        if rel_root.parts and rel_root.parts[0] == "results":
            dirs[:] = []
            continue
        # Mirror dir.
        (dst / rel_root).mkdir(parents=True, exist_ok=True)
        for f in files:
            if _is_leak(rel_root, f):
                continue
            shutil.copy2(Path(root) / f, dst / rel_root / f)


def _is_leak(rel_dir: Path, fname: str) -> bool:
    """Match the validator's leak-detection rules for a single file."""
    parts = rel_dir.parts
    if len(parts) >= 2 and parts[0] == "code" and parts[1] in _CODE_COPY_DIRS:
        if fname in _CODE_COPY_NAMES:
            return True
        for pref in _CODE_COPY_PREFIXES:
            if fname.startswith(pref):
                return True
    return False


def _assert_no_leak(staged: Path) -> None:
    """Refuse to return a staged dir that still contains a leak file."""
    if (staged / "results").exists():
        raise SystemExit(
            f"stage_capsule: BUG — staged {staged} still contains results/. "
            f"Check the rsync exclude list."
        )
    for sub in _CODE_COPY_DIRS:
        d = staged / "code" / sub
        if not d.is_dir():
            continue
        for child in d.iterdir():
            if not child.is_file():
                continue
            if child.name in _CODE_COPY_NAMES:
                raise SystemExit(
                    f"stage_capsule: BUG — staged {child} survived the strip."
                )
            for pref in _CODE_COPY_PREFIXES:
                if child.name.startswith(pref):
                    raise SystemExit(
                        f"stage_capsule: BUG — staged {child} (prefix={pref}) survived the strip."
                    )


def _default_repo_root() -> Path:
    # Marker search, NEVER a parent count (was `parents[4]`, a fact about
    # this file's depth rather than about the project).
    # See scripts/_shared/_paths.py.
    return _project_root(__file__)


def _default_stage_root() -> Path:
    # Honour the cohort runtime's per-task root if exported (each
    # array task gets its own writable space under
    # ${CLEW_PUNIM_ROOT}/stage by convention), else fall back to
    # /tmp/clew-stage for ad-hoc / local invocations.
    runtime = os.environ.get("CLEW_PUNIM_ROOT")
    if runtime:
        return Path(runtime) / "stage"
    return Path("/tmp/clew-stage")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=(
            "Stage a capsule into a leak-stripped tmp copy. "
            "Prints the absolute path of the staged dir on success."
        ),
    )
    p.add_argument("--cohort", required=True, help="A | B | C")
    p.add_argument("--capsule-id", required=True, help="e.g. capsule-0220918")
    p.add_argument(
        "--repo-root",
        type=Path,
        default=_default_repo_root(),
        help=(
            "paper-scitex-clew repo root. Defaults to the script's own "
            "4-parents-up path (works from worktrees + the live checkout)."
        ),
    )
    p.add_argument(
        "--stage-root",
        type=Path,
        default=None,
        help=(
            "Parent dir for the staged copy. Defaults to "
            "${CLEW_PUNIM_ROOT}/stage if set, else /tmp/clew-stage."
        ),
    )
    args = p.parse_args(argv)

    stage_root = args.stage_root if args.stage_root else _default_stage_root()
    staged = stage(
        repo_root=args.repo_root,
        cohort=args.cohort,
        capsule_id=args.capsule_id,
        stage_root=stage_root,
    )
    # Stdout = the staged path. Stderr left for any rsync chatter so
    # callers can capture the path cleanly.
    print(staged)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
