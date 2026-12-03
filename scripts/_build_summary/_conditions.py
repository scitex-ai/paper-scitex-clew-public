"""Section 5 -- Experiment conditions (model / engine / versions / repo HEAD)."""

from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

from ._common import utc_now_human


def render(pdf: PdfPages, *, repo_head: str,
           scitex_v: str, scitex_clew_v: str) -> None:
    fig = plt.figure(figsize=(11, 8.5))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")
    ax.text(0.5, 0.96, "Section 5  -  Experiment conditions",
            ha="center", va="top", fontsize=16, fontweight="bold")

    lines = [
        ("Model",        "qwen36-35b-a3b  (=  Qwen3.6-35B-A3B-FP8)"),
        ("Engine",       "vLLM  +  LiteLLM Anthropic shim"),
        ("Context",      "131072  (YaRN extended from 65536)"),
        ("Token policy", "CLAUDE_CODE_MAX_OUTPUT_TOKENS = 65536 default   (NEW, PR #63 OPEN; was 32000)"),
        ("Turn limit",   "claude --max-turns 60  (finite by design)"),
        ("Scoring",      "scripts/calc_score.py            (PRs #57, #58, #59)"),
        ("Runner",       "scripts/clew_real_runner.py     (PRs #60, #61, #63 OPEN)"),
        ("Bundle",       "scripts/bundle_run.sh             (PR #62 OPEN; DAG + claims + scores + versions)"),
        ("scitex pkg",   f"{scitex_v}   (/opt/venv-agent)"),
        ("scitex_clew",  scitex_clew_v),
        ("claude CLI",   "2.1.112  (Claude Code)"),
        ("python",       "3.12"),
        ("Repo HEAD",    repo_head),
        ("Build UTC",    utc_now_human()),
    ]

    y = 0.86
    for label, value in lines:
        ax.text(0.08, y, f"{label:<14}", fontsize=11, fontfamily="monospace",
                fontweight="bold", color="#1A73E8")
        ax.text(0.28, y, value, fontsize=11, fontfamily="monospace")
        y -= 0.045

    ax.text(0.08, 0.10, "Appendix / blockers",
            fontsize=12, fontweight="bold")
    ax.text(
        0.08, 0.07,
        "* scitex[plt] is BLOCKED on this SIF: 'from scitex import plt as splt' raises\n"
        "  ImportError even after 'pip install scitex[plt]' (likely a packaging-extras\n"
        "  bug in scitex 2.28.13). This PDF therefore uses matplotlib directly.\n"
        "* No pdflatex / pandoc / graphviz / mermaid on this SIF -- PdfPages + boxes only.",
        fontsize=9, fontfamily="monospace", color="#444", va="top",
    )

    pdf.savefig(fig)
    plt.close(fig)
