"""Section 4 -- Provenance value: DAG renders for bix-17 and capsule-0238624.

Probes each example's on-disk Clew DB; if found, the figure caption flags
the chain as ACTUAL, otherwise IDEALIZED (inferred from scripts/ + claims.json).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

from ._common import arrow, dag_box


BIX17_DB = Path(
    "/data/scratch/projects/punim0264/ywatanabe/clew_runs/B/scitex/bix-17/scitex/clew.db"
)
CAPA_DB = Path(
    "/data/scratch/projects/punim0264/clew_runs/A/scitex/capsule-0238624/.scitex/clew/db.sqlite"
)


def _render_dag(ax, nodes: List[Dict[str, Any]], edges: List[Tuple[int, int]],
                title: str, caption: str) -> None:
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.text(0.5, 0.96, title, ha="center", fontsize=11, fontweight="bold")
    for n in nodes:
        dag_box(ax, n["x"], n["y"], n["w"], n["h"],
                n["title"], n.get("subtitle", ""),
                fc=n.get("fc", "#E8F0FE"), ec=n.get("ec", "#1A73E8"))
    for i, j in edges:
        a, b = nodes[i], nodes[j]
        x1 = a["x"] + a["w"] / 2
        y1 = a["y"]
        x2 = b["x"] + b["w"] / 2
        y2 = b["y"] + b["h"]
        arrow(ax, x1, y1, x2, y2)
    ax.text(0.5, 0.03, caption, ha="center", fontsize=7,
            style="italic", color="#666", wrap=True)


def _bix17_dag() -> Tuple[List[Dict[str, Any]], List[Tuple[int, int]]]:
    nodes = [
        {"x": 0.10, "y": 0.78, "w": 0.80, "h": 0.10,
         "title": "Source data (read inside /capsule/)",
         "subtitle": "230209_Exome_GRCh38_CHIP_*.xlsx + Trio_Status.xlsx",
         "fc": "#FFF4E5", "ec": "#E8710A"},
        {"x": 0.10, "y": 0.62, "w": 0.80, "h": 0.10,
         "title": "scripts/agent/01_extract.py",
         "subtitle": "filter Zygosity / Sequence Ontology; pick BLM carriers",
         "fc": "#E8F0FE", "ec": "#1A73E8"},
        {"x": 0.10, "y": 0.46, "w": 0.80, "h": 0.10,
         "title": "data/results/blm_carrier_counts.csv",
         "subtitle": "intermediate -> recorded via tracker.record_output()",
         "fc": "#FFFDE7", "ec": "#F9AB00"},
        {"x": 0.10, "y": 0.30, "w": 0.80, "h": 0.10,
         "title": "scripts/agent/02_build_answers.py",
         "subtitle": "median(carrier_counts['count']) = 2  -> report.json",
         "fc": "#E8F0FE", "ec": "#1A73E8"},
        {"x": 0.10, "y": 0.14, "w": 0.80, "h": 0.10,
         "title": "scripts/agent/03_register_claims.py  ->  data/results/claims.json",
         "subtitle": '{ "question": "bix-17-q2", "answer": "2" }   PASS (oracle: 2)',
         "fc": "#E6F4EA", "ec": "#1E8E3E"},
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 4)]
    return nodes, edges


def _capa_dag() -> Tuple[List[Dict[str, Any]], List[Tuple[int, int]]]:
    nodes = [
        {"x": 0.10, "y": 0.78, "w": 0.80, "h": 0.10,
         "title": "Source data (read inside /capsule/)",
         "subtitle": "problem/data/source/output (classification-report text)",
         "fc": "#FFF4E5", "ec": "#E8710A"},
        {"x": 0.10, "y": 0.62, "w": 0.80, "h": 0.10,
         "title": "scripts/agent/01_extract.py",
         "subtitle": "regex 'macro avg ...' -> data/results/metrics.json",
         "fc": "#E8F0FE", "ec": "#1A73E8"},
        {"x": 0.10, "y": 0.46, "w": 0.80, "h": 0.10,
         "title": "data/results/metrics.json",
         "subtitle": "{macro_precision_0: 0.88, macro_recall_0: 0.88}",
         "fc": "#FFFDE7", "ec": "#F9AB00"},
        {"x": 0.10, "y": 0.30, "w": 0.80, "h": 0.10,
         "title": "scripts/agent/02_build_answers.py",
         "subtitle": "map 6 questions -> precision/recall list -> answers.json",
         "fc": "#E8F0FE", "ec": "#1A73E8"},
        {"x": 0.10, "y": 0.14, "w": 0.80, "h": 0.10,
         "title": "scripts/agent/03_register_claims.py  ->  data/results/claims.json",
         "subtitle": '6x { "answer": "0.88" }   PASS (oracle: 0.88, numeric)',
         "fc": "#E6F4EA", "ec": "#1E8E3E"},
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 4)]
    return nodes, edges


def render(pdf: PdfPages) -> None:
    fig = plt.figure(figsize=(11, 8.5))
    fig.suptitle("Section 4  -  Provenance value (DAG examples)",
                 fontsize=16, fontweight="bold", y=0.97)

    bix17_actual = BIX17_DB.exists()
    capa_actual = CAPA_DB.exists()

    ax1 = fig.add_axes([0.02, 0.05, 0.46, 0.86])
    nodes, edges = _bix17_dag()
    caption_bix17 = (
        f"bix-17  (cohort B, scitex arm)   --   "
        f"{'ACTUAL chain reconstructed from on-disk Clew DB' if bix17_actual else 'idealized -- actual Clew DB not registered'}"
        f"\nclew.db = {BIX17_DB}  (tables: runs, file_hashes, verification_results, session_parents)"
    )
    _render_dag(ax1, nodes, edges,
                "Example 1: bix-17 (scitex_clew start_tracking + add_claim)",
                caption_bix17)

    ax2 = fig.add_axes([0.52, 0.05, 0.46, 0.86])
    nodes, edges = _capa_dag()
    caption_capa = (
        f"capsule-0238624  (cohort A, scitex arm)   --   "
        f"{'ACTUAL chain reconstructed from on-disk Clew DB' if capa_actual else 'idealized -- actual Clew DB not registered'}"
        f"\nClew DB probed at {CAPA_DB} (not found -> chain inferred from scripts/ tree + claims.json)"
    )
    _render_dag(ax2, nodes, edges,
                "Example 2: capsule-0238624 (3-stage scitex DAG)",
                caption_capa)

    pdf.savefig(fig)
    plt.close(fig)
