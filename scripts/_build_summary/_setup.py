"""Section 1 -- Setup diagram (engine / solvers / cohorts / arms / loop)."""

from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

from ._common import arrow, box


def render(pdf: PdfPages) -> None:
    fig, ax = plt.subplots(figsize=(11, 8.5))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    ax.text(
        0.5, 0.96, "Section 1  -  Experiment Setup",
        ha="center", va="top", fontsize=16, fontweight="bold",
    )
    ax.text(
        0.5, 0.92,
        "Qwen3.6-35B-A3B-FP8 engine on GPU node (gpu-h100, gpgpu011); "
        "Claude-CLI solvers on CPU node (bm175) over HTTP.",
        ha="center", va="top", fontsize=9, style="italic",
    )

    # --- Engine | Solver | Capsules columns ---
    box(ax, 0.04, 0.70, 0.28, 0.14,
        "Engine node: gpgpu011 (gpu-h100)\n"
        "vLLM :8765  ->  LiteLLM :4000\n"
        "model = qwen36-35b-a3b (FP8)",
        fc="#FFF4E5", ec="#E8710A", fontsize=9)

    box(ax, 0.36, 0.70, 0.28, 0.14,
        "Solver node: bm175 (CPU)\n"
        "Claude CLI 2.1.112\n"
        "HTTP -> gpgpu011:4000 (Anthropic shim)",
        fc="#E6F4EA", ec="#1E8E3E", fontsize=9)
    arrow(ax, 0.32, 0.77, 0.36, 0.77)

    box(ax, 0.68, 0.70, 0.28, 0.14,
        "Capsule pool\n"
        "A: CORE-Bench   (49 Python capsules)\n"
        "B: BixBench     (54 capsules)\n"
        "C: BioMysteryBench (5 problems)",
        fc="#FCE8E6", ec="#D93025", fontsize=9)
    arrow(ax, 0.64, 0.77, 0.68, 0.77)

    # --- Two arms ---
    ax.text(
        0.5, 0.62, "Two arms per capsule:",
        ha="center", fontsize=11, fontweight="bold",
    )

    box(ax, 0.06, 0.42, 0.40, 0.16,
        "scitex arm\n"
        "Build a SciTeX project + DAG:\n"
        "  Makefile  ->  make solve\n"
        "  scripts/agent/{01_extract, 02_build_answers,\n"
        "                 03_register_claims}.py\n"
        "  config/PATH.yaml, config/PARAMS.yaml\n"
        "claims.json registered via scitex_clew.add_claim()",
        fc="#E8F0FE", ec="#1A73E8", fontsize=8)

    box(ax, 0.54, 0.42, 0.40, 0.16,
        "plain arm\n"
        "Write any Python that reads /problem and\n"
        "writes data/results/claims.json.\n"
        "No DAG, no provenance contract, no Makefile\n"
        "required.  Fast, minimal scaffolding.",
        fc="#F1F3F4", ec="#5F6368", fontsize=8)

    # --- Loop prompt block ---
    box(ax, 0.12, 0.16, 0.76, 0.18,
        "Loop prompt (per Step-4 validity gate in CLEW_EVAL_ADAPTER.md)\n\n"
        "  for stage in (extract, build_answers, register_claims):\n"
        "      run stage; if scitex_clew.chain() does NOT resolve every claim\n"
        "      back to a file under /capsule/, RETRY (up to N=3 iterations)\n\n"
        "Terminus: data/results/claims.json  with task_id + list-of-claims.\n"
        "Scoring: scripts/calc_score.py against per-cohort oracle.",
        fc="#FFFDE7", ec="#F9AB00", fontsize=9)

    ax.text(
        0.5, 0.04,
        "Rendered with matplotlib only (no graphviz / mermaid CLI on this SIF).",
        ha="center", fontsize=7, color="#666",
    )

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)
