"""CLI for this paper's private store.

python -m scripts._store check
    Exit 0 when SCITEX_STORE_DSN names a private store; exit 2 with the
    reason otherwise (unset, fleet-store-host, port 55432, no explicit
    host/port). ``make compile`` runs this first.

python -m scripts._store provision --socket DIR --port N --admin ROLE
    Idempotently provision the roles, the paper_scitex_clew database and
    every clew/writer Store in it (run as the private cluster's superuser).
"""

from __future__ import annotations

import argparse
import sys

from ._guard import UnsafeStoreError, check_environment


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m scripts._store")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="refuse a missing or fleet SCITEX_STORE_DSN")
    prov = sub.add_parser("provision", help="provision the private store")
    prov.add_argument("--socket", required=True, help="the cluster's socket dir")
    prov.add_argument("--port", type=int, required=True)
    prov.add_argument("--admin", required=True, help="the cluster's superuser")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.cmd == "check":
        try:
            where = check_environment()
        except UnsafeStoreError as exc:
            print(f"[store-guard] REFUSED: {exc}", file=sys.stderr)
            return 2
        print(f"[store-guard] private store: {where}")
        return 0
    from ._provision import provision

    try:
        ok = provision(args.socket, args.port, args.admin)
    except UnsafeStoreError as exc:
        print(f"[store-guard] REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
