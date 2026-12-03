"""scitex-dev linter as a shrink-only ratchet over this repository.

Design (approved 2026-11-25 under the 2026-08-18 ruling that forbids
``--new-only``): findings keep their REAL severity; nothing is downgraded.
``config/lint-baseline.json`` records, per ``<file>::<rule>``, how many
ERROR-level findings existed when the ratchet was introduced. It is debt to
burn down, not a permission:

* ``check``   fails on any ``<file>::<rule>`` error count above the baseline
  (a new file has a baseline of zero);
* ``update``  rewrites the baseline from the current tree and REFUSES if any
  count would rise;
* ``compare`` fails if the working baseline has any count above the one at a
  git ref (CI passes the PR's base branch), so a PR cannot raise it by hand.
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter

from ._common import REPO, Finding, read_source, write_source

RULE = "lint_ratchet"
BASELINE = REPO / "config" / "lint-baseline.json"
BASELINE_REL = "config/lint-baseline.json"
ROOTS = ("scripts", "tests")


def _version() -> str:
    out = subprocess.run(
        ["scitex-dev", "--version"], capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


def current_counts() -> Counter:
    """``<file>::<rule>`` -> number of error-level findings, over ROOTS."""
    counts: Counter = Counter()
    for root in ROOTS:
        proc = subprocess.run(
            ["scitex-dev", "linter", "validate-files", "--json", "--severity", "error", root],
            cwd=REPO, capture_output=True, text=True,
        )  # fmt: skip
        if proc.returncode not in (0, 1, 2) or not proc.stdout.strip():
            raise RuntimeError(f"linter failed on {root}: {proc.stderr[-2_000:]}")
        report = json.loads(proc.stdout)  # stx-allow: STX-IO006
        for rel, entry in report.items():
            for issue in entry.get("issues", []):
                if issue.get("severity") == "error":
                    counts[f"{rel}::{issue['rule_id']}"] += 1
    return counts


def _read(text: str) -> dict[str, int]:
    return json.loads(text)["counts"]  # stx-allow: STX-IO006


def read_baseline() -> dict[str, int]:
    return _read(read_source(BASELINE)) if BASELINE.is_file() else {}


def increases(new: dict[str, int], old: dict[str, int]) -> list[tuple[str, int, int]]:
    return sorted((k, old.get(k, 0), n) for k, n in new.items() if n > old.get(k, 0))


def check() -> list[Finding]:
    rows = increases(dict(current_counts()), read_baseline())
    return [
        Finding(
            RULE,
            key.split("::")[0],
            0,
            f"{key.split('::')[1]}: {now} error(s), baseline {was}",
        )
        for key, was, now in rows
    ]


def update() -> list[Finding]:
    now = dict(current_counts())
    rows = increases(now, read_baseline()) if BASELINE.is_file() else []
    if rows:
        return [
            Finding(RULE, k, 0, f"refusing to raise baseline {was} -> {n}")
            for k, was, n in rows
        ]
    payload = {
        "about": "scitex-dev linter error-level debt; shrink-only (docs/ENFORCEMENT.md).",
        "linter": _version(),
        "total": sum(now.values()),
        "counts": dict(sorted(now.items())),
    }
    write_source(BASELINE, json.dumps(payload, indent=1) + "\n")  # stx-allow: STX-IO006
    return []


def compare(ref: str) -> list[Finding]:
    show = subprocess.run(
        ["git", "-C", str(REPO), "show", f"{ref}:{BASELINE_REL}"],
        capture_output=True,
        text=True,
    )
    if show.returncode != 0:
        return []  # the base has no baseline yet: this PR introduces it
    rows = increases(read_baseline(), _read(show.stdout))
    return [
        Finding(RULE, BASELINE_REL, 0, f"{k}: raised {was} -> {n} vs {ref}")
        for k, was, n in rows
    ]
