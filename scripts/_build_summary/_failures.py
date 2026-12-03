"""Section 3 -- Cohort-B failure analysis (stacked bar + per-mode table)."""

from __future__ import annotations

from typing import Dict

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

from ._common import FAILURE_MODE_ONELINERS, MODE_PALETTE

MODE_ORDER = [
    "Max-turns timeout",
    "Context window exceeded",
    "Partial / wrong content",
    "Scitex regression (over-explanation)",
    "Success",
]


def _stacked_bar(ax, failure_modes: Dict[str, Dict[str, int]]) -> None:
    arms = ["scitex", "plain"]
    bottoms = {a: 0 for a in arms}
    for mode in MODE_ORDER:
        widths = [failure_modes[a].get(mode, 0) for a in arms]
        ax.barh(
            arms, widths,
            left=[bottoms[a] for a in arms],
            label=mode,
            color=MODE_PALETTE[mode],
            edgecolor="white",
        )
        for i, a in enumerate(arms):
            w = widths[i]
            if w > 0:
                ax.text(
                    bottoms[a] + w / 2, i, str(w),
                    ha="center", va="center", color="white",
                    fontsize=9, fontweight="bold",
                )
            bottoms[a] += w
    ax.set_xlabel("Capsules (out of 54)")
    ax.set_xlim(0, 54)
    ax.invert_yaxis()
    ax.set_title("Failure modes per arm (stacked)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18),
              ncol=3, fontsize=8, frameon=False)
    ax.grid(axis="x", linestyle=":", alpha=0.5)


def _mode_table(ax, failure_modes: Dict[str, Dict[str, int]]) -> None:
    ax.axis("off")
    rows = [["Failure mode", "scitex N", "plain N", "Root cause one-liner"]]
    for mode in MODE_ORDER:
        rows.append([
            mode,
            str(failure_modes["scitex"].get(mode, 0)),
            str(failure_modes["plain"].get(mode, 0)),
            FAILURE_MODE_ONELINERS.get(mode, ""),
        ])
    table = ax.table(
        cellText=rows,
        colWidths=[0.30, 0.10, 0.10, 0.50],
        loc="center", cellLoc="left",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(9)
    table.scale(1, 1.4)
    for (r, _c), cell in table.get_celld().items():
        if r == 0:
            cell.set_facecolor("#1A73E8")
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#F8F9FA")


def render(pdf: PdfPages, failure_modes: Dict[str, Dict[str, int]]) -> None:
    fig = plt.figure(figsize=(11, 8.5))
    fig.suptitle("Section 3  -  Failure analysis (Cohort B)",
                 fontsize=16, fontweight="bold", y=0.97)
    ax_bar = fig.add_axes([0.10, 0.55, 0.82, 0.30])
    _stacked_bar(ax_bar, failure_modes)
    ax_tbl = fig.add_axes([0.06, 0.06, 0.88, 0.32])
    _mode_table(ax_tbl, failure_modes)
    pdf.savefig(fig)
    plt.close(fig)
