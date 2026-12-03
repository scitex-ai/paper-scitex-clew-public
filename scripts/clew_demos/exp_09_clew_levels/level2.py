#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_09_clew_levels/level2.py

"""Level 2: 'Has been reproduced' -- Cross-environment comparison.

Runs the same pipeline in two completely independent temporary directories
(no shared file-system state) to demonstrate that output hashes are
reproducible across independent executions.
"""

import shutil
import sys
import tempfile

from .helpers import find_session_outputs, run_script
from .templates import STEP1_GENERATE, STEP2_PROCESS


def _run_pipeline(workdir, label=""):
    """Run steps 1-2 in workdir, return {fname: hash} or error dict."""
    rc, _, stderr, _ = run_script(STEP1_GENERATE, workdir, "step1_generate.py")
    if rc != 0:
        return {"error": f"{label} step 1 failed: {stderr[-300:]}"}

    outputs = find_session_outputs(workdir)
    raw_info = outputs.get("raw_data.npy")
    if not raw_info:
        return {"error": f"{label} raw_data.npy not found"}

    step2 = STEP2_PROCESS.format(input_path=raw_info["path"])
    rc, _, stderr, _ = run_script(step2, workdir, "step2_process.py")
    if rc != 0:
        return {"error": f"{label} step 2 failed: {stderr[-300:]}"}

    outputs = find_session_outputs(workdir)
    return {fn: info["hash"] for fn, info in sorted(outputs.items())}


def run_level2():
    """Run pipeline in two independent temp dirs and compare hashes."""
    print("\n" + "=" * 70)
    print("LEVEL 2: 'Has been reproduced' -- Cross-Environment Comparison")
    print("=" * 70)

    env_a_dir = tempfile.mkdtemp(prefix="clew_l2_envA_")
    env_b_dir = tempfile.mkdtemp(prefix="clew_l2_envB_")

    try:
        # Environment A
        print("\n--- Environment A (independent temp dir) ---")
        hashes_a = _run_pipeline(env_a_dir, label="envA")
        if "error" in hashes_a:
            print(f"  {hashes_a['error']}")
            return hashes_a, []
        print(f"  Env A: {len(hashes_a)} files")
        for fn, h in sorted(hashes_a.items()):
            print(f"    {fn}: {h}")

        # Environment B (completely separate temp dir, no shared state)
        print("\n--- Environment B (independent temp dir) ---")
        hashes_b = _run_pipeline(env_b_dir, label="envB")
        if "error" in hashes_b:
            print(f"  {hashes_b['error']}")
            return hashes_b, []
        print(f"  Env B: {len(hashes_b)} files")
        for fn, h in sorted(hashes_b.items()):
            print(f"    {fn}: {h}")

        # Compare
        print("\n--- Cross-environment comparison ---")
        all_files = sorted(set(list(hashes_a.keys()) + list(hashes_b.keys())))
        comparison = {
            "env_a": env_a_dir,
            "env_b": env_b_dir,
            "host_env": f"Python {sys.version.split()[0]}",
            "files": {},
            "n_match": 0,
            "n_differ": 0,
            "n_missing": 0,
        }
        for fname in all_files:
            h_a = hashes_a.get(fname)
            h_b = hashes_b.get(fname)
            if h_a and h_b:
                match = h_a == h_b
                comparison["files"][fname] = {
                    "host_hash": h_a,
                    "venv_hash": h_b,
                    "match": match,
                }
                key = "n_match" if match else "n_differ"
                comparison[key] += 1
                tag = "MATCH" if match else f"DIFFER ({h_a} vs {h_b})"
                print(f"  {fname}: {tag}")
            else:
                comparison["n_missing"] += 1
                comparison["files"][fname] = {
                    "host_hash": h_a,
                    "venv_hash": h_b,
                    "match": False,
                    "note": "missing in one env",
                }
                side = "B" if not h_b else "A"
                print(f"  {fname}: MISSING in env {side}")

        n_total = len(all_files)
        print(
            f"\nLevel 2 Result: {comparison['n_match']}/{n_total} match, "
            f"{comparison['n_differ']} differ, {comparison['n_missing']} missing"
        )
        return comparison, []

    finally:
        shutil.rmtree(env_a_dir, ignore_errors=True)
        shutil.rmtree(env_b_dir, ignore_errors=True)


# EOF
