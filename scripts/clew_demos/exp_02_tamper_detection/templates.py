#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_02_tamper_detection/templates.py

"""Subprocess script templates for pipeline, hash collection, and verification."""

from .jax_fix import JAX_FIX_PREAMBLE

# ---------------------------------------------------------------------------
# Pipeline: runs under @stx.session to produce tracked outputs
# ---------------------------------------------------------------------------
PIPELINE_SCRIPT = (
    JAX_FIX_PREAMBLE
    + r"""
import json
import numpy as np
import pandas as pd
import scitex as stx

@stx.session
def main(
    seed=42,
    CONFIG=stx.INJECTED,
    plt=stx.INJECTED,
    logger=stx.INJECTED,
):
    rng = np.random.default_rng(seed)
    raw_data = rng.standard_normal((100, 5))
    stx.io.save(
        pd.DataFrame(raw_data, columns=[f"col_{i}" for i in range(5)]),
        "raw_data.csv",
    )
    processed = raw_data.copy()
    processed[:, 0] = np.cumsum(processed[:, 0])
    processed[:, 1] = np.abs(processed[:, 1])
    stx.io.save(
        pd.DataFrame(processed, columns=[f"proc_{i}" for i in range(5)]),
        "processed_data.csv",
    )
    summary = {
        "mean": float(processed.mean()),
        "std": float(processed.std()),
        "n_rows": int(processed.shape[0]),
        "n_cols": int(processed.shape[1]),
        "seed": seed,
    }
    stx.io.save(summary, "summary.json")

    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    axes[0].plot(processed[:, 0], label="cumsum(col_0)")
    axes[0].set_xyt("Sample", "Value", "Processed col_0")
    axes[1].hist(processed[:, 1], bins=20)
    axes[1].set_xyt("Value", "Count", "abs(col_1)")
    fig.tight_layout()
    stx.io.save(fig, "results_figure.png")

    stx.io.save(raw_data, "raw_data.npy")
    return 0

if __name__ == "__main__":
    main()
"""
)

# ---------------------------------------------------------------------------
# Hash collection: records ground truth hashes for all session files
# ---------------------------------------------------------------------------
COLLECT_HASHES_SCRIPT = (
    JAX_FIX_PREAMBLE
    + r"""
import json, os, sys
from scitex.clew import hash_file

def main():
    session_dir = sys.argv[1]
    output_json = sys.argv[2]
    files = []
    for root, dirs, filenames in os.walk(session_dir):
        for fname in sorted(filenames):
            full_path = os.path.join(root, fname)
            rel_path = os.path.relpath(full_path, session_dir)
            h = hash_file(full_path)
            files.append({
                "rel_path": rel_path,
                "hash": h,
                "size": os.path.getsize(full_path),
            })
    result = {"session_dir": session_dir, "n_files": len(files), "files": files}
    with open(output_json, "w") as f:
        json.dump(result, f, indent=2)
    print(f"Collected hashes for {len(files)} files")

if __name__ == "__main__":
    main()
"""
)

# ---------------------------------------------------------------------------
# Verification: compares current hashes to ground truth
# ---------------------------------------------------------------------------
HASH_VERIFY_SCRIPT = (
    JAX_FIX_PREAMBLE
    + r"""
import json, os, sys
from scitex.clew import hash_file

def main():
    hashes_json = sys.argv[1]
    session_dir = sys.argv[2]
    output_json = sys.argv[3]

    with open(hashes_json) as f:
        ground_truth = json.load(f)

    results = {
        "files": [],
        "tamper_detected": False,
        "n_mismatched": 0,
        "n_missing": 0,
        "n_verified": 0,
        "detection_method": "hash_comparison",
    }

    for entry in ground_truth["files"]:
        rel_path = entry["rel_path"]
        expected_hash = entry["hash"]
        full_path = os.path.join(session_dir, rel_path)

        if not os.path.exists(full_path):
            results["files"].append({
                "rel_path": rel_path,
                "status": "missing",
                "expected_hash": expected_hash,
                "current_hash": None,
            })
            results["n_missing"] += 1
            results["tamper_detected"] = True
        else:
            current_hash = hash_file(full_path)
            matches = current_hash[:len(expected_hash)] == expected_hash
            results["files"].append({
                "rel_path": rel_path,
                "status": "verified" if matches else "mismatch",
                "expected_hash": expected_hash,
                "current_hash": current_hash,
            })
            if matches:
                results["n_verified"] += 1
            else:
                results["n_mismatched"] += 1
                results["tamper_detected"] = True

    with open(output_json, "w") as fout:
        json.dump(results, fout, indent=2)
    print(json.dumps(results, indent=2))

if __name__ == "__main__":
    main()
"""
)

# EOF
