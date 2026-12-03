#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_02_tamper_detection.py

"""Experiment 02: Tamper Detection Accuracy

Evaluates CLEW's ability to detect tampered intermediate results by
injecting controlled modifications and measuring detection rate.

Method
------
1. Create a pipeline: generate data -> process -> save results -> save figure
2. Run it once under @stx.session to establish ground-truth hashes
3. For each tamper type, modify one element and check if Clew detects it
4. Also test false positive rate with an untampered re-verification

Tamper types: data_1byte, data_1value, swap_file, code_modify,
              seed_change, env_version, no_tamper (false positive test)
"""

# JAX / TF circular import workaround (jax 0.7.1)
import os
import sys
import types

os.environ["JAX_PLATFORMS"] = ""
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
_jc = types.ModuleType("jax._src.clusters")


class _FC:
    pass


_jc.ClusterEnv = _FC
sys.modules["jax._src.clusters"] = _jc

# Ensure scripts/ is on path for package import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pathlib import Path  # noqa: E402

import pandas as pd
from exp_02_tamper_detection.analysis import (
    compute_summary,
    generate_figures,
    print_summary,
    save_json_summary,
)
from exp_02_tamper_detection.runner import run_all_trials

import scitex as stx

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
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_02_tamper_detection")


def main():
    """Run the tamper detection accuracy experiment."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    N_REPEATS = 5

    # Run all trials
    all_records = run_all_trials(n_repeats=N_REPEATS)

    # Save raw results
    df = pd.DataFrame(all_records)
    csv_path = os.path.join(OUTPUT_DIR, "raw_results.csv")
    stx.io.save(df, csv_path)
    print(f"\nRaw results saved: {csv_path}")

    # Compute and display summary
    summary_df, confusion, valid = compute_summary(df, OUTPUT_DIR)
    overall_accuracy = print_summary(summary_df, confusion, valid)

    # Generate figures
    generate_figures(summary_df, confusion, OUTPUT_DIR)

    # Save JSON summary
    save_json_summary(
        summary_df.to_dict("records"),
        confusion,
        valid,
        N_REPEATS,
        OUTPUT_DIR,
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
