#!/usr/bin/env python3
"""Probe: project code loaded WITHOUT import — exec(open(p).read()),
runpy.run_path and spec_from_file_location + exec_module."""

import importlib.util
import runpy
from pathlib import Path

import scitex as stx
import scitex_clew as clew

LIB = Path(__file__).resolve().parents[1] / "lib"
OUT = Path(__file__).resolve().parent / "run_out" / "factors.json"


def _exec_source(path: Path) -> dict:
    ns: dict = {}
    # exec of a file's text: the code object is "<string>"
    exec(open(path).read(), ns)  # stx-allow: STX-PA002 (probe of exec capture)
    return ns


def _exec_module(path: Path):
    spec = importlib.util.spec_from_file_location("probe_scale", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # never put in sys.modules
    return module


@stx.session
def main(CONFIG=stx.INJECTED):
    base = _exec_source(LIB / "base.py")["BASE"]
    offset = runpy.run_path(str(LIB / "offset.py"))["OFFSET"]
    scale = _exec_module(LIB / "scale.py").SCALE
    value = (base + offset) * scale
    stx.io.save({"value": value}, "./factors.json")
    clew.add_claim(
        "paper.tex",
        "value",
        claim_value=str(value),
        source_file=str(OUT),
        claim_id="probe_exec_code_value",
        source_keys={".": "/value"},
    )
    return 0


if __name__ == "__main__":
    main()
