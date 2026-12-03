#!/usr/bin/env python3
"""Probe: a project that is NOT a version-controlled repository.

The layout alone (config/ data/ scripts/) marks the project root: the session
config comes from config/, the data from data/, and both must be recorded as
in-project inputs (not external) although no .git exists."""

from pathlib import Path

import scitex as stx
import scitex_clew as clew

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "run_out" / "scaled.json"


@stx.session
def main(CONFIG=stx.INJECTED):
    df = stx.io.load(str(ROOT / "data" / "x.csv"))
    total = float(df["value"].sum()) * CONFIG.PARAMS.SCALE
    stx.io.save({"total": round(total, 6)}, "./scaled.json")
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(round(total, 6)),
        source_file=str(OUT),
        claim_id="probe_nonvcs_total",
        source_keys={".": "/total"},
    )
    return 0


if __name__ == "__main__":
    main()
