"""Incident 10: the committed evidence bundle no longer matches the checkout.

``.scitex/clew/evidence-bundle.json`` (Box 1, "Without the store") pins the
sha256 of every script, input and output of the runs behind the paper's
claims. It shipped stale twice (2026-11-27, 2026-11-28): the evidence was
regenerated with ``make paper-evidence`` but the bundle was not re-exported,
and only the slow self-proof (fresh clone + ``clew bundle verify``) caught it.

This check is the fast, store-free form of that verification. It reads only
files under the checkout root (this module's repository, never the git
common dir, so a linked worktree is checked against itself) and reports:

* **stale / missing pins.** Every file the bundle pins (a run's script,
  inputs and outputs, and every hashed node of a claim's graph) must exist
  in the checkout with the pinned sha256.
* **unbundled outputs.** A directory a bundled run writes to holds only
  pinned outputs: any other tracked (or untracked, not ignored) file there is
  an output the bundle does not cover.
* **claims out of step.** The claim registry export
  (``.scitex/writer/00_shared/claims.json``, written by the same
  ``make paper-evidence``) and the bundle name the same claims, each with the
  same source file and producing session, and the source file's recorded
  hash is the bundle's pin.

Every finding names the file and the fix (``FIX``). The rule is always an
error (``python -m scripts._enforce evidence-bundle``), not a key in
``config/enforcement.yaml``: the producers record every ``config/*.yaml`` as
an input, so a level change there would itself stale the bundle.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path, PurePosixPath

from ._common import REPO, Finding, read_source

RULE = "evidence_bundle_fresh"
BUNDLE_REL = ".scitex/clew/evidence-bundle.json"
CLAIMS_REL = ".scitex/writer/00_shared/claims.json"
SCHEMA = "scitex-clew.evidence-bundle"
FIX = f"fix: make paper-evidence (re-exports the bundle), then commit {BUNDLE_REL} with the files it pins"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _portable(rel: str) -> bool:
    p = PurePosixPath(rel)
    return bool(rel) and not p.is_absolute() and ".." not in p.parts and "<" not in rel


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:  # stx-allow: STX-IO017 (hashing, not research I/O)
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pins(doc: dict) -> list[tuple[str, str, str]]:
    """``(path, sha256, where)`` for every in-project file the bundle pins, deduped."""
    seen: set[tuple[str, str]] = set()
    out = []

    def add(rel, digest, where):
        if isinstance(rel, str) and isinstance(digest, str) and _portable(rel):
            if (rel, digest) not in seen:
                seen.add((rel, digest))
                out.append((rel, digest, where))

    for run in doc.get("runs") or []:
        rid = run.get("run_id")
        add(run.get("script"), run.get("script_sha256"), f"script of run {rid}")
        for rel, digest in (run.get("inputs") or {}).items():
            add(rel, digest, f"input of run {rid}")
        for rel, digest in (run.get("outputs") or {}).items():
            add(rel, digest, f"output of run {rid}")
    for claim in doc.get("claims") or []:
        where = f"graph of claim {claim.get('claim_id')}"
        for node in (claim.get("graph") or {}).get("nodes") or []:
            add(node.get("label"), node.get("hash"), where)
            script = node.get("script") or {}
            add(script.get("file"), script.get("hash"), where)
    return out


def _listed_files(root: Path) -> set[str]:
    """Tracked plus untracked-not-ignored files, relative to ``root``."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return {line for line in out.splitlines() if (root / line).is_file()}


def _pin_findings(doc: dict, root: Path) -> list[Finding]:
    findings = []
    for rel, digest, where in pins(doc):
        path = root / rel
        if not _SHA256.match(digest.lower()):
            msg = f"{where}: unsupported hash {digest!r} (expected a sha256 hex digest)"
        elif not path.is_file():
            msg = f"{where}: pinned file is missing from the checkout"
        else:
            actual = _sha256(path)
            if actual == digest.lower():
                continue
            msg = f"{where}: stale pin, bundle {digest[:12]} != file {actual[:12]}"
        findings.append(Finding(RULE, rel, 0, f"{msg}; {FIX}"))
    return findings


def _coverage_findings(doc: dict, root: Path) -> list[Finding]:
    outputs = {
        rel for run in doc.get("runs") or [] for rel in (run.get("outputs") or {})
    }
    outputs = {rel for rel in outputs if _portable(rel)}
    out_dirs = {str(PurePosixPath(rel).parent) for rel in outputs}
    findings = []
    for rel in sorted(_listed_files(root)):
        if str(PurePosixPath(rel).parent) in out_dirs and rel not in outputs:
            findings.append(Finding(RULE, rel, 0,
                                    "in a bundled run's output directory but not pinned by the "
                                    f"bundle; {FIX}"))  # fmt: skip
    return findings


def _claim_findings(doc: dict, root: Path) -> list[Finding]:
    path = root / CLAIMS_REL
    if not path.is_file():
        return [
            Finding(RULE, CLAIMS_REL, 0, f"claim registry export is missing; {FIX}")
        ]
    registry = json.loads(read_source(path)).get("claims") or {}  # stx-allow: STX-IO006
    bundled = {c.get("claim_id"): c for c in doc.get("claims") or []}
    pinned = {rel: digest for rel, digest, _ in pins(doc)}
    # One finding per distinct problem, listing the claims it affects: a single
    # regenerated producer moves every claim it feeds.
    problems: dict[str, list[str]] = {}

    def add(problem, cid):
        problems.setdefault(problem, []).append(cid)

    for cid in sorted(set(registry) - set(bundled)):
        add("registered but not in the bundle", cid)
    for cid in sorted(set(bundled) - set(registry)):
        add("in the bundle but no longer registered", cid)
    for cid in sorted(set(registry) & set(bundled)):
        reg, bun = registry[cid], bundled[cid]
        src = (bun.get("source") or {}).get("file")
        if reg.get("output_file") != src:
            add(f"registry source {reg.get('output_file')} != bundle source {src}", cid)
        session = reg.get("session_id")
        if session and session not in (bun.get("producing_runs") or []):
            add(f"registry session {session} is not a bundled run", cid)
        recorded = reg.get("output_hash")
        if recorded and src in pinned and recorded != pinned[src]:
            add(
                f"registry hash of {src} {recorded[:12]} != bundle pin {pinned[src][:12]}",
                cid,
            )
    return [
        Finding(RULE, CLAIMS_REL, 0, f"{problem}: {len(cids)} claim(s) {', '.join(cids)}; {FIX}")
        for problem, cids in problems.items()
    ]  # fmt: skip


def check(root: Path = REPO) -> list[Finding]:
    root = Path(root)
    path = root / BUNDLE_REL
    if not path.is_file():
        return [Finding(RULE, BUNDLE_REL, 0, f"evidence bundle is missing; {FIX}")]
    try:
        doc = json.loads(read_source(path))  # stx-allow: STX-IO006 (repo check)
    except json.JSONDecodeError as exc:
        return [
            Finding(RULE, BUNDLE_REL, 0, f"evidence bundle is not JSON ({exc}); {FIX}")
        ]
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return [Finding(RULE, BUNDLE_REL, 0, f"not a {SCHEMA} document; {FIX}")]
    return (
        _pin_findings(doc, root)
        + _coverage_findings(doc, root)
        + _claim_findings(doc, root)
    )
