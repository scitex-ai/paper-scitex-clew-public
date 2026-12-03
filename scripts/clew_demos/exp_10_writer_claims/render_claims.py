#!/usr/bin/env python3
"""Render the workspace's \\vclaim macros from the clew store (scitex-writer).

Usage: render_claims.py <writer-workspace>
"""

import argparse

import scitex_writer as sw


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace")
    args = parser.parse_args(argv)
    result = sw.claim.render(args.workspace)
    if not result["success"]:
        print(f"FAILED: {result.get('error')}")
        return 1
    print(f"rendered {result['claims_count']} claim(s) -> {result['rendered_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
