#!/usr/bin/env python3
"""Synthetic E5 workload, PLAIN form (no SciTeX): the baseline twin of ``scripts/calc_part_sum.py``.

Same inputs, same arithmetic, same output path as the SciTeX form writes
(``scripts/calc_part_sum_out/summary_<part>.json``); only the session, stx.io and Clew
recording are absent. Raw I/O is the point of this file.
"""

import argparse
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "scripts" / "calc_part_sum_out"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", type=int, default=0)
    ap.add_argument("--nparts", type=int, default=1)
    a = ap.parse_args()
    files = sorted((ROOT / "data").glob("f_*.npy"))
    lo = a.part * len(files) // a.nparts
    hi = (a.part + 1) * len(files) // a.nparts
    total, count = 0.0, 0
    for path in files[lo:hi]:
        arr = np.load(path)  # stx-allow: STX-IO002
        total += float(arr.sum())
        count += int(arr.size)
    summary = {"part": a.part, "files": hi - lo, "count": count, "sum": round(total, 6)}
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, indent=4)  # stx-allow: STX-IO006
    (OUT / f"summary_{a.part:04d}.json").write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
