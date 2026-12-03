#!/usr/bin/env python3
"""Probe: inputs opened THROUGH symlinks the project holds (made by the probe
harness from probe.json): a relative dir link, an absolute file link, a
symlinked config dir opened by a relative path, and a chain of links."""

from pathlib import Path

import scitex as stx
import scitex_clew as clew

OUT = Path(__file__).resolve().parent / "run_out" / "counts.json"

#: Opened relative to the cwd (/work/project), exactly as written.
VIA = {
    "relative_dir": "alias/x.csv",  # alias -> data
    "absolute_file": "c.yaml",  # c.yaml -> /work/project/config/c.yaml
    "linked_subdir": "sub/config/c.yaml",  # sub/config -> ../config
    "chain": "a/x.csv",  # a -> b -> data
}


@stx.session
def main(CONFIG=stx.INJECTED):
    counts = {}
    for name, path in VIA.items():
        with open(path) as fh:  # stx-allow: STX-PA002 (probe of raw-open capture)
            counts[name] = len(fh.read().splitlines())
    counts["total"] = sum(counts.values())
    stx.io.save(counts, "./counts.json")
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(counts["total"]),
        source_file=str(OUT),
        claim_id="probe_symlinks_total",
        source_keys={".": "/total"},
    )
    return 0


if __name__ == "__main__":
    main()
