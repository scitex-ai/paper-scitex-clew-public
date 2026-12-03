#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_01_clew_overhead.py

"""Experiment 01: CLEW Overhead Measurement

Measures the computational overhead introduced by @stx.session (CLEW
provenance tracking) compared to running the same pipeline as a plain
function.

Method
------
Each trial runs as a separate subprocess to get clean timing.
For each workload size (number of numpy arrays processed):
  - WITH @stx.session: full decorator pipeline
  - WITHOUT decorator: plain function doing the same work
Overhead = session_wall_time - plain_wall_time

The JAX 0.7.1 circular import bug is worked around by pre-loading
the clusters module before tensorflow triggers the problematic import.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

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
from _shared._subenv import child_env  # noqa: E402

#: What a SciTeX demo pipeline needs from the caller besides the base
#: allowlist (scripts/_shared/_subenv.py): its store/state and interpreter
#: setup, and the JAX/TF workaround this process sets at import.
_CHILD_ENV_NAMES = (
    "SCITEX_STORE_DSN",
    "SCITEX_DIR",
    "VIRTUAL_ENV",
    "PYTHONPATH",
    "JAX_PLATFORMS",
    "TF_CPP_MIN_LOG_LEVEL",
    "XDG_CACHE_HOME",
    "MPLCONFIGDIR",
)

# ---------------------------------------------------------------------------
# Preamble that fixes JAX circular import (jax 0.7.1 + tensorflow compat)
# ---------------------------------------------------------------------------
JAX_FIX_PREAMBLE = """
import os, sys, types
os.environ['JAX_PLATFORMS'] = ''
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'
_jc = types.ModuleType('jax._src.clusters')
class _FC:
    pass
_jc.ClusterEnv = _FC
sys.modules['jax._src.clusters'] = _jc
"""

# ---------------------------------------------------------------------------
# Worker script templates
# ---------------------------------------------------------------------------
SESSION_SCRIPT_TEMPLATE = (
    JAX_FIX_PREAMBLE
    + r"""
import time, numpy as np, pandas as pd
import scitex as stx

@stx.session
def main(
    workload_size={workload_size},
    CONFIG=stx.INJECTED,
    plt=stx.INJECTED,
    logger=stx.INJECTED,
):
    t0 = time.perf_counter()
    rng = np.random.default_rng(42)
    results = []
    for i in range(workload_size):
        arr = rng.standard_normal(100)
        results.append({{"idx": i, "mean": float(arr.mean()), "std": float(arr.std())}})
    df = pd.DataFrame(results)
    stx.io.save(df, "results.csv")
    elapsed = time.perf_counter() - t0
    with open("{timing_file}", "w") as f:
        f.write(str(elapsed))
    return 0

if __name__ == "__main__":
    main()
"""
)

PLAIN_SCRIPT_TEMPLATE = r"""
import os, time, numpy as np, pandas as pd

def main(workload_size={workload_size}, output_dir="{output_dir}"):
    t0 = time.perf_counter()
    rng = np.random.default_rng(42)
    results = []
    for i in range(workload_size):
        arr = rng.standard_normal(100)
        results.append({{"idx": i, "mean": float(arr.mean()), "std": float(arr.std())}})
    df = pd.DataFrame(results)
    df.to_csv(os.path.join(output_dir, "results.csv"), index=False)
    elapsed = time.perf_counter() - t0
    with open("{timing_file}", "w") as f:
        f.write(str(elapsed))

if __name__ == "__main__":
    main()
