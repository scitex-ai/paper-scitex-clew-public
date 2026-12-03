#!/usr/bin/env python3
"""Synthetic E5 workload, SciTeX form: combine every part summary into one total.

``plain/combine.py`` is the same computation without SciTeX (the E5 baseline).
"""

from pathlib import Path

import scitex as stx

HERE = Path(__file__).resolve().parent


@stx.session
def main(
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    parts = sorted((HERE / "calc_part_sum_out").glob("summary_*.json"))
    total, count = 0.0, 0
    for path in parts:
        summary = stx.io.load(str(path))
        total += float(summary["sum"])
        count += int(summary["count"])
    stx.io.save(
        {"parts": len(parts), "count": count, "sum": round(total, 6)}, "./total.json"
    )
    return 0


if __name__ == "__main__":
    main()
