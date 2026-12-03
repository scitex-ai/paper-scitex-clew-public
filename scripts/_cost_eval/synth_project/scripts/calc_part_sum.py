#!/usr/bin/env python3
"""Synthetic E5 workload, SciTeX form: sum one contiguous part of the input arrays.

``plain/part.py`` is the same computation without SciTeX (the E5 baseline).
"""

from pathlib import Path

import scitex as stx

ROOT = Path(__file__).resolve().parents[1]


@stx.session
def main(
    part: int = 0,
    nparts: int = 1,
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    files = sorted((ROOT / "data").glob("f_*.npy"))
    lo, hi = part * len(files) // nparts, (part + 1) * len(files) // nparts
    total, count = 0.0, 0
    for path in files[lo:hi]:
        arr = stx.io.load(str(path))
        total += float(arr.sum())
        count += int(arr.size)
    summary = {"part": part, "files": hi - lo, "count": count, "sum": round(total, 6)}
    stx.io.save(summary, f"./summary_{part:04d}.json")
    return 0


if __name__ == "__main__":
    main()
