#!/usr/bin/env python3
"""Stage the solver's skills from their INSTALLED packages (no repo copies).

The scitex-arm solver gets five skills under ``$HOME/.claude/skills/``
(SAC deref-copies ``scripts/harness/to_home`` into the container home).
Those skill trees used to be hand-copied into this repo and silently
drifted from their source packages. They are now gitignored and staged
here, at launch time, from whatever version of each package is installed
in the launching interpreter — so the staged skill IS the pinned
package's skill, never a stale snapshot.

Fail loud: a missing package or a package that does not ship the expected
skill directory aborts staging with a non-zero exit. There is no fallback
to an older copy.

``--image SIF`` stages from the agent venv (/opt/venv-agent) INSIDE that
apptainer image instead of the launching interpreter: this script re-runs
itself in the container with the agent venv's python, so the staged skills
are byte-for-byte the ones a solver running that image is given (the
one-shot runner stages the same package directories in-container per run;
scripts/_runner/arms.yaml). Host installs are often older than the image.

Usage:
    python scripts/harness/stage_skills.py [--dest <skills-dir>] [--image <sif>]
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_DEST = Path(__file__).resolve().parent / "to_home" / ".claude" / "skills"

# skill name -> (import name, distribution name, skill dir relative to the
# package root). The scitexification method lives in scitex-dev; each
# companion ships its own skill.
SKILL_SOURCES: dict[str, tuple[str, str, str]] = {
    "scitexification": (
        "scitex_dev",
        "scitex-dev",
        "_skills/scientific/06_scitexification",
    ),
    "scitex-clew": ("scitex_clew", "scitex-clew", "_skills/scitex-clew"),
    "scitex-io": ("scitex_io", "scitex-io", "_skills/scitex-io"),
    "scitex-session": ("scitex_session", "scitex-session", "_skills/scitex-session"),
    "figrecipe": ("figrecipe", "figrecipe", "_skills/figrecipe"),
}


class SkillSourceMissing(RuntimeError):
    """A skill's source package or skill directory is not installed."""


def resolve_skill_source(
    skill: str, sources: dict[str, tuple[str, str, str]] = SKILL_SOURCES
) -> tuple[Path, str]:
    """Return (installed skill dir, package version) for ``skill``.

    Resolves the package location WITHOUT importing it (find_spec), so a
    heavy package import cannot side-effect the launcher.
    """
    module, dist, rel = sources[skill]
    spec = importlib.util.find_spec(module)
    if spec is None or not spec.submodule_search_locations:
        raise SkillSourceMissing(
            f"skill {skill!r}: package {module!r} is not installed in "
            f"{sys.executable}. Install {dist} (the pinned version) first."
        )
    src = Path(list(spec.submodule_search_locations)[0]) / rel
    if not (src / "SKILL.md").is_file():
        raise SkillSourceMissing(
            f"skill {skill!r}: installed {dist} has no {rel}/SKILL.md "
            f"(looked in {src})."
        )
    try:
        version = importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        version = "unknown"
    return src, version


def stage(
    dest: Path, sources: dict[str, tuple[str, str, str]] = SKILL_SOURCES
) -> list[tuple[str, str, Path]]:
    """Replace every staged skill under ``dest`` with its installed copy.

    All sources are resolved BEFORE anything is touched, so a missing
    package leaves the destination unchanged.
    """
    resolved = {name: resolve_skill_source(name, sources) for name in sources}
    dest.mkdir(parents=True, exist_ok=True)
    staged = []
    for name, (src, version) in resolved.items():
        target = dest / name
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.exists():
            shutil.rmtree(target)
        shutil.copytree(src, target, ignore=shutil.ignore_patterns("__pycache__"))
        staged.append((name, version, src))
    return staged


AGENT_PYTHON = "/opt/venv-agent/bin/python"


def _apptainer_env() -> dict[str, str]:
    """The host apptainer's explicit allowlist env (scripts/_shared/_subenv.py).

    Imported lazily: inside the image this file runs alone at /stage-src.
    """
    scripts = next(
        p for p in Path(__file__).resolve().parents if (p / "_shared/_subenv.py").is_file()
    )
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from _shared._subenv import APPTAINER_NAMES, child_env

    return child_env(*APPTAINER_NAMES)


def image_argv(image: Path, dest: Path) -> list[str]:
    """apptainer argv re-running this script under the image's agent venv."""
    here = Path(__file__).resolve()
    return [
        "apptainer",
        "exec",
        "--containall",
        "--cleanenv",
        "--bind",
        f"{here.parent}:/stage-src:ro",
        "--bind",
        f"{dest}:/stage-dest",
        str(image),
        AGENT_PYTHON,
        f"/stage-src/{here.name}",
        "--dest",
        "/stage-dest",
    ]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    p.add_argument(
        "--image", type=Path, help="stage from /opt/venv-agent inside this SIF"
    )
    args = p.parse_args(argv)
    if args.image is not None:
        if not args.image.is_file():
            print(f"[stage_skills] FATAL: image not found: {args.image}", file=sys.stderr)
            return 2
        args.dest.mkdir(parents=True, exist_ok=True)
        print(f"[stage_skills] staging from {AGENT_PYTHON} in {args.image}")
        return subprocess.run(
            image_argv(args.image, args.dest.resolve()), env=_apptainer_env()
        ).returncode
    try:
        staged = stage(args.dest)
    except SkillSourceMissing as exc:
        print(f"[stage_skills] FATAL: {exc}", file=sys.stderr)
        return 2
    for name, version, src in staged:
        print(f"[stage_skills] {name} <- {src} (version {version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
