#!/usr/bin/env python3
"""Probe step 1: a run that is KILLED (SIGKILL) before its session closes.

It reads its input through stx.io, writes its output through stx.io, reads a
second file with plain ``open()``, and then dies as an OOM kill or a harness
timeout would: no exception handler, no atexit, no session close.
"""

import os
import signal
from pathlib import Path

import scitex as stx

ROOT = Path(__file__).resolve().parents[1]


@stx.session
def main(CONFIG=stx.INJECTED):
    df = stx.io.load(str(ROOT / "data" / "a.csv"))
    df["xy"] = df["x"] * df["y"]
    stx.io.save(df, "./partial.csv", index=False)
    side = ROOT / "data" / "b.csv"
    with open(side) as fh:  # stx-allow: STX-PA002 (probe of raw-open capture)
        fh.read()
    os.kill(os.getpid(), signal.SIGKILL)
    return 0


if __name__ == "__main__":
    main()
