"""Levels, findings and output shared by every check. Stdlib only."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from scripts._shared._paths import project_root

REPO = project_root(__file__)
LEVELS_FILE = REPO / "config" / "enforcement.yaml"
VALID_LEVELS = ("error", "warning")


def read_source(path: Path, errors: str = "strict") -> str:
    """Read a repository source/config file (not research data)."""
    p = Path(path)
    return p.read_text(errors=errors)  # stx-allow: STX-IO017 (repo source)


def write_source(path: Path, text: str) -> None:
    """Write a repository config/state file (not research output)."""
    p = Path(path)
    p.write_text(text)  # stx-allow: STX-IO016 (repo check state)


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    line: int
    message: str


def read_levels(path: Path = LEVELS_FILE) -> dict[str, str]:
    """``rule: level`` pairs from the flat YAML file (comments ignored)."""
    levels = {}
    for raw in read_source(path).splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        if value not in VALID_LEVELS:
            raise ValueError(f"{path}: {key.strip()} has level {value!r}")
        levels[key.strip()] = value
    return levels


def level_of(rule: str, environ: dict[str, str] | None = None) -> str:
    """The rule's level: ``ENFORCE_<RULE>`` env override, else the config."""
    env = os.environ if environ is None else environ
    override = env.get(f"ENFORCE_{rule.upper()}")
    if override:
        if override not in VALID_LEVELS:
            raise ValueError(f"ENFORCE_{rule.upper()}={override!r}")
        return override
    levels = read_levels()
    if rule not in levels:
        raise KeyError(f"{rule} has no level in {LEVELS_FILE}")
    return levels[rule]


def report(rule: str, findings: list[Finding], as_json: bool = False) -> int:
    """Print findings; return the exit code the rule's level implies."""
    level = level_of(rule)
    if as_json:
        payload = {
            "rule": rule,
            "level": level,
            "count": len(findings),
            "findings": [asdict(f) for f in findings],
        }
        print(json.dumps(payload, indent=1))  # stx-allow: STX-IO006 (stdout, no file)
    else:
        tag = "ERROR" if level == "error" else "WARN"
        for f in findings:
            print(f"{f.path}:{f.line}: [{tag} {f.rule}] {f.message}")
        print(f"[{rule}] {len(findings)} finding(s), level={level}", file=sys.stderr)
    return 1 if findings and level == "error" else 0
