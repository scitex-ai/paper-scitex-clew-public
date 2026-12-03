#!/usr/bin/env python3
"""Solver-facing leak lint — nothing handed to the solver may be task-specific.

Principle (researcher, 2026-11-16; docs/HARNESS_GENERIC_REQUIREMENTS.md R1):
the solver's prompts, specs, staged skills and home-dir docs must describe
the GENERAL workflow only. Benchmarks/capsules are development material;
their names, ids and dataset paths must never reach the solver.

What is scanned (the solver-facing surface of this repo):

* ``.scitex/agent-container/agents/*/spec.yaml`` — ONLY the fields the
  solver sees: ``spec.startup_prompts``, ``spec.autonomous.kick_text`` and
  ``spec.apptainer.env`` values. Operator-side fields (labels, comments,
  host bind sources) are NOT solver-facing text and are not scanned.
* ``scripts/cohorts/_shared/*.tmpl`` — the stamped mission templates.
* ``scripts/cohorts/_shared/prompts/`` — bound read-only at ``/prompts``.
* ``scripts/cohorts/_shared/gate_config/`` — seeded into the workdir.
* ``scripts/harness/to_home/`` — deref-copied into the solver's $HOME,
  including the launch-time staged skills under ``.claude/skills/`` (staged
  from /opt/venv-agent inside the runner image by ``make stage-skills``).
* ``scripts/_runner/agents_md/`` and ``scripts/_runner/container/hermes/`` —
  the one-shot runner's AGENTS.md files and Hermes profile files.
* any extra ``--spec`` (e.g. a freshly emitted Spartan spec).

Exit 0 when clean, 1 when any leak is found (one line per hit).

Usage:
    python scripts/cohorts/_shared/verify/lint_solver_leaks.py \
        [--repo-root <root>] [--spec <emitted spec.yaml> ...] [--no-staged-skills]
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _paths import _repo_root

REPO_ROOT = _repo_root()

# (rule id, compiled regex). Case-insensitive; no word boundaries on the
# benchmark names so ``corebench_evaluations`` / ``BixBench-v2`` still hit.
RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "benchmark-name",
        re.compile(r"core-?bench|bix-?bench|bio-?mystery-?bench", re.IGNORECASE),
    ),
    # Numeric ids (capsule-1234567, bix-12) and hex/uuid-style archive ids
    # (CapsuleData-<uuid>, CapsuleNotebook-<uuid>, CapsuleFolder-<uuid>).
    (
        "capsule-id",
        re.compile(
            r"\b(?:capsule(?:data|notebook|folder)?|bix)-(?:\d+|[0-9a-f]{8}\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "dataset-path",
        re.compile(
            r"ai-for-science|for_solver|answers\.jsonl|cohort_[abc]_", re.IGNORECASE
        ),
    ),
    ("project-name", re.compile(r"paper-scitex-clew", re.IGNORECASE)),
)

SPEC_GLOB = ".scitex/agent-container/agents/*/spec.yaml"
TEXT_ROOTS = (
    "scripts/cohorts/_shared/prompts",
    "scripts/cohorts/_shared/gate_config",
    "scripts/harness/to_home",
    # One-shot runner (scripts/_runner): the arm AGENTS.md files dropped into
    # the workdir, its task texts (query.txt), and the Hermes profile files
    # staged into the solver's HERMES_HOME. Its skills are the same package
    # dirs as the staged skills above, staged from the same image venv
    # (make stage-skills).
    "scripts/_runner/agents_md",
    "scripts/_runner/tasks",
    "scripts/_runner/container/hermes",
    # SAC driver (scripts/_sac_runner): the neutral home AGENTS.md (Hermes
    # system prompt) and the finish protocol appended to every task text.
    "scripts/_sac_runner/solver_text",
)
TEMPLATE_GLOB = "scripts/cohorts/_shared/*.tmpl"
STAGED_SKILLS = "scripts/harness/to_home/.claude/skills"

# Allowlist: (repo-relative path, rule id) -> reason. Keep this EMPTY unless
# a solver-facing file genuinely must carry the term; every entry needs a
# reason a reviewer can check. Non-solver-facing files (scorer, dataset
# prep, launchers, operator docs) are simply not in the scan set above.
ALLOWLIST: dict[tuple[str, str], str] = {}

_TEXT_SUFFIXES = {
    "",
    ".md",
    ".txt",
    ".tmpl",
    ".yaml",
    ".yml",
    ".json",
    ".py",
    ".sh",
    ".toml",
    ".cfg",
    ".ini",
    ".csv",
}


@dataclass(frozen=True)
class Leak:
    path: str
    where: str  # line number, or spec field path
    rule: str
    match: str

    def __str__(self) -> str:
        return f"{self.path}:{self.where}: [{self.rule}] {self.match!r}"


def scan_text(text: str, path: str, where_prefix: str = "") -> Iterator[Leak]:
    for lineno, line in enumerate(text.splitlines(), 1):
        for rule, rx in RULES:
            for m in rx.finditer(line):
                if (path, rule) in ALLOWLIST:
                    continue
                yield Leak(path, f"{where_prefix}{lineno}", rule, m.group(0))


def solver_facing_spec_fields(spec: dict) -> Iterator[tuple[str, str]]:
    """Yield (field path, text) for every solver-visible string in a spec."""
    body = (spec or {}).get("spec") or {}
    for i, prompt in enumerate(body.get("startup_prompts") or []):
        if isinstance(prompt, str):
            yield f"spec.startup_prompts[{i}]", prompt
    for i, cmd in enumerate(body.get("startup_commands") or []):
        text = cmd.get("command") if isinstance(cmd, dict) else cmd
        if isinstance(text, str):
            yield f"spec.startup_commands[{i}]", text
    kick = (body.get("autonomous") or {}).get("kick_text")
    if isinstance(kick, str):
        yield "spec.autonomous.kick_text", kick
    env = (body.get("apptainer") or {}).get("env") or {}
    for key, val in env.items():
        yield f"spec.apptainer.env.{key}", f"{key}={val}"


def scan_spec(path: Path, rel: str) -> Iterator[Leak]:
    # Pre-launch check run by a bare launcher python: a pure read of our own
    # spec, no research value to track (same rationale as _spec_read.py).
    spec = yaml.safe_load(path.read_text())  # stx-allow: STX-IO010
    for field, text in solver_facing_spec_fields(spec):
        yield from scan_text(text, rel, where_prefix=f"{field}:")


def _iter_files(root: Path, any_suffix: bool = False) -> Iterator[Path]:
    for p in sorted(root.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        if any_suffix or p.suffix in _TEXT_SUFFIXES:
            yield p


def collect_targets(
    repo_root: Path, include_staged_skills: bool = True
) -> tuple[list[Path], list[Path]]:
    """Return (spec files, plain-text files) forming the solver-facing set."""
    specs = sorted(repo_root.glob(SPEC_GLOB))
    texts = sorted(repo_root.glob(TEMPLATE_GLOB))
    staged = (repo_root / STAGED_SKILLS).resolve()
    for rel in TEXT_ROOTS:
        root = repo_root / rel
        if not root.is_dir():
            continue
        for p in _iter_files(root):
            if not include_staged_skills and staged in p.resolve().parents:
                continue
            texts.append(p)
    return specs, texts


def lint(
    repo_root: Path,
    extra_specs: Iterable[Path] = (),
    include_staged_skills: bool = True,
    extra_paths: Iterable[Path] = (),
) -> list[Leak]:
    specs, texts = collect_targets(repo_root, include_staged_skills)
    specs = [*specs, *extra_specs]
    # A staged solver project is handed to the solver whole, so every file in
    # it is scanned whatever its suffix (notebooks, R scripts, .tsv, ...);
    # binary payloads are skipped below when they do not decode as text.
    for p in extra_paths:
        texts.extend(_iter_files(p, any_suffix=True) if p.is_dir() else [p])

    def rel(p: Path) -> str:
        try:
            return str(p.resolve().relative_to(repo_root.resolve()))
        except ValueError:
            return str(p)

    leaks: list[Leak] = []
    # The solver also sees a staged project's file and directory NAMES.
    for p in extra_paths:
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                leaks.extend(
                    scan_text(str(f.relative_to(p)), rel(p), where_prefix="name:")
                )
    for p in specs:
        leaks.extend(scan_spec(p, rel(p)))
    for p in texts:
        try:
            text = p.read_text()
        except UnicodeDecodeError:
            continue  # binary payload (image etc.) — not prose handed to the solver
        leaks.extend(scan_text(text, rel(p)))
    return leaks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    ap.add_argument(
        "--spec",
        type=Path,
        action="append",
        default=[],
        help="extra emitted spec.yaml to scan (repeatable)",
    )
    ap.add_argument(
        "--no-staged-skills",
        action="store_true",
        help="skip the launch-time staged skills (repo-owned files only)",
    )
    ap.add_argument(
        "--path",
        type=Path,
        action="append",
        default=[],
        help="extra solver-facing file or dir to scan, e.g. a staged project (repeatable)",
    )
    args = ap.parse_args(argv)
    leaks = lint(args.repo_root, args.spec, not args.no_staged_skills, args.path)
    for leak in leaks:
        print(f"[solver-leak] {leak}")
    if leaks:
        print(
            f"[solver-leak] FAIL: {len(leaks)} task-specific term(s) in "
            "solver-facing materials. Generalize the text (or, for upstream "
            "skills, fix the source package) — do not allowlist solver-facing "
            "content without a written reason.",
            file=sys.stderr,
        )
        return 1
    print("[solver-leak] OK: solver-facing materials carry no task-specific terms.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