"""


def run_trial(script_content, workdir, script_name):
    """Run a single trial as a subprocess, return (wall_time, inner_time, rc, stderr)."""
    script_path = os.path.join(workdir, script_name)
    with open(script_path, "w") as f:
        f.write(script_content)

    timing_file = os.path.join(workdir, "inner_time.txt")

    t0 = time.perf_counter()
    result = subprocess.run(
        [sys.executable, script_path],
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=300,
        env=child_env(*_CHILD_ENV_NAMES),
    )
    wall_time = time.perf_counter() - t0

    inner_time = None
    if os.path.exists(timing_file):
        with open(timing_file) as f:
            inner_time = float(f.read().strip())

    return wall_time, inner_time, result.returncode, result.stderr


def main():
    """Run the overhead benchmark experiment."""

    WORKLOAD_SIZES = [10, 100, 1000, 10000]
    N_TRIALS = 20
    PROJECT_ROOT = str(project_root(__file__))
    OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_01_clew_overhead")
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    all_records = []

    for ws in WORKLOAD_SIZES:
        print(f"\n{'=' * 60}")
        print(f"Workload size: {ws}")
        print(f"{'=' * 60}")

        for trial in range(N_TRIALS):
            for condition in ["session", "plain"]:
                tmpdir = tempfile.mkdtemp(prefix=f"clew_{condition}_{ws}_")
                timing_file = os.path.join(tmpdir, "inner_time.txt")
                try:
                    if condition == "session":
                        script = SESSION_SCRIPT_TEMPLATE.format(
                            workload_size=ws,
                            timing_file=timing_file,
                        )
                    else:
                        script = PLAIN_SCRIPT_TEMPLATE.format(
                            workload_size=ws,
                            output_dir=tmpdir,
                            timing_file=timing_file,
                        )

                    wall_time, inner_time, rc, stderr = run_trial(
                        script, tmpdir, f"trial_{condition}.py"
                    )

                    record = {
                        "workload_size": ws,
                        "trial": trial,
                        "condition": condition,
                        "wall_time_s": wall_time,
                        "inner_time_s": inner_time,
                        "exit_code": rc,
                    }
                    all_records.append(record)

                    status = "OK" if rc == 0 else f"FAIL(rc={rc})"
                    inner_str = f"{inner_time:.3f}" if inner_time else "N/A"
                    print(
                        f"  [{condition:>7}] trial {trial:2d}  "
                        f"wall={wall_time:.3f}s  inner={inner_str}s  "
                        f"{status}"
                    )

                    if rc != 0 and stderr:
                        err_lines = stderr.strip().split("\n")
                        print(f"           ERROR: {err_lines[-1][:120]}")

                finally:
                    shutil.rmtree(tmpdir, ignore_errors=True)

    # -----------------------------------------------------------------------
    # Save raw data
    # -----------------------------------------------------------------------
    df = pd.DataFrame(all_records)
    csv_path = os.path.join(OUTPUT_DIR, "raw_timings.csv")
    df.to_csv(csv_path, index=False)
    print(f"\nRaw data saved to: {csv_path}")

    # -----------------------------------------------------------------------
    # Compute statistics
    # -----------------------------------------------------------------------
    stats_records = []
    for ws in WORKLOAD_SIZES:
        session_ok = df[
            (df["workload_size"] == ws)
            & (df["condition"] == "session")
            & (df["exit_code"] == 0)
        ]
        plain_ok = df[
            (df["workload_size"] == ws)
            & (df["condition"] == "plain")
            & (df["exit_code"] == 0)
        ]

        s_wall = session_ok["wall_time_s"]
        p_wall = plain_ok["wall_time_s"]
        s_inner = session_ok["inner_time_s"].dropna()
        p_inner = plain_ok["inner_time_s"].dropna()

        if len(s_wall) == 0 or len(p_wall) == 0:
            print(f"\nWARNING: No successful trials for workload_size={ws}")
            continue

        s_med = s_wall.median()
        s_q1, s_q3 = s_wall.quantile(0.25), s_wall.quantile(0.75)
        p_med = p_wall.median()
        p_q1, p_q3 = p_wall.quantile(0.25), p_wall.quantile(0.75)

        overhead_s = s_med - p_med
        overhead_pct = (overhead_s / p_med) * 100 if p_med > 0 else float("inf")

        # Also compute inner time stats (actual workload only)
        si_med = s_inner.median() if len(s_inner) > 0 else None
        pi_med = p_inner.median() if len(p_inner) > 0 else None

        stats_records.append(
            {
                "workload_size": ws,
                "session_wall_median_s": s_med,
                "session_wall_iqr_s": s_q3 - s_q1,
                "plain_wall_median_s": p_med,
                "plain_wall_iqr_s": p_q3 - p_q1,
                "session_inner_median_s": si_med,
                "plain_inner_median_s": pi_med,
                "overhead_s": overhead_s,
                "overhead_ms": overhead_s * 1000,
                "overhead_pct": overhead_pct,
                "n_session_ok": len(s_wall),
                "n_plain_ok": len(p_wall),
            }
        )

    stats_df = pd.DataFrame(stats_records)
    stats_path = os.path.join(OUTPUT_DIR, "overhead_stats.csv")
    stats_df.to_csv(stats_path, index=False)
    print(f"Statistics saved to: {stats_path}")

    # Print summary table
    print(f"\n{'=' * 80}")
    print("OVERHEAD SUMMARY (median wall-clock time)")
    print(f"{'=' * 80}")
    print(
        f"{'Workload':>10} | {'Session (s)':>12} | {'Plain (s)':>12} | "
        f"{'Overhead (ms)':>14} | {'Overhead (%)':>12} | {'N_ok':>5}"
    )
    print("-" * 80)
    for _, row in stats_df.iterrows():
        print(
            f"{int(row['workload_size']):>10} | "
            f"{row['session_wall_median_s']:>12.3f} | "
            f"{row['plain_wall_median_s']:>12.3f} | "
            f"{row['overhead_ms']:>14.1f} | "
            f"{row['overhead_pct']:>11.1f}% | "
            f"{int(row['n_session_ok']):>2}/{int(row['n_plain_ok']):>2}"
        )
    print(f"{'=' * 80}")

    # -----------------------------------------------------------------------
    # Generate figures
    # -----------------------------------------------------------------------
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig_dir = os.path.join(OUTPUT_DIR, "figures")
    os.makedirs(fig_dir, exist_ok=True)

    # --- Figure 1: Box plot of wall times per condition & workload ---
    n_ws = len(WORKLOAD_SIZES)
    fig, axes = plt.subplots(1, n_ws, figsize=(4 * n_ws, 5), sharey=False)
    if n_ws == 1:
        axes = [axes]
    for ax, ws in zip(axes, WORKLOAD_SIZES):
        s_data = df[
            (df["workload_size"] == ws)
            & (df["condition"] == "session")
            & (df["exit_code"] == 0)
        ]["wall_time_s"].values
        p_data = df[
            (df["workload_size"] == ws)
            & (df["condition"] == "plain")
            & (df["exit_code"] == 0)
        ]["wall_time_s"].values
        if len(p_data) > 0 and len(s_data) > 0:
            bp = ax.boxplot(
                [p_data, s_data],
                labels=["Plain", "@stx.session"],
                widths=0.6,
                patch_artist=True,
            )
            bp["boxes"][0].set_facecolor("#4ECDC4")
            bp["boxes"][1].set_facecolor("#FF6B6B")
        ax.set_title(f"N={ws}")
        ax.set_ylabel("Wall time (s)")
    fig.suptitle("Wall-Clock Time: Plain vs @stx.session", fontsize=14)
    fig.tight_layout()
    boxplot_path = os.path.join(fig_dir, "fig_01_boxplot_times.png")
    fig.savefig(boxplot_path, dpi=150)
    plt.close(fig)
    print(f"Figure saved: {boxplot_path}")

    # --- Figure 2: Bar chart of relative overhead (%) ---
    if len(stats_df) > 0:
        fig, ax = plt.subplots(figsize=(8, 5))
        x = np.arange(len(stats_df))
        bars = ax.bar(x, stats_df["overhead_pct"].values, color="#FF6B6B", alpha=0.8)
        ax.set_xticks(x)
        ax.set_xticklabels([str(int(v)) for v in stats_df["workload_size"].values])
        ax.set_xlabel("Workload Size (number of arrays)")
        ax.set_ylabel("Overhead (%)")
        ax.set_title("Relative Overhead of @stx.session")
        for bar, val in zip(bars, stats_df["overhead_pct"].values):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height() + max(abs(val) * 0.02, 0.5),
                f"{val:.1f}%",
                ha="center",
                va="bottom",
                fontsize=10,
            )
        fig.tight_layout()
        bar_path = os.path.join(fig_dir, "fig_02_overhead_pct.png")
        fig.savefig(bar_path, dpi=150)
        plt.close(fig)
        print(f"Figure saved: {bar_path}")

    # --- Figure 3: Scatter plot of workload size vs absolute overhead (ms) ---
    if len(stats_df) > 0:
        fig, ax = plt.subplots(figsize=(8, 5))
        ax.scatter(
            stats_df["workload_size"],
            stats_df["overhead_ms"],
            s=100,
            color="#FF6B6B",
            edgecolors="black",
            zorder=5,
        )
        ax.plot(
            stats_df["workload_size"],
            stats_df["overhead_ms"],
            "--",
            color="#999999",
            alpha=0.6,
        )
        ax.set_xscale("log")
        ax.set_xlabel("Workload Size")
        ax.set_ylabel("Overhead (ms)")
        ax.set_title("Absolute Overhead of @stx.session vs Workload Size")
        ax.grid(True, alpha=0.3)
        fig.tight_layout()
        scatter_path = os.path.join(fig_dir, "fig_03_overhead_ms.png")
        fig.savefig(scatter_path, dpi=150)
        plt.close(fig)
        print(f"Figure saved: {scatter_path}")

    # Save summary JSON
    summary = {
        "experiment": "exp_01_clew_overhead",
        "n_trials": N_TRIALS,
        "workload_sizes": WORKLOAD_SIZES,
        "jax_workaround": "monkey-patched jax._src.clusters to avoid circular import (jax 0.7.1 bug)",
        "results": stats_records,
    }
    json_path = os.path.join(OUTPUT_DIR, "summary.json")
    with open(json_path, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Summary JSON saved to: {json_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
