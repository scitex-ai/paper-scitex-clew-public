#!/usr/bin/env python3
"""Probe: a @session script that reads an outside-project file that is gone at verify time."""

import csv
from pathlib import Path

import scitex as stx
import scitex_clew as clew

#: Shared data the project does not own (placed by the probe harness).
EXTERNAL = Path("/home/agent/shared/table.csv")
OUT = Path(__file__).resolve().parent / "run_out" / "total.json"


@stx.session
def main(CONFIG=stx.INJECTED):
    # raw open(): the unconscious-capture path is what this probe measures
    with open(EXTERNAL) as fh:  # stx-allow: STX-PA002 (probe of raw-open capture)
        total = sum(int(row["n"]) for row in csv.DictReader(fh))
    stx.io.save({"total": total}, "./total.json")
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(total),
        source_file=str(OUT),
        claim_id="probe_external_missing_total",
        source_keys={".": "/total"},
    )
    return 0


if __name__ == "__main__":
    main()
