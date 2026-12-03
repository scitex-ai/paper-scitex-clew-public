#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_02_tamper_detection/analysis.py

"""Compute statistics and generate figures from trial results."""

import json
import os

import numpy as np
import pandas as pd

from .tampers import TAMPER_TYPES


def compute_summary(df, output_dir):
    """Compute per-tamper-type summary statistics. Returns (summary_df, confusion)."""
    valid = df[df["tamper_applied"] == True].copy()  # noqa: E712
    if len(valid) == 0:
        raise RuntimeError("No valid trials completed")

    summary_records = []
    for ttype in TAMPER_TYPES:
        subset = valid[valid["tamper_type"] == ttype]
        if len(subset) == 0:
            continue
        n_trials = len(subset)
        n_detected = int(subset["tamper_detected"].sum())
        n_correct = int(subset["correct"].sum())
        summary_records.append(
            {
                "tamper_type": ttype,
                "expected": "tamper" if ttype != "no_tamper" else "clean",
                "n_trials": n_trials,
                "n_detected_as_tampered": n_detected,
                "n_detected_as_clean": n_trials - n_detected,
                "detection_rate": n_detected / n_trials,
                "accuracy": n_correct / n_trials,
                "avg_detection_time_s": subset["detection_time_s"].mean(),
            }
        )

    summary_df = pd.DataFrame(summary_records)
    summary_df.to_csv(os.path.join(output_dir, "detection_summary.csv"), index=False)

    # Confusion matrix values
    tamper_rows = valid[valid["tamper_type"] != "no_tamper"]
    clean_rows = valid[valid["tamper_type"] == "no_tamper"]
    tp = int(tamper_rows["tamper_detected"].sum()) if len(tamper_rows) > 0 else 0
    fn = int(len(tamper_rows) - tp) if len(tamper_rows) > 0 else 0
    fp = int(clean_rows["tamper_detected"].sum()) if len(clean_rows) > 0 else 0
    tn = int(len(clean_rows) - fp) if len(clean_rows) > 0 else 0

    confusion = {
        "true_positive": tp,
        "false_negative": fn,
        "false_positive": fp,
        "true_negative": tn,
        "sensitivity": tp / (tp + fn) if (tp + fn) > 0 else None,
        "specificity": tn / (tn + fp) if (tn + fp) > 0 else None,
        "precision": tp / (tp + fp) if (tp + fp) > 0 else None,
        "accuracy": (tp + tn) / (tp + tn + fp + fn)
        if (tp + tn + fp + fn) > 0
        else None,
    }

    return summary_df, confusion, valid


def print_summary(summary_df, confusion, valid):
    """Print results to stdout."""
    print(f"\n{'=' * 85}")
    print("TAMPER DETECTION SUMMARY")
    print(f"{'=' * 85}")
    print(
        f"{'Tamper Type':<16} | {'Expected':>8} | {'Trials':>6} | "
        f"{'Detected':>8} | {'Clean':>5} | {'Accuracy':>8} | {'Time(s)':>8}"
    )
    print("-" * 85)
    for _, row in summary_df.iterrows():
        print(
            f"{row['tamper_type']:<16} | {row['expected']:>8} | "
            f"{int(row['n_trials']):>6} | "
            f"{int(row['n_detected_as_tampered']):>8} | "
            f"{int(row['n_detected_as_clean']):>5} | "
            f"{row['accuracy']:>7.1%} | "
            f"{row['avg_detection_time_s']:>8.3f}"
        )
    print(f"{'=' * 85}")

    tamper_rows = valid[valid["tamper_type"] != "no_tamper"]
    clean_rows = valid[valid["tamper_type"] == "no_tamper"]
    if len(tamper_rows) > 0:
        tpr = tamper_rows["tamper_detected"].sum() / len(tamper_rows)
        print(f"\nTrue Positive Rate (sensitivity):  {tpr:.1%}")
    if len(clean_rows) > 0:
        fpr = clean_rows["tamper_detected"].sum() / len(clean_rows)
        print(f"True Negative Rate (specificity):  {1.0 - fpr:.1%}")
        print(f"False Positive Rate:               {fpr:.1%}")

    overall = valid["correct"].sum() / len(valid)
    print(f"Overall Accuracy:                  {overall:.1%}")

    tp = confusion["true_positive"]
    fn = confusion["false_negative"]
    fp = confusion["false_positive"]
    tn = confusion["true_negative"]
    print("\nConfusion Matrix:")
    print("                 Predicted")
    print("                 Tampered  Clean")
    print(f"  Actual Tamper    {tp:>4}    {fn:>4}")
    print(f"  Actual Clean     {fp:>4}    {tn:>4}")

    return overall


