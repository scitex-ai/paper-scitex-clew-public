#!/usr/bin/env python3
"""Run-START provenance/version manifest emitter for cohort capsule runs.

Runs at run START — BEFORE ``sac agents start`` in
``spartan_one_capsule.sh`` — and writes ``submission/run_manifest.json``,
so the manifest exists even if the solver never submits.

# Why this exists

The paper's headline is a paired scitex-vs-plain comparison; every accuracy
delta must be attributable to a KNOWN set of inputs or the comparison is
un-reproducible: which harness commit ran it, which SIF image, which
model/engine endpoint, which SLURM node, and — the measurement variable
itself — which VERSION of the scitexification method-skill (+ companions)
was staged into the solver. This step distills the run-start-KNOWABLE subset
into a machine-readable manifest so a reviewer can trace any A/B result back
to a (harness-commit, runtime-image, method-skill-hash, engine) tuple.

Records, keyed to the operator's list: (5) harness git commit/branch/dirty +
cohort/arm/capsule + generated_at_utc; (3-partial) SIF path/basename +
build-timestamp from the filename (sac-scitex-2026-0708-0746.sif ->
2026-0708-0746); (4) model + engine (model, base_url, max-model-len, Qwen
discovery-file `updated` + job id — launcher env + discovery JSON); (6-partial)
SLURM START fields (job/array-task/node); (1,2) staged skill {version, sha256}
for scitexification + companions under scripts/harness/to_home/.claude/skills/.

Deferred as explicit nulls under ``_deferred`` (never faked): (3-full) solver
-env scitex versions (END-of-run venv freeze) and (6-terminal) SLURM
elapsed/exit (from `sacct` at collector time).

Contract (mirrors emit_grounding_ledger.py): ``main()`` ALWAYS returns 0;
always writes ``run_manifest_status.txt`` (manifest_written | error); the pure
core ``build_manifest`` takes explicit ``env`` + ``skills_dirs`` so tests
inject fakes (no mocks). This module RECORDS; it never asserts — the fail-loud
comparison lives in ``assert_run_conditions.py``, which the launcher runs
immediately after this and which CAN abort the run.

# schema_version 2 (2026-07-28, harness-*-unasserted cards)

v1 carried three model fields that disagreed with each other and with
reality, and nothing compared them:

  * ``engine.model`` held ``$CLEW_CLAUDE_MODEL`` — the OVERRIDE knob, unset
    whenever a run takes the default. That is why it was null in all 177
    cohort-A manifests while the runs really executed on opus. It now holds
    the SERVED model, filled at run END from the session JSONL by
    ``assert_run_conditions --stage postflight``. ``engine.model_pinned``
    carries the pin read back out of the EMITTED spec (what the run asked
    for, not what the generator intended) and ``engine.model_requested_env``
    keeps the override knob under a name that says what it is.
  * ``engine.discovery`` was probed from per-user default paths even on the
    Anthropic-direct path, stamping a stale Qwen record onto runs that never
    touched Qwen. Now provider-mode only, and explicitly non-authoritative.
  * ``arm_config`` is new: the RESOLVED ``claude.skills`` read back out of the
    emitted spec beside the arm's policy expectation, so the record says what
    the capsule actually requested.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Sibling-module imports: this file is invoked as a SCRIPT by the launcher
# and loaded by path in tests, so both dirs are put on sys.path explicitly
# here rather than relying on another module's import side effect (an import
# sorter is free to reorder the `from` lines below, which would break that).
_HERE_DIR = Path(__file__).resolve().parent
_SPEC_DIR = _HERE_DIR.parent / "spec"
for _d in (_HERE_DIR, _SPEC_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from _arm_policy import UnknownArmError, skills_for_arm
from _engine_record import (
    _engine_info,
    _read_discovery,
    _resolve_discovery_path,
)
from _run_conditions import read_spec, spec_model, spec_skills

# 2 (2026-07-28): engine.model now means SERVED (filled at run end), with
# model_pinned / model_requested_env split out, discovery marked
# non-authoritative + provider-mode-only, and the new arm_config block.
SCHEMA_VERSION = 2

# On-host staging source for the skills SAC loads into the solver
# (spec.claude.skills: ["scitexification"] + its `requires:` companions). The
# `to_home/` tree syncs onto the agent's $HOME/.claude/skills/, so this is the
# canonical host copy to hash (verified 2026-07-09).
_SKILL_STAGING_SUBPATH = ("scripts", "harness", "to_home", ".claude", "skills")
_SKILL_NAMES = (
    "scitexification",
    "scitex-clew",
    "scitex-io",
    "scitex-session",
    "figrecipe",
)

# Deferred items: value null at run START; the reason names WHERE the fact is
# harvested later. Rendered as {key: {"value": None, "reason": <line>}}.
_DEFERRED: dict[str, str] = {
    "solver_env_scitex_versions": (
        "END-of-run harvest: solver builds its venv during the run "
        "(<rundir>/.pylib/*.dist-info/METADATA); read at collector time "
        "— pairs with card clew-consume-validate-score."
    ),
    "slurm_elapsed": "terminal: from `sacct -j <jobid>` at collector time.",
    "slurm_exit": "terminal: from `sacct -j <jobid>` at collector time.",
}

# Env keys probed for the SIF path (launcher-container first).
_SIF_ENV_KEYS = (
    "CLEW_SOLVER_SIF",
    "CLEW_SIF",
    "SINGULARITY_CONTAINER",
    "APPTAINER_CONTAINER",
)

# YYYY-MMDD-HHMM build stamp in the SIF filename.
_SIF_STAMP_RE = re.compile(r"(\d{4}-\d{4}-\d{4})")
# A top-level `version:` in a SKILL.md frontmatter (line-anchored, so an
# indented/nested version: never matches).
_FRONTMATTER_VERSION_RE = re.compile(r"^version:\s*(.+?)\s*$", re.MULTILINE)


# --- (5) Harness git provenance. ---
def _run_git(repo_root: Path, *args: str, timeout: int = 10) -> str | None:
    """Run ``git -C <repo_root> <args>``; stripped stdout, or None on any
    failure (git absent, not a repo, non-zero rc)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo_root), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _git_info(repo_root: Path) -> dict[str, Any]:
    """Harness code version: commit / short / branch / dirty. All None when
    ``repo_root`` is not a git repo (manifest still writes)."""
    commit = _run_git(repo_root, "rev-parse", "HEAD")
    branch = _run_git(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
    dirty: bool | None = None
    if commit is not None:
        # --untracked-files=no: a default porcelain status recurses into every
        # untracked dir; on a home checkout with worktrees/.old/PDFs that scan
        # OOM-killed job 27068827. Dirtiness is a tracked-file property anyway.
        status = _run_git(repo_root, "status", "--porcelain", "--untracked-files=no")
        dirty = bool(status) if status is not None else None
    return {
        "repo_root": str(repo_root),
        "commit": commit,
        "commit_short": commit[:12] if commit else None,
        "branch": branch,
        "dirty": dirty,
    }


# --- (3-partial) SIF image identity. ---
def _resolve_sif_path(env: Mapping[str, str]) -> str | None:
    """Resolve the SOLVER SIF path from the launcher env. Applies the SAME
    sac-base -> sac-scitex sibling derivation as spec/generate.py so the
    recorded image is the one the solver runs; CLEW_SOLVER_SIF / CLEW_SIF are
    honoured first as explicit overrides."""
    for key in _SIF_ENV_KEYS:
        v = env.get(key)
        if v:
            if "/sac-base/" in v and v.endswith("/sac-base.sif"):
                v = v.replace("/sac-base.sif", "/sac-scitex.sif").replace(
                    "/sac-base/", "/sac-scitex/"
                )
            return v
    return None


def _sif_info(sif_path: str | Path | None) -> dict[str, Any]:
    """Parse SIF path -> {path, basename, build_timestamp, exists}. The
    build_timestamp is the YYYY-MMDD-HHMM stamp in the filename or None."""
    if not sif_path:
        return {"path": None, "basename": None, "build_timestamp": None, "exists": None}
    p = Path(sif_path)
    m = _SIF_STAMP_RE.search(p.name)
    try:
        exists = p.exists()
    except OSError:
        exists = None
    return {
        "path": str(p),
        "basename": p.name,
        "build_timestamp": m.group(1) if m else None,
        "exists": exists,
    }


# --- (6-partial) SLURM run-start fields (elapsed/exit are terminal -> _deferred). ---
def _slurm_info(env: Mapping[str, str]) -> dict[str, Any]:
    """SLURM START fields; empty strings normalise to None."""

    def g(*keys: str) -> str | None:
        for k in keys:
            v = env.get(k)
            if v not in (None, ""):
                return v
        return None

    return {
        "job_id": g("SLURM_JOB_ID", "SLURM_JOBID"),
        "array_job_id": g("SLURM_ARRAY_JOB_ID"),
        "array_task_id": g("SLURM_ARRAY_TASK_ID"),
        "node": g("SLURMD_NODENAME", "SLURM_JOB_NODELIST"),
        "nodelist": g("SLURM_JOB_NODELIST"),
        "partition": g("SLURM_JOB_PARTITION"),
    }


# --- (1,2) Staged skill versions + content hashes. ---
def _skill_version(skill_dir: Path) -> str | None:
    """Frontmatter ``version:`` from <skill_dir>/SKILL.md, or None. Most fleet
    skills carry no version key — None is expected; sha256 is the real
    fingerprint."""
    skill_md = Path(skill_dir) / "SKILL.md"
    if not skill_md.is_file():
        return None
    try:
        text = skill_md.read_text(errors="replace")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    frontmatter = text[3:end] if end != -1 else text
    m = _FRONTMATTER_VERSION_RE.search(frontmatter)
    if not m:
        return None
    return m.group(1).strip().strip('"').strip("'") or None


def _skill_dir_sha256(skill_dir: Path) -> str:
    """sha256 over the skill dir's SORTED file contents (path + bytes) — flips
    on any content change, file add/remove, or rename."""
    d = Path(skill_dir)
    h = hashlib.sha256()
    for f in sorted(p for p in d.rglob("*") if p.is_file()):
        h.update(f.relative_to(d).as_posix().encode("utf-8"))
        h.update(b"\0")
        try:
            h.update(f.read_bytes())
        except OSError:
            h.update(b"<unreadable>")
        h.update(b"\0")
    return h.hexdigest()


def _skill_hashes(skills_dirs: Mapping[str, Path]) -> dict[str, Any]:
    """Per-skill {path, present, version, sha256}. A missing dir records
    present=False with null version/sha256 (never fabricated)."""
    out: dict[str, Any] = {}
    for name, raw_dir in skills_dirs.items():
        d = Path(raw_dir)
        if d.is_dir():
            out[name] = {
                "path": str(d),
                "present": True,
                "version": _skill_version(d),
                "sha256": _skill_dir_sha256(d),
            }
        else:
            out[name] = {
                "path": str(d),
                "present": False,
                "version": None,
                "sha256": None,
            }
    return out


# --- cohort / arm / capsule identity. ---
def _cohort_arm_capsule(
    env: Mapping[str, str],
) -> tuple[str | None, str | None, str | None]:
    """Derive (cohort, arm, capsule) from ``NAME`` =
    ``clew-cohort-<lc>-<arm>-<capsule>`` (capsule may contain hyphens). Falls
    back to ``$COHORT_ARM`` / ``$COHORT`` / ``$CAPSULE_ID``."""
    name = env.get("NAME") or ""
    cohort = arm = capsule = None
    prefix = "clew-cohort-"
    if name.startswith(prefix):
        parts = name[len(prefix) :].split("-", 2)
        if len(parts) >= 1 and parts[0]:
            cohort = parts[0]
        if len(parts) >= 2 and parts[1]:
            arm = parts[1]
        if len(parts) >= 3 and parts[2]:
            capsule = parts[2]
    if cohort is None:
        c = env.get("COHORT")
        cohort = c.lower() if c else None
    if arm is None:
        arm = env.get("COHORT_ARM") or None
    if capsule is None:
        capsule = env.get("CAPSULE_ID") or None
    return cohort, arm, capsule


# --- The RESOLVED per-arm configuration, read back out of the spec. ---
def _arm_config(arm: str | None, spec_path: str | Path | None) -> dict[str, Any]:
    """What the emitted spec ACTUALLY requests, beside the arm's policy.

    Recording the resolved set (rather than the generator's intent) is what
    makes the skill pin checkable: the plain baseline carried
    ``["scitexification"]`` for weeks because nothing ever read the emitted
    artefact back. ``skills_requested`` is ``None`` when the spec could not be
    read — could-not-determine, never an empty list.
    """
    spec, reason = read_spec(spec_path)
    if arm:
        try:
            expected: list[str] | None = skills_for_arm(arm)
        except UnknownArmError:
            expected = None
    else:
        expected = None
    return {
        "arm": arm,
        "spec_path": str(spec_path) if spec_path else None,
        "spec_found": spec is not None,
        "spec_unreadable_reason": reason,
        "skills_requested": spec_skills(spec),
        "skills_expected": expected,
    }


# --- Manifest assembly. ---
def build_manifest(
    *,
    capsule_rundir: Path,
    repo_root: Path,
    env: Mapping[str, str],
    skills_dirs: Mapping[str, Path] | None = None,
    spec_path: str | Path | None = None,
) -> dict[str, Any]:
    """Assemble the run-start manifest dict. Pure + testable: ``env``,
    ``skills_dirs`` and ``spec_path`` are injected so tests drive it with
    fakes (no mocks).

    ``skills_dirs`` defaults to the five staged skill dirs under
    ``<repo_root>/scripts/harness/to_home/.claude/skills/``. ``spec_path``
    (CLI ``--spec``, else ``$CLEW_SPEC_PATH``) is the EMITTED spec.yaml; when
    it is absent the model pin and resolved skill set are recorded as nulls —
    a could-not-determine the preflight assertion then refuses to green.
    """
    capsule_rundir = Path(capsule_rundir)
    repo_root = Path(repo_root)
    if skills_dirs is None:
        base = repo_root.joinpath(*_SKILL_STAGING_SUBPATH)
        skills_dirs = {n: base / n for n in _SKILL_NAMES}
    if spec_path is None:
        spec_path = env.get("CLEW_SPEC_PATH") or None

    cohort, arm, capsule = _cohort_arm_capsule(env)
    if not capsule:
        capsule = capsule_rundir.name or None
    spec, _reason = read_spec(spec_path)

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "name": env.get("NAME") or None,
        "cohort": cohort,
        "arm": arm,
        "capsule": capsule,
        "capsule_rundir": str(capsule_rundir),
        "harness": _git_info(repo_root),
        "sif": _sif_info(_resolve_sif_path(env)),
        "engine": _engine_info(
            env,
            discovery_path=_resolve_discovery_path(env),
            model_pinned=spec_model(spec),
            model_pinned_source=str(spec_path) if spec_path else None,
        ),
        "arm_config": _arm_config(arm, spec_path),
        "slurm": _slurm_info(env),
        "skills": _skill_hashes(skills_dirs),
        "_deferred": {k: {"value": None, "reason": v} for k, v in _DEFERRED.items()},
    }


