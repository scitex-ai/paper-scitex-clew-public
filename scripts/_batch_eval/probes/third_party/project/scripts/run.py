#!/usr/bin/env python3
"""Probe: a computation through a THIRD-PARTY package (numpy, yaml) — the
slice must name the distributions a re-run needs."""

from pathlib import Path

import numpy as np
import scitex as stx
import scitex_clew as clew
import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "run_out" / "norm.json"


@stx.session
def main(CONFIG=stx.INJECTED):
    text = (ROOT / "data" / "params.yaml").read_text()
    params = yaml.safe_load(text)  # stx-allow: STX-IO010 (third-party probe)
    norm = float(np.linalg.norm(np.arange(1, 5) * params["k"]))
    stx.io.save({"norm": round(norm, 6)}, "./norm.json")
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(round(norm, 6)),
        source_file=str(OUT),
        claim_id="probe_third_party_norm",
        source_keys={".": "/norm"},
    )
    return 0


if __name__ == "__main__":
    main()
