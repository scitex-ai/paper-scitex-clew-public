#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_09_clew_levels/level3.py

"""Level 3: 'DAG verification' — Dependency tracking."""

import shutil
import tempfile

import scitex as stx

from .helpers import find_session_outputs, run_script
from .templates import STEP1_GENERATE, STEP2_PROCESS, STEP3_VISUALIZE

# Node structure for DAG
STEP_DEPS = {
    "step1_generate": {"inputs": [], "outputs": ["raw_data.npy"]},
    "step2_process": {
        "inputs": ["raw_data.npy"],
        "outputs": ["processed_data.csv", "stats.json"],
    },
    "step3_visualize": {
        "inputs": ["raw_data.npy", "processed_data.csv"],
        "outputs": ["pipeline_output.png"],
    },
}


def _build_mermaid(all_outputs):
    """Generate Mermaid DAG code from tracked outputs."""
    lines = [
        "graph TD",
        '    S1["step1_generate<br/>seed=42, n=200"]',
        '    S2["step2_process<br/>window=15"]',
        '    S3["step3_visualize<br/>scatter + line"]',
        "",
    ]
    for fname, info in sorted(all_outputs.items()):
        safe = fname.replace(".", "_")
        lines.append(f'    D_{safe}[("{fname}<br/>hash: {info["hash"][:12]}...")]')
    lines.append("")
    lines.extend(
        [
            "    S1 --> D_raw_data_npy",
            "    D_raw_data_npy --> S2",
            "    S2 --> D_processed_data_csv",
            "    S2 --> D_stats_json",
            "    D_raw_data_npy --> S3",
            "    D_processed_data_csv --> S3",
            "    S3 --> D_pipeline_output_png",
            "",
            "    classDef step fill:#FF6B6B,stroke:#333,color:#fff",
            "    classDef data fill:#4ECDC4,stroke:#333,color:#fff",
            "    class S1,S2,S3 step",
        ]
    )
    for fname in all_outputs:
        safe = fname.replace(".", "_")
        lines.append(f"    class D_{safe} data")
    return "\n".join(lines)


def _verify_chain(chain):
    """Check that each step's inputs match a prior step's outputs."""
    valid = True
    for i, node in enumerate(chain):
        for inp, inp_hash in node["inputs"].items():
            for prev in chain[:i]:
                if inp in prev["outputs"] and prev["outputs"][inp] != inp_hash:
                    valid = False
                    print(
                        f"  CHAIN BREAK: {node['step']} input {inp} "
                        f"!= {prev['step']} output"
                    )
    return valid


def run_level3():
    """Build a 3-step pipeline, verify DAG and hash chain."""
    print("\n" + "=" * 70)
    print("LEVEL 3: 'DAG verification' -- Dependency Tracking")
    print("=" * 70)

    workdir = tempfile.mkdtemp(prefix="clew_l3_dag_")
    try:
        print("\n--- Running 3-step pipeline ---")

        # Step 1
        rc, _, stderr, _ = run_script(STEP1_GENERATE, workdir, "step1_generate.py")
        if rc != 0:
            return {"error": f"step 1 failed: {stderr[-300:]}"}, None
        out1 = find_session_outputs(workdir)
        raw_info = out1.get("raw_data.npy")
        if not raw_info:
            return {"error": "raw_data.npy not found"}, None
        print(f"  Step 1 OK: {raw_info['path']}")

        # Step 2
        step2 = STEP2_PROCESS.format(input_path=raw_info["path"])
        rc, _, stderr, _ = run_script(step2, workdir, "step2_process.py")
        if rc != 0:
            return {"error": f"step 2 failed: {stderr[-300:]}"}, None
        out2 = find_session_outputs(workdir)
        proc_info = out2.get("processed_data.csv")
        if not proc_info:
            return {"error": "processed_data.csv not found"}, None
        print(f"  Step 2 OK: {proc_info['path']}")

        # Step 3
        step3 = STEP3_VISUALIZE.format(
            raw_path=raw_info["path"],
            processed_path=proc_info["path"],
        )
        rc, _, stderr, _ = run_script(step3, workdir, "step3_visualize.py")
        if rc != 0:
            return {"error": f"step 3 failed: {stderr[-300:]}"}, None
        out3 = find_session_outputs(workdir)
        print(f"  Step 3 OK: {out3.get('pipeline_output.png', {}).get('path')}")

        # Collect all outputs
        all_out = find_session_outputs(workdir)
        print(f"\n  Total tracked: {len(all_out)} files")

        # Build chain with hashes
        chain = []
        for step_name, deps in STEP_DEPS.items():
            node = {"step": step_name, "inputs": {}, "outputs": {}}
            for fn in deps.get("inputs", []):
                if fn in all_out:
                    node["inputs"][fn] = all_out[fn]["hash"]
            for fn in deps.get("outputs", []):
                if fn in all_out:
                    node["outputs"][fn] = all_out[fn]["hash"]
            chain.append(node)

        chain_valid = _verify_chain(chain)
        print(f"\n  Hash chain integrity: {'VALID' if chain_valid else 'BROKEN'}")

        mermaid_code = _build_mermaid(all_out)

        dag_result = {
            "chain": chain,
            "chain_valid": chain_valid,
            "mermaid": mermaid_code,
            "n_steps": len(chain),
            "n_files": len(all_out),
            "all_hashes": {fn: info["hash"] for fn, info in sorted(all_out.items())},
        }

        # Try scitex clew API
        print("\n--- scitex clew API ---")
        try:
            dag_result["clew_status"] = stx.clew.status()
            print(f"  status: {dag_result['clew_status']}")
        except Exception as e:
            dag_result["clew_status_error"] = str(e)
            print(f"  status error: {e}")

        try:
            dag_result["clew_stats"] = stx.clew.stats()
            print(f"  stats: {dag_result['clew_stats']}")
        except Exception as e:
            dag_result["clew_stats_error"] = str(e)
            print(f"  stats error: {e}")

        return dag_result, mermaid_code

    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# EOF
