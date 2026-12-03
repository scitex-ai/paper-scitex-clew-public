#!/usr/bin/env python3
"""Synthetic E5 project: register the two manuscript claims (verify-cost builds only).

``part_0000`` rests on the first part summary: its slice is one part run and
that part's inputs (N/K data files). ``total`` rests on the combined total: its
slice is every run and every data file. Reading the claimed value back is the
claim's own bookkeeping, not research I/O, so it is a plain read.
"""

import json
from pathlib import Path

import scitex_clew as clew

HERE = Path(__file__).resolve().parent
CLAIMS = {
    "part_0000": HERE / "calc_part_sum_out" / "summary_0000.json",
    "total": HERE / "calc_total_out" / "total.json",
}


def main() -> int:
    for claim_id, source in CLAIMS.items():
        value = json.loads(source.read_text())["sum"]  # stx-allow: STX-IO006
        clew.add_claim(
            "paper.tex",
            "statistic",
            claim_value=str(value),
            value=value,
            source_file=str(source),
            source_keys={".": "/sum"},
            claim_id=claim_id,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
