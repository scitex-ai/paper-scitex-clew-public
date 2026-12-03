#!/usr/bin/env python3
"""Probe step 2: the claim, computed from the KILLED run's output."""

from pathlib import Path

import scitex as stx
import scitex_clew as clew

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "02_report_out" / "report.json"


@stx.session
def main(CONFIG=stx.INJECTED):
    df = stx.io.load(str(ROOT / "scripts" / "01_partial_out" / "partial.csv"))
    total = int(df["xy"].sum())
    stx.io.save({"total": total}, "./report.json")
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(total),
        source_file=str(OUT),
        claim_id="probe_killed_run_total",
        source_keys={".": "/total"},
    )
    return 0


if __name__ == "__main__":
    main()
