#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-28 (ywatanabe)"
# File: scripts/exp_08_mcp_coverage/analysis.py

"""Categorise tools and compute coverage metrics."""

import pandas as pd

from .tools import ALL_TOOLS, WORKFLOW_STAGES, classify_tool


def categorise_all_tools():
    """Return a DataFrame with tool, domain, workflow_stage columns."""
    records = []
    for tool in ALL_TOOLS:
        domain = classify_tool(tool)
        stage = "Uncategorised"
        for stg, domains in WORKFLOW_STAGES.items():
            if domain in domains:
                stage = stg
                break
        records.append({"tool": tool, "domain": domain, "workflow_stage": stage})
    return pd.DataFrame(records)


def compute_coverage(df):
    """Return (domain_counts, stage_counts, coverage_pct, n_covered, n_total)."""
    total = len(df)
    domain_counts = df["domain"].value_counts().sort_values(ascending=False)
    stage_counts = df["workflow_stage"].value_counts().sort_values(ascending=False)
    n_stages_total = len(WORKFLOW_STAGES)
    covered = [s for s in WORKFLOW_STAGES if stage_counts.get(s, 0) > 0]
    n_covered = len(covered)
    coverage_pct = n_covered / n_stages_total * 100
    return domain_counts, stage_counts, coverage_pct, n_covered, n_stages_total


def build_summary_df(domain_counts, stage_counts, total_tools):
    """Build a summary DataFrame for workflow stages."""
    records = []
    for stg in WORKFLOW_STAGES:
        cnt = stage_counts.get(stg, 0)
        domains_in_stage = WORKFLOW_STAGES[stg]
        detail = {d: int(domain_counts.get(d, 0)) for d in domains_in_stage}
        records.append(
            {
                "workflow_stage": stg,
                "n_tools": int(cnt),
                "pct_of_total": round(cnt / total_tools * 100, 1),
                "domains": ", ".join(f"{d}({c})" for d, c in detail.items() if c > 0),
            }
        )
    return pd.DataFrame(records)


# EOF
