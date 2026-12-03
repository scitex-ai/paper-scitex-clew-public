#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-28 (ywatanabe)"
# File: scripts/exp_08_mcp_coverage.py

"""Experiment 08: MCP Tool Coverage Analysis

Analyzes the breadth and depth of SciTeX's MCP tools across different
research domains. Categorises all tools by module prefix, maps them to
research workflow stages, and computes coverage metrics.

Method
------
1. Enumerate all MCP tools exposed by the SciTeX server.
2. Categorize tools by prefix (plt, stats, io, scholar, writer, etc.).
3. Map categories to research workflow stages.
4. Generate publication-quality figures and summary CSV/JSON.
"""

import json
import os
import sys
from pathlib import Path

from exp_08_mcp_coverage.analysis import (
    build_summary_df,
    categorise_all_tools,
    compute_coverage,
)
from exp_08_mcp_coverage.figures import (
    plot_coverage_heatmap,
    plot_domain_bar,
    plot_stacked_stages,
    plot_workflow_pie,
)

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


def main():
    """Run the MCP tool coverage analysis."""

    PROJECT_ROOT = str(project_root(__file__))
    OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_08_mcp_coverage")
    FIG_DIR = os.path.join(OUTPUT_DIR, "figures")
    os.makedirs(FIG_DIR, exist_ok=True)

    # 1. Categorise
    df = categorise_all_tools()
    total_tools = len(df)
    print(f"Total MCP tools enumerated: {total_tools}")

    csv_path = os.path.join(OUTPUT_DIR, "tool_categorisation.csv")
    df.to_csv(csv_path, index=False)
    print(f"Tool categorisation saved to: {csv_path}")

    # 2. Coverage metrics
    domain_counts, stage_counts, coverage_pct, n_covered, n_total = compute_coverage(df)

    print(f"\nDomain distribution ({len(domain_counts)} domains):")
    for dom, cnt in domain_counts.items():
        print(f"  {dom:30s} {cnt:4d}  ({cnt / total_tools * 100:5.1f}%)")

    print(f"\nWorkflow stage distribution ({len(stage_counts)} stages):")
    for stg, cnt in stage_counts.items():
        print(f"  {stg:35s} {cnt:4d}  ({cnt / total_tools * 100:5.1f}%)")

    print(f"\nWorkflow coverage: {n_covered}/{n_total} stages ({coverage_pct:.0f}%)")

    # 3. Summary table
    summary_df = build_summary_df(domain_counts, stage_counts, total_tools)
    summary_csv = os.path.join(OUTPUT_DIR, "workflow_coverage.csv")
    summary_df.to_csv(summary_csv, index=False)
    print(f"Workflow coverage saved to: {summary_csv}")

    # 4. Figures
    plot_domain_bar(domain_counts, total_tools, FIG_DIR)
    plot_workflow_pie(stage_counts, total_tools, FIG_DIR)
    plot_coverage_heatmap(df, domain_counts, FIG_DIR)
    plot_stacked_stages(domain_counts, FIG_DIR)

    # 5. Summary JSON
    summary = {
        "experiment": "exp_08_mcp_coverage",
        "total_tools": total_tools,
        "n_domains": len(domain_counts),
        "n_workflow_stages": n_total,
        "n_stages_covered": n_covered,
        "coverage_pct": coverage_pct,
        "domain_distribution": {k: int(v) for k, v in domain_counts.items()},
        "workflow_stage_distribution": {k: int(v) for k, v in stage_counts.items()},
        "top_domains": [
            {"domain": k, "count": int(v)} for k, v in domain_counts.head(5).items()
        ],
    }
    json_path = os.path.join(OUTPUT_DIR, "summary.json")
    with open(json_path, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"\nSummary JSON saved to: {json_path}")

    # 6. Print final summary
    print(f"\n{'=' * 70}")
    print(f"EXP-08: MCP TOOL COVERAGE ANALYSIS  (N={total_tools} tools)")
    print(f"{'=' * 70}")
    print(f"{'Workflow Stage':35s} | {'Tools':>6} | {'% Total':>8} | Domains")
    print("-" * 70)
    for _, row in summary_df.iterrows():
        print(
            f"{row['workflow_stage']:35s} | "
            f"{row['n_tools']:6d} | "
            f"{row['pct_of_total']:7.1f}% | "
            f"{row['domains']}"
        )
    print("-" * 70)
    print(f"{'TOTAL':35s} | {total_tools:6d} | {'100.0':>7}% |")
    print(f"{'Coverage':35s} | {n_covered}/{n_total} stages ({coverage_pct:.0f}%)")
    print(f"{'=' * 70}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
