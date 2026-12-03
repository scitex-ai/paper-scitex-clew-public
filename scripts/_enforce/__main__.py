"""CLI: ``python -m scripts._enforce <check> [--json]`` (docs/ENFORCEMENT.md).

Report checks (exit 1 only when the rule's level in config/enforcement.yaml
is ``error``):

    numbers            numeric literals in the built manuscript prose
    evidence           claims.json evidence with no producer / session
    heldout            development files naming held-out material
    store-entrypoints  Python entry points opening a store without the guard
    engine-drift       vendored writer engine vs pinned scitex-writer
    docs-links         broken relative links in tracked Markdown
    local-paths        build-host paths in tracked compile outputs
    pdf                [claim:...] / ?? / TODO in the built PDFs

Build-mutation check (around a compile):

    build-snapshot FILE    record tracked-file state before the build
    build-compare FILE     report tracked files the build changed; fail on
                           any tracked file the build deleted (build_deletion)
    tracked-missing        fail on tracked files absent from the working tree

Pinned paper interpreter (run BY that interpreter; exits 1 on a mismatch):

    paper-python           installed scitex-writer == the requirements-dev.in pin

Whole-paper verify (after `clew verify --strict --json > FILE`):

    verify-paper FILE [--json]  state table + not-OK claims; exits with clew's code

Evidence-bundle freshness (always enforced; see scripts/_enforce/_bundle_fresh.py):

    evidence-bundle        committed evidence bundle vs the checkout (stale pins)

Lint ratchet (always enforced; see scripts/_enforce/_lint.py):

    lint-check             fail on any error count above the baseline
    lint-update            rewrite the baseline; refuses to raise a count
    lint-compare REF       fail if the baseline was raised vs REF

Claude Code PreToolUse (event JSON on stdin; exit 2 blocks):

    hook heldout|store     see scripts/_enforce/_hook.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import (
    _build,
    _bundle_fresh,
    _drift,
    _evidence,
    _heldout,
    _hook,
    _links,
    _lint,
    _local_paths,
    _numbers,
    _paper_python,
    _store_cov,
    _verify_paper,
)
from ._common import read_source, report, write_source

REPORTS = {
    "numbers": (_numbers.RULE, _numbers.check),
    "evidence": (_evidence.RULE, _evidence.check),
    "heldout": (_heldout.RULE, _heldout.check),
    "store-entrypoints": (_store_cov.RULE, _store_cov.check),
    "engine-drift": (_drift.RULE, _drift.check),
    "pdf": (_build.PDF_RULE, _build.pdf_findings),
    "docs-links": (_links.RULE, _links.check),
    "local-paths": (_local_paths.RULE, _local_paths.check),
}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m scripts._enforce")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in REPORTS:
        sub.add_parser(name).add_argument("--json", action="store_true")
    for name in ("build-snapshot", "build-compare"):
        sub.add_parser(name).add_argument("file")
    sub.add_parser("tracked-missing")
    sub.add_parser("paper-python")
    vp = sub.add_parser("verify-paper")
    vp.add_argument("file")
    vp.add_argument("--json", action="store_true")
    sub.add_parser("evidence-bundle")
    sub.add_parser("lint-check")
    sub.add_parser("lint-update")
    sub.add_parser("lint-compare").add_argument("ref")
    sub.add_parser("hook").add_argument("name", choices=sorted(_hook.DECISIONS))
    return p


def _hard(findings, rule: str = _lint.RULE) -> int:
    for f in findings:
        print(f"{f.path}:{f.line}: [ERROR {f.rule}] {f.message}")
    print(f"[{rule}] {len(findings)} finding(s), level=error", file=sys.stderr)
    return 1 if findings else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.cmd in REPORTS:
        rule, run = REPORTS[args.cmd]
        return report(rule, run(), as_json=args.json)
    if args.cmd == "hook":
        event = json.loads(sys.stdin.read() or "{}")  # stx-allow: STX-IO006
        message = _hook.DECISIONS[args.name](event, dict(os.environ))
        if message:
            print(message, file=sys.stderr)
            return 2
        return 0
    if args.cmd == "build-snapshot":
        state = _build.snapshot()
        write_source(Path(args.file), json.dumps(state))  # stx-allow: STX-IO006
        print(
            f"[build-snapshot] {len(state) - 1} tracked files at {state['HEAD'][:12]}"
        )
        return 0
    if args.cmd == "build-compare":
        before = json.loads(read_source(Path(args.file)))  # stx-allow: STX-IO006
        deleted = _build.deletions(before)
        mutated = report(_build.RULE, _build.compare(before))
        return _hard(deleted, _build.DELETION_RULE) or mutated
    if args.cmd == "tracked-missing":
        return _hard(_build.missing_tracked(), _build.DELETION_RULE)
    if args.cmd == "paper-python":
        return _hard(_paper_python.check(), _paper_python.RULE)
    if args.cmd == "verify-paper":
        return _verify_paper.main(Path(args.file), as_json=args.json)
    if args.cmd == "evidence-bundle":
        return _hard(_bundle_fresh.check(), _bundle_fresh.RULE)
    if args.cmd == "lint-check":
        return _hard(_lint.check())
    if args.cmd == "lint-update":
        return _hard(_lint.update())
    return _hard(_lint.compare(args.ref))


if __name__ == "__main__":
    raise SystemExit(main())
