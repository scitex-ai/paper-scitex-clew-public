#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_09_clew_levels/figures.py

"""Figure generation for EXP-09."""

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np


def generate_fig1_level1(level1_result, fig_dir):
    """Level 1: hash match heatmap."""
    files_data = level1_result.get("files", {})
    if not files_data:
        print("  Fig 1: no data")
        return

    fnames = sorted(files_data.keys())
    n = len(fnames)

    fig, ax = plt.subplots(figsize=(max(8, n * 1.5), 5))
    colors = ["#4ECDC4" if files_data[f]["match"] else "#FF6B6B" for f in fnames]
    ax.bar(range(n), [1] * n, color=colors, edgecolor="black", linewidth=0.5)
    ax.set_xticks(range(n))
    ax.set_xticklabels(fnames, rotation=45, ha="right", fontsize=9)
    ax.set_yticks([])
    n_runs = level1_result.get("n_runs", "?")
    ax.set_title(
        f"Level 1: Hash Match Across {n_runs} Runs (Same Machine)", fontsize=13
    )

    ax.legend(
        handles=[
            mpatches.Patch(color="#4ECDC4", label="Hash Match"),
            mpatches.Patch(color="#FF6B6B", label="Hash Differs"),
        ],
        loc="upper right",
    )

    for i, fname in enumerate(fnames):
        hashes = files_data[fname].get("hashes", [])
        if hashes:
            ax.text(
                i,
                0.5,
                hashes[0][:8] + "...",
                ha="center",
                va="center",
                fontsize=7,
                fontfamily="monospace",
                color="white",
                weight="bold",
            )

    fig.tight_layout()
    path = os.path.join(fig_dir, "fig_01_level1_match.png")
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"  Figure saved: {path}")


def generate_fig2_level2(level2_result, fig_dir):
    """Level 2: cross-environment comparison."""
    l2_files = level2_result.get("files", {})
    if not l2_files:
        print("  Fig 2: no data")
        return

    fnames = sorted(l2_files.keys())
    n = len(fnames)
    x = np.arange(n)
    w = 0.35

    fig, ax = plt.subplots(figsize=(max(8, n * 2), 6))
    h_col = ["#4ECDC4" if l2_files[f]["match"] else "#FFD93D" for f in fnames]
    v_col = ["#4ECDC4" if l2_files[f]["match"] else "#FF6B6B" for f in fnames]

    ax.bar(x - w / 2, [1] * n, w, color=h_col, edgecolor="black", linewidth=0.5)
    ax.bar(x + w / 2, [1] * n, w, color=v_col, edgecolor="black", linewidth=0.5)
    ax.set_xticks(x)
    ax.set_xticklabels(fnames, rotation=45, ha="right", fontsize=9)
    ax.set_yticks([])
    ax.set_title("Level 2: Cross-Environment Hash Comparison", fontsize=13)

    for i, fname in enumerate(fnames):
        info = l2_files[fname]
        hh = info.get("host_hash", "")
        hv = info.get("venv_hash", "")
        if hh:
            ax.text(
                x[i] - w / 2,
                0.5,
                hh[:6],
                ha="center",
                va="center",
                fontsize=6,
                fontfamily="monospace",
                color="black",
                weight="bold",
            )
        if hv:
            ax.text(
                x[i] + w / 2,
                0.5,
                hv[:6],
                ha="center",
                va="center",
                fontsize=6,
                fontfamily="monospace",
                color="black",
                weight="bold",
            )

    ax.legend(
        handles=[
            mpatches.Patch(color="#4ECDC4", label="Hash Match"),
            mpatches.Patch(color="#FFD93D", label="Differs (host)"),
            mpatches.Patch(color="#FF6B6B", label="Differs (venv)"),
        ],
        loc="upper right",
    )

    fig.tight_layout()
    path = os.path.join(fig_dir, "fig_02_level2_comparison.png")
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"  Figure saved: {path}")


def generate_fig3_dag(level3_result, fig_dir):
    """Level 3: DAG visualization."""
    chain = level3_result.get("chain", [])
    if not chain:
        print("  Fig 3: no data")
        return

    fig, ax = plt.subplots(figsize=(12, 7))
    ax.set_xlim(-1, 10)
    ax.set_ylim(-1, 8)
    ax.axis("off")
    ax.set_title("Level 3: Verification DAG -- Data Dependency Chain", fontsize=14)

    step_pos = {
        "step1_generate": (2, 6),
        "step2_process": (5, 4),
        "step3_visualize": (8, 2),
    }
    step_lbl = {
        "step1_generate": "Step 1\nGenerate\n(seed=42)",
        "step2_process": "Step 2\nProcess\n(window=15)",
        "step3_visualize": "Step 3\nVisualize\n(scatter+line)",
    }
    data_pos = {
        "raw_data.npy": (3.5, 5),
        "processed_data.csv": (6.5, 3),
        "stats.json": (5, 2.5),
        "pipeline_output.png": (8, 0.5),
    }
    edges = [
        ("step1_generate", "raw_data.npy"),
        ("raw_data.npy", "step2_process"),
        ("step2_process", "processed_data.csv"),
        ("step2_process", "stats.json"),
        ("raw_data.npy", "step3_visualize"),
        ("processed_data.csv", "step3_visualize"),
        ("step3_visualize", "pipeline_output.png"),
    ]

    all_pos = {**step_pos, **data_pos}
    for src, dst in edges:
        sx, sy = all_pos[src]
        dx, dy = all_pos[dst]
        ax.annotate(
            "",
            xy=(dx, dy),
            xytext=(sx, sy),
            arrowprops=dict(arrowstyle="->", color="#666666", lw=1.5),
        )

    valid = level3_result.get("chain_valid", False)
    for name, (x, y) in step_pos.items():
        color = "#FF6B6B" if valid else "#FFD93D"
        bbox = dict(
            boxstyle="round,pad=0.5", facecolor=color, edgecolor="black", linewidth=1.5
        )
        ax.text(
            x,
            y,
            step_lbl[name],
            ha="center",
            va="center",
            fontsize=9,
            fontweight="bold",
            bbox=bbox,
            color="white",
        )

    all_hashes = level3_result.get("all_hashes", {})
    for fname, (x, y) in data_pos.items():
        h = all_hashes.get(fname, "????????")[:8]
        bbox = dict(
            boxstyle="round,pad=0.4",
            facecolor="#4ECDC4",
            edgecolor="black",
            linewidth=1,
        )
        ax.text(
            x,
            y,
            f"{fname}\n{h}...",
            ha="center",
            va="center",
            fontsize=8,
            bbox=bbox,
            color="white",
            fontfamily="monospace",
        )

    status_color = "#4ECDC4" if valid else "#FF6B6B"
    status_text = "CHAIN VERIFIED" if valid else "CHAIN BROKEN"
    ax.text(
        5,
        7.5,
        status_text,
        ha="center",
        va="center",
        fontsize=16,
        fontweight="bold",
        color=status_color,
    )

    fig.tight_layout()
    path = os.path.join(fig_dir, "fig_03_dag_visualization.png")
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"  Figure saved: {path}")


def generate_all(level1_result, level2_result, level3_result, fig_dir):
    """Generate all three figures."""
    os.makedirs(fig_dir, exist_ok=True)
    generate_fig1_level1(level1_result, fig_dir)
    generate_fig2_level2(level2_result, fig_dir)
    generate_fig3_dag(level3_result, fig_dir)


# EOF
