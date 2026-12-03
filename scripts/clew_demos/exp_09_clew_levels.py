#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_09_clew_levels.py

"""Experiment 09: Clew Verification Levels

Demonstrates three levels of Clew verification:
  Level 1 -- "Could be reproduced" (hash match on same machine)
  Level 2 -- "Has been reproduced" (cross-environment)
  Level 3 -- "DAG verification" (dependency tracking)
"""

import os
import sys

# Ensure scripts/ is on path for subpackage import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import json
from pathlib import Path

from exp_09_clew_levels.figures import generate_all
from exp_09_clew_levels.level1 import run_level1
from exp_09_clew_levels.level2 import run_level2
from exp_09_clew_levels.level3 import run_level3

# Repo-root anchor. NEVER count parent directories here -- the depth of this
# file is not a fact about the project, and a count that is right today writes
# to <repo>/scripts/data/ tomorrow while still printing PASS. The rule and the
# incident it comes from are documented in scripts/_shared/_paths.py.
# This block sits BELOW the import block on purpose: it mutates sys.path, so
# only the ONE import that depends on it may follow it.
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
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_09_clew_levels")
FIG_DIR = os.path.join(OUTPUT_DIR, "figures")


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(FIG_DIR, exist_ok=True)

    # Level 1
    level1_result, level1_details = run_level1(n_runs=3)
    with open(os.path.join(OUTPUT_DIR, "level1_hashes.json"), "w") as f:
        json.dump({"comparison": level1_result, "details": level1_details}, f, indent=2)
    print(f"\nLevel 1 saved: {OUTPUT_DIR}/level1_hashes.json")

    # Level 2
    level2_result, _ = run_level2()
    with open(os.path.join(OUTPUT_DIR, "level2_comparison.json"), "w") as f:
        json.dump(level2_result, f, indent=2, default=str)
    print(f"Level 2 saved: {OUTPUT_DIR}/level2_comparison.json")

    # Level 3
    level3_result, mermaid_code = run_level3()
    if mermaid_code:
        with open(os.path.join(OUTPUT_DIR, "level3_dag.mermaid"), "w") as f:
            f.write(mermaid_code)
        print(f"Mermaid DAG saved: {OUTPUT_DIR}/level3_dag.mermaid")

    l3_json = {k: v for k, v in level3_result.items() if k != "mermaid"}
    with open(os.path.join(OUTPUT_DIR, "level3_dag.json"), "w") as f:
        json.dump(l3_json, f, indent=2, default=str)

    # Figures
    generate_all(level1_result, level2_result, level3_result, FIG_DIR)

    # Summary
    summary = {
        "experiment": "exp_09_clew_levels",
        "description": "Three levels of Clew verification",
        "level1": {
            "name": "Could be reproduced (hash match)",
            "n_runs": level1_result.get("n_runs", 0),
            "all_match": level1_result.get("all_match", False),
            "n_files": len(level1_result.get("files", {})),
            "n_matching": sum(
                1 for v in level1_result.get("files", {}).values() if v.get("match")
            ),
        },
        "level2": {
            "name": "Has been reproduced (cross-environment)",
            "n_match": level2_result.get("n_match", 0),
            "n_differ": level2_result.get("n_differ", 0),
            "n_missing": level2_result.get("n_missing", 0),
            "host_env": level2_result.get("host_env", "unknown"),
        },
        "level3": {
            "name": "DAG verification (dependency tracking)",
            "chain_valid": level3_result.get("chain_valid", False),
            "n_steps": level3_result.get("n_steps", 0),
            "n_files": level3_result.get("n_files", 0),
        },
    }
    with open(os.path.join(OUTPUT_DIR, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)

    # Print summary
    print("\n" + "=" * 70)
    print("EXPERIMENT 09 -- CLEW VERIFICATION LEVELS -- SUMMARY")
    print("=" * 70)
    l1 = summary["level1"]
    print(
        f"\nLevel 1 (Hash Match): {l1['n_matching']}/{l1['n_files']} files match "
        f"across {l1['n_runs']} runs -- {'PASS' if l1['all_match'] else 'PARTIAL'}"
    )
    l2 = summary["level2"]
    print(
        f"Level 2 (Cross-Env):  {l2['n_match']} match, {l2['n_differ']} differ, "
        f"{l2['n_missing']} missing"
    )
    l3 = summary["level3"]
    print(
        f"Level 3 (DAG):        {l3['n_steps']} steps, {l3['n_files']} files, "
        f"chain {'VALID' if l3['chain_valid'] else 'BROKEN'}"
    )
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
