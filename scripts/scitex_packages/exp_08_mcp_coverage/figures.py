#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-28 (ywatanabe)"
# File: scripts/exp_08_mcp_coverage/figures.py

"""Publication-quality figure generation for EXP-08."""

import os

import numpy as np
import pandas as pd

from .tools import WORKFLOW_STAGES

COLORS = [
    "#4ECDC4",
    "#FF6B6B",
    "#45B7D1",
    "#96CEB4",
    "#FFEAA7",
    "#DDA0DD",
    "#98D8C8",
    "#F7DC6F",
    "#BB8FCE",
    "#85C1E9",
    "#F1948A",
    "#82E0AA",
    "#F8C471",
    "#AED6F1",
    "#D5DBDB",
    "#A3E4D7",
    "#F5B7B1",
]

STAGE_COLORS = {
    "Data Acquisition": "#4ECDC4",
    "Analysis & Computation": "#FF6B6B",
    "Visualization": "#45B7D1",
    "Literature Review": "#96CEB4",
    "Manuscript Preparation": "#FFEAA7",
    "Reproducibility & Provenance": "#DDA0DD",
    "Collaboration & Deployment": "#98D8C8",
    "Project & Workflow": "#F7DC6F",
}


def _save(fig, path):
    """Save figure as PNG and PDF."""
    fig.savefig(path, dpi=200)
    fig.savefig(path.replace(".png", ".pdf"))
    print(f"Figure saved: {path}")


def plot_domain_bar(domain_counts, total_tools, fig_dir):
    """Horizontal bar chart: tools per domain."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 7))
    sorted_d = domain_counts.sort_values(ascending=True)
    y = np.arange(len(sorted_d))
    colors = [COLORS[i % len(COLORS)] for i in range(len(sorted_d))]
    bars = ax.barh(y, sorted_d.values, color=colors, edgecolor="white", lw=0.5)
    ax.set_yticks(y)
    ax.set_yticklabels(sorted_d.index, fontsize=10)
    ax.set_xlabel("Number of MCP Tools", fontsize=12)
    ax.set_title(
        f"SciTeX MCP Tool Distribution by Domain (N={total_tools})",
        fontsize=13,
        fontweight="bold",
    )
    for bar, val in zip(bars, sorted_d.values):
        ax.text(
            bar.get_width() + 0.5,
            bar.get_y() + bar.get_height() / 2,
            str(val),
            va="center",
            fontsize=9,
        )
    ax.set_xlim(0, sorted_d.values.max() * 1.15)
    fig.tight_layout()
    _save(fig, os.path.join(fig_dir, "fig_01_domain_bar.png"))
    plt.close(fig)


def plot_workflow_pie(stage_counts, total_tools, fig_dir):
    """Pie chart: workflow stage distribution."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 9))
    vals, labels, colors = [], [], []
    for stg in WORKFLOW_STAGES:
        cnt = stage_counts.get(stg, 0)
        if cnt > 0:
            vals.append(cnt)
            labels.append(f"{stg}\n({cnt})")
            colors.append(STAGE_COLORS.get(stg, "#CCCCCC"))
    _, texts, autotexts = ax.pie(
        vals,
        labels=labels,
        colors=colors,
        autopct=lambda p: f"{p:.1f}%",
        pctdistance=0.75,
        startangle=90,
        textprops={"fontsize": 9},
    )
    for at in autotexts:
        at.set_fontsize(8)
    ax.set_title(
        f"Workflow Stage Distribution ({total_tools} tools)",
        fontsize=13,
        fontweight="bold",
        pad=20,
    )
    fig.tight_layout()
    _save(fig, os.path.join(fig_dir, "fig_02_workflow_pie.png"))
    plt.close(fig)


def plot_coverage_heatmap(df, domain_counts, fig_dir):
    """Heatmap: workflow stage vs domain."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    all_doms = sorted(domain_counts.index)
    stages = list(WORKFLOW_STAGES.keys())
    matrix = np.zeros((len(stages), len(all_doms)))
    for i, stg in enumerate(stages):
        for j, dom in enumerate(all_doms):
            matrix[i, j] = len(
                df[(df["domain"] == dom) & (df["workflow_stage"] == stg)]
            )
    fig, ax = plt.subplots(figsize=(14, 6))
    masked = np.ma.masked_where(matrix == 0, matrix)
    cmap = plt.cm.YlOrRd.copy()
    cmap.set_bad(color="white")
    im = ax.imshow(masked, cmap=cmap, aspect="auto", interpolation="nearest")
    ax.set_xticks(np.arange(len(all_doms)))
    ax.set_xticklabels(all_doms, rotation=45, ha="right", fontsize=9)
    ax.set_yticks(np.arange(len(stages)))
    ax.set_yticklabels(stages, fontsize=10)
    for i in range(len(stages)):
        for j in range(len(all_doms)):
            v = int(matrix[i, j])
            if v > 0:
                ax.text(
                    j,
                    i,
                    str(v),
                    ha="center",
                    va="center",
                    fontsize=8,
                    color="white" if v > matrix.max() * 0.6 else "black",
                )
    ax.set_title("Workflow Stage vs Domain Heatmap", fontsize=13, fontweight="bold")
    fig.colorbar(im, ax=ax, shrink=0.8, label="Tool Count")
    fig.tight_layout()
    _save(fig, os.path.join(fig_dir, "fig_03_coverage_heatmap.png"))
    plt.close(fig)


def plot_stacked_stages(domain_counts, fig_dir):
    """Stacked bar: workflow stages broken by domain."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    stages = list(WORKFLOW_STAGES.keys())
    domain_set = set()
    for stg in stages:
        for dom in WORKFLOW_STAGES[stg]:
            if domain_counts.get(dom, 0) > 0:
                domain_set.add(dom)
    domain_list = sorted(domain_set)
    dcmap = {d: COLORS[i % len(COLORS)] for i, d in enumerate(domain_list)}

    fig, ax = plt.subplots(figsize=(12, 6))
    x = np.arange(len(stages))
    bottom = np.zeros(len(stages))
    for dom in domain_list:
        vals = np.array(
            [
                int(domain_counts.get(dom, 0)) if dom in WORKFLOW_STAGES[s] else 0
                for s in stages
            ],
            dtype=float,
        )
        ax.bar(
            x,
            vals,
            bottom=bottom,
            label=dom,
            color=dcmap[dom],
            edgecolor="white",
            lw=0.5,
        )
        bottom += vals
    ax.set_xticks(x)
    ax.set_xticklabels(stages, rotation=30, ha="right", fontsize=9)
    ax.set_ylabel("Number of Tools", fontsize=11)
    ax.set_title(
        "Tools per Workflow Stage (domain breakdown)", fontsize=13, fontweight="bold"
    )
    ax.legend(loc="upper right", fontsize=8, ncol=2, framealpha=0.9)
    fig.tight_layout()
    _save(fig, os.path.join(fig_dir, "fig_04_stacked_stages.png"))
    plt.close(fig)


# EOF
