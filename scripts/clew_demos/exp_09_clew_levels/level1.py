#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_09_clew_levels/level1.py

"""Level 1: 'Could be reproduced' — Hash match on same machine."""

import shutil
import tempfile

from .helpers import find_session_outputs, run_script
from .templates import STEP1_GENERATE, STEP2_PROCESS, STEP3_VISUALIZE


def _run_single_pipeline(tmpdir):
    """Run the 3-step pipeline, return dict of {filename: hash} or None."""
    rc, _, stderr, _ = run_script(STEP1_GENERATE, tmpdir, "step1_generate.py")
    if rc != 0:
        return None, f"Step 1 failed: {stderr[-300:]}"

    outputs_1 = find_session_outputs(tmpdir)
    raw_info = outputs_1.get("raw_data.npy")
    if not raw_info:
        return None, "raw_data.npy not found"

    step2 = STEP2_PROCESS.format(input_path=raw_info["path"])
    rc, _, stderr, _ = run_script(step2, tmpdir, "step2_process.py")
    if rc != 0:
        return None, f"Step 2 failed: {stderr[-300:]}"

    outputs_2 = find_session_outputs(tmpdir)
    proc_info = outputs_2.get("processed_data.csv")
    if not proc_info:
        return None, "processed_data.csv not found"

    step3 = STEP3_VISUALIZE.format(
        raw_path=raw_info["path"],
        processed_path=proc_info["path"],
    )
    rc, _, stderr, _ = run_script(step3, tmpdir, "step3_visualize.py")
    if rc != 0:
        return None, f"Step 3 failed: {stderr[-300:]}"

    all_out = find_session_outputs(tmpdir)
    return {fn: info["hash"] for fn, info in sorted(all_out.items())}, None


def run_level1(n_runs=3):
    """Run pipeline n_runs times and compare all output hashes."""
    print("\n" + "=" * 70)
    print("LEVEL 1: 'Could be reproduced' -- Hash Match on Same Machine")
    print("=" * 70)

    all_run_hashes = []
    all_run_details = []

    for idx in range(n_runs):
        tmpdir = tempfile.mkdtemp(prefix=f"clew_l1_run{idx}_")
        try:
            print(f"\n--- Run {idx + 1}/{n_runs} ---")
            hashes, err = _run_single_pipeline(tmpdir)
            if hashes is None:
                print(f"  FAILED: {err}")
                all_run_hashes.append(None)
                all_run_details.append({"run": idx, "status": "failed", "error": err})
            else:
                for fn, h in sorted(hashes.items()):
                    print(f"  {fn}: {h}")
                all_run_hashes.append(hashes)
                all_run_details.append(
                    {"run": idx, "status": "success", "hashes": hashes}
                )
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # Compare
    successful = [h for h in all_run_hashes if h is not None]
    comparison = {"files": {}, "all_match": True, "n_runs": n_runs}

    if len(successful) < 2:
        comparison["all_match"] = False
        comparison["error"] = "fewer than 2 successful runs"
        print("\nERROR: Fewer than 2 successful runs.")
        return comparison, all_run_details

    all_fnames = sorted(set().union(*successful))
    for fname in all_fnames:
        file_hashes = [h[fname] for h in successful if fname in h]
        unique = set(file_hashes)
        match = len(unique) == 1
        if not match:
            comparison["all_match"] = False
        comparison["files"][fname] = {
            "match": match,
            "n_unique_hashes": len(unique),
            "hashes": list(unique),
            "present_in_n_runs": len(file_hashes),
        }
        tag = "MATCH" if match else f"DIFFER ({len(unique)} unique)"
        print(f"  {fname}: {tag}")

    n_match = sum(1 for v in comparison["files"].values() if v["match"])
    print(
        f"\nLevel 1 Result: {n_match}/{len(all_fnames)} files match "
        f"across {len(successful)} runs"
    )
    return comparison, all_run_details


# EOF
