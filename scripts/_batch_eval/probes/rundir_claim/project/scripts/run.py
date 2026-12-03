#!/usr/bin/env python3
"""Probe: a claim registered MID-SESSION on an output saved inside the
session's own run directory (RUNNING/<id>, moved to FINISHED_* at close)."""

from pathlib import Path

import scitex as stx
import scitex_clew as clew


@stx.session
def main(CONFIG=stx.INJECTED):
    out = Path(CONFIG["SDIR_RUN"]) / "summary.json"
    values = [2.5, 3.5, 6.0]
    mean = sum(values) / len(values)
    stx.io.save({"mean": mean}, str(out))
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(mean),
        source_file=str(out),
        claim_id="probe_rundir_mean",
        source_keys={".": "/mean"},
    )
    return 0


if __name__ == "__main__":
    main()
