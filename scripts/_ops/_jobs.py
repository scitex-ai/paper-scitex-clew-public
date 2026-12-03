"""Ops jobs: declared patch, prompt, key spreading, and the reviewable change set.

An ops run is a solver run with a DECLARED spec patch (``_spec.patch_spec``:
existing fields only, plus explicit ``+`` merges), so it cannot loosen the
seal of ``specs/solver.base.yaml``: ``spec.sandbox`` egress allowlist,
``secret_scope: capsule``, ONE model key, jail, comms denied, no GitHub
credential. The agent edits and commits in its own linked worktree; a
reviewer outside the container turns the change set into a PR.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path

from scripts._runner._files import read_json, read_yaml
from scripts._sac_runner import _layout as L

#: Appended to every task text (DONE ends the run; the driver waits on it).
FINISH = (
    "\n\nWhen you have completely finished, write your final reply (a short "
    "summary: files changed, commands you ran and their results) to a file "
    "named DONE in the current directory. Do NOT commit DONE. Write DONE last: "
    "creating it ends your session."
)

#: Paths a run leaves behind that are never part of the change (tool caches,
#: coverage data, the completion marker).
JUNK_PREFIXES = (
    ".pytest_cache/",
    ".ruff_cache/",
    ".mypy_cache/",
    ".venv/",
    ".tox/",
    "htmlcov/",
)
JUNK_NAMES = ("DONE", ".coverage")
#: a self-ignoring (tool-generated) directory holds this file containing "*"
IGNORE_FILE = ".gitignore"


@dataclass(frozen=True)
class Job:
    """One task for one agent identity (also its scitex-cards identity)."""

    ident: str
    project: Path
    task: Path
    out: Path
    budget_s: int = 1_800


def load_jobs(path: str | Path) -> list[Job]:
    """Jobs from a YAML/JSON list of mappings (ident, project, task, out[, budget_s])."""
    path = Path(path)
    rows = read_json(path) if path.suffix == ".json" else read_yaml(path)
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{path}: expected a non-empty list of jobs")
    jobs = [
        Job(
            ident=str(r["ident"]),
            project=Path(r["project"]),
            task=Path(r["task"]),
            out=Path(r["out"]),
            budget_s=int(r.get("budget_s", 1_800)),
        )
        for r in rows
    ]
    idents = [j.ident for j in jobs]
    if len(set(idents)) != len(idents):
        raise ValueError(f"{path}: duplicate job identities {idents}")
    return jobs


def assign_keys(jobs: list[Job], keys: tuple[str, ...]) -> dict[str, str]:
    """Round-robin the jobs over ``keys`` (each a slot of the sealed pool)."""
    if not keys:
        raise ValueError("no model keys given")
    stray = [k for k in keys if k not in L.MODEL_KEYS]
    if stray:
        raise ValueError(f"keys outside the sealed pool {L.MODEL_KEYS}: {stray}")
    return {job.ident: keys[i % len(keys)] for i, job in enumerate(jobs)}


def ops_patch(ident: str) -> dict:
    """The declared spec patch of an ops run: a neutral label + identity env."""
    return {
        "metadata.labels.description": "ops run (one simple repository task)",
        "spec.apptainer.env+": {
            "SCITEX_CARDS_AGENT_ID": ident,
            "GIT_AUTHOR_NAME": ident,
            "GIT_AUTHOR_EMAIL": "agent@scitex.ai",
            "GIT_COMMITTER_NAME": ident,
            "GIT_COMMITTER_EMAIL": "agent@scitex.ai",
        },
    }


def ops_prompt(task_text: str) -> str:
    return task_text.strip() + FINISH


def is_junk(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    if rel in JUNK_NAMES or name.startswith(".coverage."):
        return True
    if any(rel.startswith(p) for p in JUNK_PREFIXES):
        return True
    parts = rel.split("/")[:-1]
    return any(p == "__pycache__" or p.endswith(".egg-info") for p in parts)


def self_ignored(rel: str, workdir: Path | None) -> bool:
    """True when ``rel`` sits under a directory that ignores itself: a tool's
    generated output dir carrying an ignore file of just ``*`` (coverage's
    HTML report, pytest/ruff caches do this). Never part of a change."""
    if workdir is None:
        return False
    parent = Path(rel).parent
    while parent != Path("."):
        marker = workdir / parent / IGNORE_FILE
        if marker.is_file():
            # tool-generated marker, not research input
            text = marker.read_text(errors="replace")  # stx-allow: STX-IO017
            rules = [
                ln.strip()
                for ln in text.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            if rules == ["*"]:
                return True
        parent = parent.parent
    return False


def change_set(
    manifest_diff: dict, workdir: Path | None = None
) -> dict[str, list[str]]:
    """The reviewable part of the driver's ``workdir_manifest.json`` diff."""
    return {
        kind: sorted(
            p
            for p in manifest_diff.get(kind, [])
            if not is_junk(p) and not self_ignored(p, workdir)
        )
        for kind in ("added", "modified", "deleted")
    }


def _lines(path: Path) -> list[str] | None:
    """Text lines of ``path`` ([] when absent); None for a binary file."""
    if not path.is_file():
        return []
    data = path.read_bytes()  # stx-allow: STX-IO017
    try:
        return data.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return None


def unified_diff(project: Path, workdir: Path, changes: dict[str, list[str]]) -> str:
    """One unified diff of the change set (project tree -> agent worktree);
    a binary file is named, not diffed."""
    out: list[str] = []
    for rel in changes["modified"] + changes["added"] + changes["deleted"]:
        before, after = _lines(project / rel), _lines(workdir / rel)
        if before is None or after is None:
            out.append(f"Binary file {rel} differs\n")
            continue
        out.extend(difflib.unified_diff(before, after, f"a/{rel}", f"b/{rel}"))
    return "".join(out)