def write_manifest(out_dir: Path, manifest: dict[str, Any]) -> Path:
    """Write run_manifest.json into out_dir; return its path."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "run_manifest.json"
    body = json.dumps(manifest, indent=2, sort_keys=True)  # stx-allow: STX-IO006
    p.write_text(body + "\n")
    return p


def write_status(out_dir: Path, status: str, message: str = "") -> Path:
    """Write a human-readable run_manifest_status.txt."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "run_manifest_status.txt"
    body = f"{status}\n{message}\n" if message else f"{status}\n"
    p.write_text(body)
    return p


def _default_repo_root() -> Path:
    """Repo root via the marker-search SSoT; NEVER a parent count.

    Was ``parents[4]``. See ``scripts/_shared/_paths.py``.
    """
    from _paths import _repo_root  # verify/ is already on sys.path

    return _repo_root()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="emit_run_manifest",
        description=(
            "Stamp a run-START provenance/version manifest so every A/B result "
            "is attributable to exact harness/SIF/engine/SLURM/skill versions. "
            "Always exits 0."
        ),
    )
    parser.add_argument(
        "--capsule-rundir",
        type=Path,
        required=True,
        help="The capsule's writable /workdir bind source (${RUNS_COHORT}/${CAPSULE_ID}).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help="Where to write run_manifest.json / run_manifest_status.txt (usually <rundir>/submission).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Harness repo root (git provenance + skill staging). Defaults to this script's repo root.",
    )
    parser.add_argument(
        "--spec",
        type=Path,
        default=None,
        help=(
            "The EMITTED spec.yaml for this capsule. Its claude.model / "
            "claude.skills are recorded as the run's resolved pin + skill set "
            "(defaults to $CLEW_SPEC_PATH; absent -> recorded as nulls)."
        ),
    )
    parser.add_argument(
        "--print",
        dest="do_print",
        action="store_true",
        help="Also print the rendered manifest JSON to stdout.",
    )
    args = parser.parse_args(argv)
    repo_root = args.repo_root or _default_repo_root()

    try:
        manifest = build_manifest(
            capsule_rundir=args.capsule_rundir,
            repo_root=repo_root,
            env=os.environ,
            spec_path=args.spec,
        )
        path = write_manifest(args.out_dir, manifest)
    except Exception as exc:  # never fail the wrapper
        write_status(args.out_dir, "error", f"unexpected: {exc!r}")
        print(f"[emit_run_manifest] error: {exc!r}", file=sys.stderr)
        return 0

    commit = (manifest.get("harness") or {}).get("commit_short")
    msg = (
        f"wrote {path.name}: commit={commit} arm={manifest.get('arm')} "
        f"cohort={manifest.get('cohort')} capsule={manifest.get('capsule')}"
    )
    write_status(args.out_dir, "manifest_written", msg)
    if args.do_print:
        text = json.dumps(manifest, indent=2, sort_keys=True)  # stx-allow: STX-IO006
        print(text)
    print(f"[emit_run_manifest] manifest_written: {msg}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
