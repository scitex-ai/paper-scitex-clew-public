#!/usr/bin/env python3
"""Probe: a project @session script that a NOTEBOOK runs with ``%run``.

The kernel, not ``python scripts/compute.py``, is the process: the record
must still name this script (and the notebook that ran it) as the code."""

from pathlib import Path

import scitex as stx
import scitex_clew as clew

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "run_total.json"


@stx.session
def main(CONFIG=stx.INJECTED):
    df = stx.io.load(str(ROOT / "data" / "x.csv"))
    total = round(float(df["value"].sum()) * 2, 6)
    stx.io.save({"total": total}, str(OUT))
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(total),
        source_file=str(OUT),
        claim_id="probe_nb_run_script_total",
        source_keys={".": "/total"},
    )
    return 0


if __name__ == "__main__":
    main()
