"""CLI: ``python -m scripts._self_proof receipt --run DIR --out DIR ...``.

Writes ``self-proof.json`` and ``self-proof.md`` into ``--out``, prints the
summary, and exits 0 only when the receipt's verdict is PASS.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ._receipt import render, write


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m scripts._self_proof")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("receipt", help="write the receipt for one self-proof run")
    r.add_argument("--run", required=True, type=Path)
    r.add_argument("--out", required=True, type=Path)
    for name in ("repo", "ref", "work", "store"):
        r.add_argument(f"--{name}", required=True)
    args = p.parse_args(argv)
    receipt = write(
        args.run,
        args.out,
        repo=args.repo,
        ref=args.ref,
        work=args.work,
        store=args.store,
    )
    sys.stdout.write(render(receipt))
    sys.stdout.write(f"[self-proof] receipt: {args.out / 'self-proof.json'}\n")
    return 0 if receipt["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
