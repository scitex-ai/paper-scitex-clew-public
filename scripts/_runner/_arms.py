"""Arm definitions (arms.yaml) -> resolved instruction context for one run."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ._files import read_yaml
from ._layout import ARMS_FILE


@dataclass(frozen=True)
class Arm:
    name: str
    description: str
    agents_md: Path | None
    skills: tuple[str, ...]
    skill_paths: dict[str, str] = field(
        default_factory=dict
    )  # name -> site-packages rel
    status: str = "ready"
    #: Hermes profile additions (arms.yaml ``hermes:``): ``config`` is deep-merged
    #: into the per-run config.yaml; ``files`` maps a HERMES_HOME-relative target
    #: to a source path (resolved, relative to arms.yaml) copied into the profile.
    hermes: dict = field(default_factory=dict)


def _hermes_block(name: str, spec: dict, base: Path) -> dict:
    block = spec.get("hermes") or {}
    unknown = set(block) - {"config", "files"}
    if unknown:
        raise ValueError(f"arm {name}: unknown hermes keys {sorted(unknown)}")
    files = {}
    for target, src in (block.get("files") or {}).items():
        path = (base / src).resolve()
        if not path.exists():
            raise FileNotFoundError(f"arm {name}: hermes file not found: {path}")
        if Path(target).is_absolute() or ".." in Path(target).parts:
            raise ValueError(f"arm {name}: hermes target must stay in HERMES_HOME: {target}")
        files[target] = path
    return {"config": dict(block.get("config") or {}), "files": files}


def load_arms(path: str | Path = ARMS_FILE) -> dict[str, Arm]:
    path = Path(path)
    doc = read_yaml(path)
    catalogue = doc.get("skills") or {}
    arms = {}
    for name, spec in (doc.get("arms") or {}).items():
        skills = tuple(spec.get("skills") or ())
        unknown = [s for s in skills if s not in catalogue]
        if unknown:
            raise ValueError(f"arm {name}: skills not in the catalogue: {unknown}")
        md = spec.get("agents_md")
        md_path = (path.parent / md).resolve() if md else None
        if md_path is not None and not md_path.is_file():
            raise FileNotFoundError(f"arm {name}: agents_md not found: {md_path}")
        arms[name] = Arm(
            name=name,
            description=spec.get("description", ""),
            agents_md=md_path,
            skills=skills,
            skill_paths={s: catalogue[s] for s in skills},
            status=spec.get("status", "ready"),
            hermes=_hermes_block(name, spec, path.parent),
        )
    return arms


def resolve_arm(
    name: str,
    skills: list[str] | None = None,
    agents_md: str | Path | None | object = ...,
    path: str | Path = ARMS_FILE,
) -> Arm:
    """The named arm, with optional explicit overrides of its skills / AGENTS.md.

    ``agents_md=...`` (default) keeps the arm's file; ``None`` removes it.
    """
    arms = load_arms(path)
    if name not in arms:
        raise KeyError(f"unknown arm {name!r}; known: {sorted(arms)}")
    arm = arms[name]
    if skills is None and agents_md is ...:
        return arm
    catalogue = read_yaml(path).get("skills") or {}
    new_skills = tuple(skills) if skills is not None else arm.skills
    unknown = [s for s in new_skills if s not in catalogue]
    if unknown:
        raise ValueError(f"skills not in the catalogue: {unknown}")
    md = (
        arm.agents_md
        if agents_md is ...
        else (Path(agents_md).resolve() if agents_md else None)
    )
    return Arm(
        name=arm.name,
        description=arm.description + " (overridden)",
        agents_md=md,
        skills=new_skills,
        skill_paths={s: catalogue[s] for s in new_skills},
        status=arm.status,
        hermes=arm.hermes,
    )
