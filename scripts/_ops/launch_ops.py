"""CLI: run ops jobs as sealed SAC agents (Hermes + OpenCode Go), N in parallel.

    python -m scripts._ops.launch_ops JOBS.yaml [--keys K1,K2,...] [--parallel 4]

Each job runs through :func:`scripts._sac_runner._driver.run` (role path:
``prompt=``, ``spec_patch=``, ``name_prefix=``) with its ONE model key pinned
by round-robin over ``--keys``. Per job ``out/`` receives the driver's
artifacts plus ``changes.json`` (the change set without caches/DONE),
``changes.diff`` and ``ops_result.json``.
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts._runner._files import read_json, write_json
from scripts._sac_runner import _layout as L
from scripts._sac_runner._driver import run

from ._jobs import (
    Job,
    assign_keys,
    change_set,
    load_jobs,
    ops_patch,
    ops_prompt,
    unified_diff,
)

SUMMARY_KEYS = (
    "agent_name",
    "model_key",
    "completion",
    "agent_wall_s",
    "launcher_wall_s",
    "answer",
    "token_totals",
    "changes",
    "error",
)


def run_job(job: Job, model_key: str) -> dict:
    """One sealed ops run; never raises (the error is recorded per job)."""
    t0 = time.time()
    # operator task text, not research input
    task_text = job.task.read_text()  # stx-allow: STX-IO017
    prompt = ops_prompt(task_text)
    try:
        res = run(
            "A0",
            job.project,
            None,
            job.out,
            budget_s=job.budget_s,
            check=False,
            prompt=prompt,
            spec_patch=ops_patch(job.ident),
            name_prefix=f"{job.ident}-",
            model_key=model_key,
        )
    except Exception as exc:  # stx-allow: fallback (reason: one job's failure is recorded; the other jobs continue)
        res = {"error": f"{type(exc).__name__}: {exc}"}
    res["model_key"] = model_key
    res["launcher_wall_s"] = round(time.time() - t0, 1)
    res["token_totals"] = (res.get("hermes_usage") or {}).get("token_totals")
    manifest = job.out / "workdir_manifest.json"
    try:
        if manifest.is_file():
            workdir = job.out / "workdir"
            res["changes"] = change_set(read_json(manifest)["diff"], workdir)
            diff = unified_diff(job.project, workdir, res["changes"])
            # review artifact, not research output
            diff_path = job.out / "changes.diff"
            diff_path.write_text(diff)  # stx-allow: STX-IO016
            write_json(job.out / "changes.json", res["changes"])
    except Exception as exc:  # stx-allow: fallback (reason: a review-artifact failure is recorded; the run's result and the other jobs survive)
        res["postprocess_error"] = f"{type(exc).__name__}: {exc}"
    job.out.mkdir(parents=True, exist_ok=True)
    write_json(job.out / "ops_result.json", res)
    return {k: res.get(k) for k in SUMMARY_KEYS}


def run_jobs(jobs: list[Job], keys: tuple[str, ...], parallel: int) -> list[dict]:
    plan = assign_keys(jobs, keys)
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        futures = [pool.submit(run_job, job, plan[job.ident]) for job in jobs]
        return [f.result() for f in futures]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts._ops.launch_ops")
    ap.add_argument(
        "jobs", help="YAML/JSON list of {ident, project, task, out[, budget_s]}"
    )
    ap.add_argument(
        "--keys",
        default=",".join(L.MODEL_KEYS),
        help="comma-separated key slots to spread the jobs over",
    )
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--summary", help="write the per-job summaries here (JSON)")
    a = ap.parse_args(argv)
    jobs = load_jobs(a.jobs)
    rows = run_jobs(jobs, tuple(k for k in a.keys.split(",") if k), a.parallel)
    if a.summary:
        write_json(Path(a.summary), rows)
    for row in rows:
        print(row, flush=True)
    return 1 if any(r.get("error") for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
