#!/usr/bin/env python3
"""Probe step 1: weight the signal; also write a side summary nobody reads."""

from pathlib import Path

import scitex as stx

ROOT = Path(__file__).resolve().parents[1]


@stx.session
def main(CONFIG=stx.INJECTED):
    df = stx.io.load(str(ROOT / "data" / "signal.csv"))
    df["xw"] = df["x"] * df["w"]
    stx.io.save(df, "./clean.csv", index=False)
    # a sibling output on no path to the claim (dropped at level 1)
    stx.io.save({"n_rows": len(df)}, "./summary.json")
    return 0


if __name__ == "__main__":
    main()
