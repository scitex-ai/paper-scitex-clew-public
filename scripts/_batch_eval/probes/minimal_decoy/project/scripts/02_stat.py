#!/usr/bin/env python3
"""Probe step 2: the claim. Reads the weighted signal AND a decoy table whose
content never reaches the claimed number (read, then discarded)."""

from pathlib import Path

import scitex as stx
import scitex_clew as clew

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "02_stat_out" / "stat.json"


@stx.session
def main(CONFIG=stx.INJECTED):
    clean = stx.io.load(str(ROOT / "scripts" / "01_prep_out" / "clean.csv"))
    decoy = stx.io.load(str(ROOT / "data" / "decoy.csv"))
    del decoy  # read but unused: by construction not necessary for the claim
    mean = round(float(clean["xw"].mean()), 6)
    stx.io.save({"mean": mean}, "./stat.json")
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(mean),
        source_file=str(OUT),
        claim_id="probe_minimal_decoy_mean",
        source_keys={".": "/mean"},
    )
    return 0


if __name__ == "__main__":
    main()
