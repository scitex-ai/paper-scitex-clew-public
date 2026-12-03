"""Section 2 -- Per-cohort results: grouped bar + summary table + per-capsule strip."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.backends.backend_pdf import PdfPages


def _acc(compare: Optional[Dict[str, Any]], arm: str) -> float:
    if compare is None:
        return 0.0
    return float(compare["per_arm"].get(arm, {}).get("accuracy", 0.0)) * 100.0


def _np(compare: Optional[Dict[str, Any]], arm: str) -> str:
    if compare is None:
        return "n/a"
    a = compare["per_arm"].get(arm, {})
    return f"{a.get('n_pass', 0)} / {a.get('n_questions', 0)}"


def _bar_chart(ax, cohorts: List[str], scitex_vals: List[float],
               plain_vals: List[float], coverage_full: Dict[str, bool]) -> None:
    x = np.arange(len(cohorts))
    w = 0.35
    b1 = ax.bar(x - w / 2, scitex_vals, w, label="scitex", color="#1A73E8")
    b2 = ax.bar(x + w / 2, plain_vals, w, label="plain", color="#5F6368")

    for i, c in enumerate(cohorts):
        if not coverage_full[c]:
            b1[i].set_hatch("//")
            b2[i].set_hatch("//")

    ax.set_xticks(x)
    ax.set_xticklabels(cohorts)
    ax.set_ylabel("Pass rate (%)")
    ax.set_ylim(0, 105)
    ax.set_title("Per-cohort pass rate, scitex vs plain  (hatched = partial coverage)")
    ax.legend(loc="upper right")
    ax.grid(axis="y", linestyle=":", alpha=0.5)

    for bars in (b1, b2):
        for rect in bars:
            h = rect.get_height()
            ax.annotate(
                f"{h:.1f}",
                xy=(rect.get_x() + rect.get_width() / 2, h),
                xytext=(0, 2), textcoords="offset points",
                ha="center", va="bottom", fontsize=8,
            )


def _summary_table(ax, b_compare, a_compare,
                   a_s_acc, a_p_acc, b_s_acc, b_p_acc) -> None:
    ax.axis("off")
    rows = [
        ["Cohort", "Arm", "n_pass / n_q", "Accuracy", "Coverage", "Note"],
        ["A (CORE-Bench, K=3 sample)", "scitex", _np(a_compare, "scitex"),
         f"{a_s_acc:.1f}%", "1/3 capsules", "2 capsules TIMEOUT / NO-CLAIMS"],
        ["A (CORE-Bench, K=3 sample)", "plain", _np(a_compare, "plain"),
         f"{a_p_acc:.1f}%", "3/3 in 33s", "100% on intersection"],
        ["B (BixBench, full-54)", "scitex", _np(b_compare, "scitex"),
         f"{b_s_acc:.1f}%", "23-cap intersection",
         "Delta +2.2 pp vs plain (str_verifier)"],
        ["B (BixBench, full-54)", "plain", _np(b_compare, "plain"),
         f"{b_p_acc:.1f}%", "23-cap intersection", "Both arms COMPLETE"],
        ["C (BioMysteryBench)", "-", "n/a", "PENDING", "deferred",
         "No LLM verifier shipped yet"],
    ]
    table = ax.table(
        cellText=rows,
        colWidths=[0.22, 0.08, 0.13, 0.10, 0.18, 0.27],
        loc="center", cellLoc="left",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.3)
    for (r, _c), cell in table.get_celld().items():
        if r == 0:
            cell.set_facecolor("#1A73E8")
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#F8F9FA")


def _strip_chart(ax, b_compare: Optional[Dict[str, Any]]) -> None:
    if b_compare is None:
        ax.text(0.5, 0.5, "cohort B per-capsule data unavailable",
                ha="center", va="center")
        ax.axis("off")
        return
    per_caps_s = b_compare["per_arm"]["scitex"]["per_capsule"]
    per_caps_p = b_compare["per_arm"]["plain"]["per_capsule"]
    labels = [r["capsule"] for r in per_caps_s]
    acc_s = [r["accuracy"] * 100 for r in per_caps_s]
    acc_p = [r["accuracy"] * 100 for r in per_caps_p]
    xs = np.arange(len(labels))
    ax.bar(xs - 0.2, acc_s, 0.4, label="scitex", color="#1A73E8")
    ax.bar(xs + 0.2, acc_p, 0.4, label="plain", color="#5F6368")
    ax.set_xticks(xs)
    ax.set_xticklabels(labels, rotation=60, fontsize=6, ha="right")
    ax.set_ylim(0, 105)
    ax.set_ylabel("Accuracy (%)")
    ax.set_title("Cohort B per-capsule accuracy (23-cap intersection)", fontsize=9)
    ax.legend(loc="lower right", fontsize=7)
    ax.grid(axis="y", linestyle=":", alpha=0.4)


def render(pdf: PdfPages,
           b_compare: Optional[Dict[str, Any]],
           a_compare: Optional[Dict[str, Any]]) -> None:
    fig = plt.figure(figsize=(11, 8.5))
    fig.suptitle("Section 2  -  Results", fontsize=16, fontweight="bold", y=0.97)

    a_s_acc, a_p_acc = _acc(a_compare, "scitex"), _acc(a_compare, "plain")
    b_s_acc, b_p_acc = _acc(b_compare, "scitex"), _acc(b_compare, "plain")

    cohorts = ["A (CORE-Bench)", "B (BixBench)", "C (BioMysteryBench)"]
    coverage_full = {
        "A (CORE-Bench)": False,
        "B (BixBench)": True,
        "C (BioMysteryBench)": False,
    }

    ax_bar = fig.add_axes([0.08, 0.55, 0.84, 0.34])
    _bar_chart(ax_bar, cohorts, [a_s_acc, b_s_acc, 0.0],
               [a_p_acc, b_p_acc, 0.0], coverage_full)

    ax_tbl = fig.add_axes([0.06, 0.30, 0.88, 0.20])
    _summary_table(ax_tbl, b_compare, a_compare, a_s_acc, a_p_acc, b_s_acc, b_p_acc)

    ax_strip = fig.add_axes([0.08, 0.06, 0.84, 0.18])
    _strip_chart(ax_strip, b_compare)

    pdf.savefig(fig)
    plt.close(fig)
