#!/usr/bin/env python3
"""Probe step 3: an unrelated analysis in the same project (no claim)."""

from pathlib import Path

import scitex as stx

ROOT = Path(__file__).resolve().parents[1]


@stx.session
def main(CONFIG=stx.INJECTED):
    df = stx.io.load(str(ROOT / "data" / "other.csv"))
    stx.io.save({"total": int(df["n"].sum())}, "./other_sum.json")
    return 0


if __name__ == "__main__":
    main()
