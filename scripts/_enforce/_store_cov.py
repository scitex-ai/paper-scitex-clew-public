"""Incident 3: every store-touching entry point must run the private-store guard.

Two layers:

* **make targets** (error, enforced by tests/scripts/test_enforcement.py):
  every target in the Makefile is classified in ``STORE_TARGETS`` or
  ``STORE_FREE_TARGETS`` below, and each store target's FIRST recipe line is
  ``$(STORE_GUARD)``. A new target that is in neither list fails the test.
* **Python entry points** (this report, level ``store_entrypoints``): every
  ``scripts/**/__main__.py`` and every ``scripts/**/*.py`` with a
  ``__main__`` guard that imports scitex-clew, scitex-writer or
  ``scitex_dev.store`` must reference ``_store`` (the guard) or be listed in
  ``ENTRYPOINT_EXEMPT`` with a reason.
"""

from __future__ import annotations

import re

from ._common import REPO, Finding, read_source

RULE = "store_entrypoints"
MAKEFILE = REPO / "Makefile"
GUARD_LINE = "$(STORE_GUARD)"

#: Targets whose recipe opens, or launches a host process that may open, a
#: clew / writer store: their FIRST recipe line must be $(STORE_GUARD).
STORE_TARGETS = frozenset({
    "register-claims", "paper-evidence", "verify-paper", "live-paper-bundle", "compile", "e2-probes", "e2-batch2", "e3-faults",
    "e4-materials", "e4-dryrun", "e5-cost", "evidence-bundle",
})  # fmt: skip
#: Targets that never open a store from the host environment, with the reason.
STORE_FREE_TARGETS = {
    **dict.fromkeys(("help", "env-bootstrap", "test-lock", "test-env", "solver-image",
                     "clean", "distclean", "eval", "download", "extract", "inventory"),
                    "tooling; no clew/writer import"),
    "test": "pytest; store tests use their own disposable DSN or skip",
    **dict.fromkeys(("data", "data-a", "data-b", "data-c", "screen-batch2", "restage-dataset"),
                    "dataset staging via scitex-dataset; no store"),
    **dict.fromkeys(("verify", "verify-a", "verify-b", "verify-c", "score-a", "score-cohort-a"),
                    "JSON scoring of run outputs; no store"),
    **dict.fromkeys(("pairtest-scitex", "run-cohort-a"),
                    "submits capsules; clew runs in-capsule with the per-capsule DSN"),
    **dict.fromkeys(("check-skills", "stage-skills", "check-leaks"),
                    "reads skills / solver-facing text; no store"),
    "paper-python": "builds/checks the pinned interpreter; imports no clew/writer store",
    "export-public": "copies tracked files to the public mirror and scans them; no store",
    "repro": "aggregate; its store parts (register-claims, compile) are guarded",
    "self-proof": "starts its own throwaway cluster in a fresh clone; the nested targets run $(STORE_GUARD)",
    **dict.fromkeys(("check", "check-reports", "check-docs", "check-numbers", "check-evidence", "check-heldout",
                     "check-store-entrypoints", "check-engine-drift", "check-bundle", "check-local-paths", "check-pdf",
                     "check-build", "build-snapshot", "lint-ratchet", "lint-baseline", "check-tracked-files"),
                    "repo checks; read files only (check-build's store part is compile)"),
}  # fmt: skip
#: Python entry points that need no guard, with the reason.
ENTRYPOINT_EXEMPT = {
    "scripts/_store/__main__.py": "is the guard",
    "scripts/_enforce/__main__.py": "never opens a store",
}
#: Path regexes for code that runs INSIDE a solver/replay container against
#: the fresh per-run private database the host harness sets (never the host env).
CONTAINER_SIDE = (
    (r"^scripts/_batch_eval/probes/.*/project/", "probe project run in the solver image"),
    (r"^scripts/_cost_eval/synth_project/", "synthetic project run in the solver image"),
    (r"^scripts/clew_demos/exp_10_writer_claims/project_template/", "template copied into a sandbox"),
    (r"^scripts/harness/to_home/", "solver-facing example, runs in the solver container"),
    (r"^scripts/_(batch|cost|fault)_eval/_inner\.py$", "in-container step; host sets a fresh private DSN"),
    (r"^scripts/_batch_eval/_replay_inner\.py$", "in-container replay; exits without SCITEX_STORE_DSN"),
    (r"^scripts/_runner/container/", "in-container check against a cloned private store"),
)  # fmt: skip
_GUARD_REF = re.compile(r"scripts\._store|from _store|_store\._guard|_store import")


def exempt_reason(rel: str) -> str | None:
    if rel in ENTRYPOINT_EXEMPT:
        return ENTRYPOINT_EXEMPT[rel]
    for pat, reason in CONTAINER_SIDE:
        if re.search(pat, rel):
            return reason
    return None


_STORE_IMPORT = re.compile(
    r"^\s*(?:from|import)\s+(scitex_clew|scitex_writer|scitex_dev\.store|scitex\.clew)\b",
    re.MULTILINE,
)
_MAIN_GUARD = re.compile(r"""^if __name__ == ["']__main__["']""", re.MULTILINE)


def make_targets() -> dict[str, list[str]]:
    """target -> recipe lines, for every rule line ``name: ...`` in the Makefile."""
    targets: dict[str, list[str]] = {}
    current = None
    for line in read_source(MAKEFILE).splitlines():
        rule = re.match(r"^([A-Za-z0-9][A-Za-z0-9_-]*)\s*:(?!=)", line)
        if rule and not line.startswith("\t"):
            current = rule.group(1)
            targets.setdefault(current, [])
        elif line.startswith("\t") and current:
            targets[current].append(line.strip())
        elif line and not line.startswith(("#", " ")):
            current = None
    return targets


def entrypoints() -> list[str]:
    out = []
    for path in sorted((REPO / "scripts").rglob("*.py")):
        if "__pycache__" in path.parts or "_out" in str(path):
            continue
        text = read_source(path, errors="replace")
        if path.name == "__main__.py" or _MAIN_GUARD.search(text):
            if _STORE_IMPORT.search(text):
                out.append(str(path.relative_to(REPO)))
    return out


def check() -> list[Finding]:
    findings = []
    for rel in entrypoints():
        if exempt_reason(rel):
            continue
        if not _GUARD_REF.search(read_source(REPO / rel)):
            findings.append(
                Finding(
                    RULE,
                    rel,
                    0,
                    "opens a clew/writer store without the private-store guard",
                )
            )
    return findings
