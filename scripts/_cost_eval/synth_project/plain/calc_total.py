#!/usr/bin/env python3
"""Synthetic E5 workload, PLAIN form (no SciTeX): the baseline twin of ``scripts/calc_total.py``.

Raw I/O is the point of this file: it is the no-SciTeX baseline.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "scripts" / "calc_total_out"


def main() -> int:
    parts = sorted((ROOT / "scripts" / "calc_part_sum_out").glob("summary_*.json"))
    total, count = 0.0, 0
    for path in parts:
        text = path.read_text()
        summary = json.loads(text)  # stx-allow: STX-IO006
        total += float(summary["sum"])
        count += int(summary["count"])
    out = {"parts": len(parts), "count": count, "sum": round(total, 6)}
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(out, indent=4)  # stx-allow: STX-IO006
    (OUT / "total.json").write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