def generate_figures(summary_df, confusion, output_dir):
    """Generate and save all figures."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig_dir = os.path.join(output_dir, "figures")
    os.makedirs(fig_dir, exist_ok=True)

    # Figure 1: Confusion Matrix
    tp = confusion["true_positive"]
    fn = confusion["false_negative"]
    fp = confusion["false_positive"]
    tn = confusion["true_negative"]
    cm = np.array([[tp, fn], [fp, tn]])

    fig, ax = plt.subplots(figsize=(6, 5))
    im = ax.imshow(cm, cmap="Blues", aspect="auto")
    ax.set_xticks([0, 1])
    ax.set_yticks([0, 1])
    ax.set_xticklabels(["Detected\n(Tampered)", "Not Detected\n(Clean)"])
    ax.set_yticklabels(["Actually\nTampered", "Actually\nClean"])
    ax.set_xlabel("Predicted")
    ax.set_ylabel("Actual")
    ax.set_title("Clew Tamper Detection: Confusion Matrix")
    for i in range(2):
        for j in range(2):
            color = "white" if cm[i, j] > cm.max() / 2 else "black"
            ax.text(
                j,
                i,
                str(cm[i, j]),
                ha="center",
                va="center",
                fontsize=20,
                fontweight="bold",
                color=color,
            )
    fig.colorbar(im, ax=ax, label="Count")
    fig.tight_layout()
    cm_path = os.path.join(fig_dir, "fig_01_confusion_matrix.png")
    fig.savefig(cm_path, dpi=150)
    plt.close(fig)
    print(f"\nFigure saved: {cm_path}")

    # Figure 2: Detection Rate by Tamper Type
    tamper_only = summary_df[summary_df["tamper_type"] != "no_tamper"]
    if len(tamper_only) > 0:
        fig, ax = plt.subplots(figsize=(10, 5))
        x = np.arange(len(tamper_only))
        colors = [
            "#4ECDC4" if r == 1.0 else "#FF6B6B"
            for r in tamper_only["detection_rate"].values
        ]
        bars = ax.bar(
            x,
            tamper_only["detection_rate"].values * 100,
            color=colors,
            edgecolor="black",
            alpha=0.85,
        )
        ax.set_xticks(x)
        ax.set_xticklabels(
            tamper_only["tamper_type"].values,
            rotation=30,
            ha="right",
        )
        ax.set_ylabel("Detection Rate (%)")
        ax.set_title("Clew Tamper Detection Rate by Tamper Type")
        ax.set_ylim(0, 110)
        ax.axhline(100, color="green", linestyle="--", alpha=0.4, label="100%")
        for bar, val in zip(bars, tamper_only["detection_rate"].values):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height() + 2,
                f"{val:.0%}",
                ha="center",
                va="bottom",
                fontsize=11,
                fontweight="bold",
            )
        ax.legend()
        fig.tight_layout()
        rate_path = os.path.join(fig_dir, "fig_02_detection_rate.png")
        fig.savefig(rate_path, dpi=150)
        plt.close(fig)
        print(f"Figure saved: {rate_path}")

    # Figure 3: Detection Time
    if len(tamper_only) > 0:
        fig, ax = plt.subplots(figsize=(10, 5))
        x = np.arange(len(tamper_only))
        ax.bar(
            x,
            tamper_only["avg_detection_time_s"].values * 1000,
            color="#4ECDC4",
            edgecolor="black",
            alpha=0.85,
        )
        ax.set_xticks(x)
        ax.set_xticklabels(
            tamper_only["tamper_type"].values,
            rotation=30,
            ha="right",
        )
        ax.set_ylabel("Average Detection Time (ms)")
        ax.set_title("Clew Verification Time by Tamper Type")
        fig.tight_layout()
        time_path = os.path.join(fig_dir, "fig_03_detection_time.png")
        fig.savefig(time_path, dpi=150)
        plt.close(fig)
        print(f"Figure saved: {time_path}")


def save_json_summary(summary_records, confusion, valid, n_repeats, output_dir):
    """Save experiment summary as JSON."""
    overall_accuracy = float(valid["correct"].sum() / len(valid))
    summary_json = {
        "experiment": "exp_02_tamper_detection",
        "n_repeats": n_repeats,
        "n_tamper_types": len(TAMPER_TYPES),
        "tamper_types": list(TAMPER_TYPES.keys()),
        "confusion_matrix": confusion,
        "per_type_results": summary_records,
        "total_valid_trials": int(len(valid)),
        "overall_accuracy": overall_accuracy,
    }
    json_path = os.path.join(output_dir, "summary.json")
    with open(json_path, "w") as f:
        json.dump(summary_json, f, indent=2)
    print(f"Summary JSON saved: {json_path}")


# EOF
