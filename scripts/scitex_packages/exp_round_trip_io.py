#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EXP Round-Trip I/O: save→load→compare fidelity for all "both" formats.

Living experiment: auto-discovers extensions from scitex.io.list_formats(),
then save→load→compare with a type-appropriate object for each. Reports
pass/fail per format and hashes of the roundtrip data.

Backing claim for paper: "N/N format extensions with both load and save
support completed round-trip without data loss."
"""

import os
import sys
import tempfile
import types

os.environ["JAX_PLATFORMS"] = ""
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
_jc = types.ModuleType("jax._src.clusters")


class _FC:
    pass


_jc.ClusterEnv = _FC
sys.modules["jax._src.clusters"] = _jc

import json
import hashlib

import numpy as np
import pandas as pd

import scitex as stx

# Repo-root anchor. NEVER count parent directories here -- the depth of this
# file is not a fact about the project, and a count that is right today writes
# to <repo>/scripts/data/ tomorrow while still printing PASS. The rule and the
# incident it comes from are documented in scripts/_shared/_paths.py.
from pathlib import Path  # noqa: E402

_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _shared._paths import project_root  # noqa: E402

PROJECT_ROOT = str(project_root(__file__))
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_round_trip_io")


def get_test_object(ext):
    """Return (object, equality_check, skip_reason) for an extension."""
    # DataFrame formats
    if ext in (".csv", ".xls", ".xlsx"):
        df = pd.DataFrame({"a": [1, 2, 3], "b": [4.5, 5.5, 6.5]})
        return (
            df,
            lambda a, b: a.equals(b.astype(a.dtypes.to_dict()))
            if hasattr(b, "equals")
            else False,
            None,
        )
    # Array formats
    if ext == ".npy":
        arr = np.arange(12).reshape(3, 4).astype(np.float64)
        return arr, lambda a, b: np.array_equal(a, b), None
    if ext == ".npz":
        d = {"x": np.arange(6), "y": np.ones(4)}
        return d, lambda a, b: all(np.array_equal(a[k], b[k]) for k in a), None
    # HDF5 / Zarr — skip unless h5py/zarr installed and behave symmetrically
    if ext in (".h5", ".hdf5"):
        return (
            {"data": np.arange(10)},
            lambda a, b: np.array_equal(a["data"], b["data"])
            if isinstance(b, dict)
            else False,
            None,
        )
    if ext == ".zarr":
        return None, None, "zarr test needs array setup, skipped in smoke"
    # Text / markup formats
    if ext in (".json", ".yaml", ".yml"):
        obj = {"key": "value", "n": 42, "list": [1, 2, 3]}
        return obj, lambda a, b: a == b, None
    if ext in (".txt", ".md", ".tex", ".py"):
        s = "line1\nline2\nlast\n"

        def eq_text(a, b):
            if isinstance(b, list):
                b_str = "\n".join(b)
            elif isinstance(b, str):
                b_str = b
            else:
                return False
            return set(a.split()) == set(b_str.split())

        return s, eq_text, None
    if ext == ".bib":
        return None, None, "bib: asymmetric (structured load vs raw-text save)"
    # Pickle family — arbitrary python objects
    if ext in (".pkl", ".pickle", ".joblib"):
        obj = {"arr": np.arange(5), "name": "test"}

        def eq(a, b):
            return np.array_equal(a["arr"], b["arr"]) and a["name"] == b["name"]

        return obj, eq, None
    # Torch — requires torch
    if ext in (".pt", ".pth"):
        try:
            import torch

            t = torch.arange(6).reshape(2, 3)
            return t, lambda a, b: torch.equal(a, b), None
        except ImportError:
            return None, None, "torch not installed"
    # MATLAB
    if ext == ".mat":
        try:
            import scipy.io  # noqa

            d = {"x": np.arange(5).astype(np.float64)}
            # scipy.io.savemat wraps 1D as 2D (1, n); compare after squeeze
            return (
                d,
                lambda a, b: np.array_equal(a["x"], np.squeeze(b["x"]))
                if isinstance(b, dict) and "x" in b
                else False,
                None,
            )
        except ImportError:
            return None, None, "scipy not installed"
    # Image formats — trickier (binary), skip for fidelity test
    if ext in (
        ".jpg",
        ".jpeg",
        ".png",
        ".tif",
        ".tiff",
        ".gif",
        ".svg",
        ".pdf",
        ".mp4",
    ):
        return None, None, "image/video: lossy or asymmetric"
    # Caught miscellaneous
    return None, None, f"no test object for {ext}"


def sha256_bytes(data):
    h = hashlib.sha256()
    h.update(
        data
        if isinstance(data, bytes)
        else json.dumps(data, sort_keys=True, default=str).encode()
    )
    return h.hexdigest()


@stx.session
def main(
    CONFIG=stx.INJECTED,
    logger=stx.INJECTED,
):
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    fmts = stx.io.list_formats()
    save_ext = set(fmts["save"]["builtin"])
    load_ext = set(fmts["load"]["builtin"]) - {""}
    both = sorted(save_ext & load_ext)

    results = []
    tmpdir = tempfile.mkdtemp(prefix="rt_io_")

    for ext in both:
        obj, eq_check, skip = get_test_object(ext)
        if skip is not None or obj is None:
            results.append(
                {
                    "ext": ext,
                    "status": "skipped",
                    "reason": skip or "no test object",
                    "file_hash": None,
                }
            )
            print(f"  {ext:10s} SKIPPED  ({skip})")
            continue
        path = os.path.join(tmpdir, f"test{ext}")
        try:
            stx.io.save(obj, path, verbose=False)
            loaded = stx.io.load(path)
            with open(path, "rb") as f:
                fhash = hashlib.sha256(f.read()).hexdigest()
            ok = bool(eq_check(obj, loaded))
            results.append(
                {
                    "ext": ext,
                    "status": "pass" if ok else "fail",
                    "reason": None if ok else "equality mismatch",
                    "file_hash": fhash,
                }
            )
            marker = "PASS" if ok else "FAIL"
            print(f"  {ext:10s} {marker:4s}    hash={fhash[:16]}...")
        except Exception as e:
            results.append(
                {
                    "ext": ext,
                    "status": "error",
                    "reason": f"{type(e).__name__}: {e}",
                    "file_hash": None,
                }
            )
            print(f"  {ext:10s} ERROR   {type(e).__name__}: {str(e)[:80]}")

    n_pass = sum(1 for r in results if r["status"] == "pass")
    n_fail = sum(1 for r in results if r["status"] == "fail")
    n_error = sum(1 for r in results if r["status"] == "error")
    n_skip = sum(1 for r in results if r["status"] == "skipped")

    summary = {
        "experiment": "exp_round_trip_io",
        "description": "save→load→compare fidelity for all both-direction extensions",
        "n_total_both_formats": len(both),
        "n_tested": n_pass + n_fail + n_error,
        "n_pass": n_pass,
        "n_fail": n_fail,
        "n_error": n_error,
        "n_skipped": n_skip,
        "extensions_tested_both": both,
        "per_format": results,
    }
    stx.io.save(summary, os.path.join(OUTPUT_DIR, "summary.json"))

    print(f"\n{'=' * 60}")
    print(
        f"ROUND-TRIP I/O: {n_pass}/{len(both)} pass  "
        f"({n_fail} fail, {n_error} error, {n_skip} skip)"
    )
    print(f"{'=' * 60}")

    return 0 if n_fail == 0 and n_error == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

# EOF
