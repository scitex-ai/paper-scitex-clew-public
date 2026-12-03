#!/usr/bin/env python3
"""Register the demo's manuscript claims THROUGH scitex-writer.

Two claims go through the Python API (``scitex_writer.claim.add``), one through
writer's MCP tool ``writer_claim_add``, called over an in-memory MCP client
exactly as an agent would. Every number is read from the pipeline output it
claims (never typed by hand). The author decides what is checkable:

* ``acc_mean``   -- located (JSON Pointer into metrics.json): checkable;
* ``n_subjects`` -- located (JSON Pointer into cohort.json): checkable;
* ``acc_sd``     -- cites the human-readable report.txt with no locator:
  allowed, and shown as "registered, not checkable".

Usage: register_claims.py <writer-workspace> <project-root>
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

import scitex_io as sio
import scitex_writer as sw

#: What the MCP server process inherits: the store and a usable shell, nothing else.
_SERVER_ENV = ("HOME", "PATH", "SCITEX_STORE_DSN", "PGUSER", "PGPASSFILE")


def _out(root: Path, script: str, name: str) -> Path:
    return root / "scripts" / f"{script}_out" / name


async def _add_via_mcp(arguments: dict) -> dict:
    """Call ``writer_claim_add`` on a real ``scitex-writer mcp start`` (stdio)."""
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport

    server = StdioTransport(
        command=str(Path(sys.executable).with_name("scitex-writer")),
        args=["mcp", "start"],
        # The MCP server needs the claim store, as it would under an agent.
        env={k: os.environ[k] for k in _SERVER_ENV if k in os.environ},
    )
    async with Client(server) as client:
        result = await client.call_tool("writer_claim_add", arguments)
    if result.structured_content is None:
        raise RuntimeError(f"writer_claim_add returned no structured result: {result}")
    return result.structured_content


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("root", type=Path)
    args = parser.parse_args(argv)
    workspace, root = args.workspace.resolve(), args.root.resolve()

    metrics_path = _out(root, "01_score_accuracy", "metrics.json")
    cohort_path = _out(root, "02_summarize_cohort", "cohort.json")
    report_path = _out(root, "01_score_accuracy", "report.txt")
    metrics = sio.load(str(metrics_path))
    cohort = sio.load(str(cohort_path))

    results = {
        "acc_mean": sw.claim.add(
            str(workspace),
            "acc_mean",
            "value",
            {"value": metrics["accuracy"]["mean"]},
            context="Mean classification accuracy across subjects",
            output_file=str(metrics_path),
            source_keys={"value": {"pointer": "/accuracy/mean"}},
        ),
        "n_subjects": asyncio.run(
            _add_via_mcp(
                {
                    "project_dir": str(workspace),
                    "claim_id": "n_subjects",
                    "claim_type": "value",
                    "value": {"value": cohort["n_subjects"]},
                    "context": "Number of analysed participants",
                    "output_file": str(cohort_path),
                    "source_keys": {"value": {"pointer": "/n_subjects"}},
                }
            )
        ),
        "acc_sd": sw.claim.add(
            str(workspace),
            "acc_sd",
            "value",
            {"value": round(metrics["accuracy"]["sd"], 3)},
            context="SD of accuracy, as printed in the analysis report",
            output_file=str(report_path),
        ),
    }
    failed = {cid: r.get("error") for cid, r in results.items() if not r["success"]}
    for cid, result in results.items():
        where = result.get("location") or {}
        print(f"{cid}: success={result['success']} at {where}")
    if failed:
        print(f"FAILED: {failed}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
