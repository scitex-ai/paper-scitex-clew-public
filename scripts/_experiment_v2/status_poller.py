#!/usr/bin/env python3
"""Status poller for the v2 experiment.

Scans CLEW_RUNS_SCRATCH/clew_runs/<cohort>/<arm>/<capsule>/ rundirs and the
manifest, writes /work/runs/STATUS.md with done/total counts per
(cohort, model, arm), and emits index.jsonl rows (one per completed
solve). On each pass it also writes per-cohort/model arm-compare JSON via
the existing scripts/calc_score.py (auto-discover mode).

The poller is idempotent and cheap: re-running is a stat over rundirs.

Usage:
    /opt/venv-agent/bin/python scripts/_experiment_v2/status_poller.py            # one-shot
    /opt/venv-agent/bin/python scripts/_experiment_v2/status_poller.py --loop 60  # every 60 s

The committer is OUT of this script — a separate runner commits and pushes
after each pass (so this stays read-only).
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(os.environ.get("PAPER_SCITEX_CLEW_ROOT", "/work"))
WT = Path(os.environ.get("EXP_V2_WT", "/home/agent/.wt/exp-v2"))
SCR = Path(
    os.environ.get("CLEW_RUNS_SCRATCH")
    or f"/data/scratch/projects/punim0264/{os.environ.get('USER', 'unknown')}"
)
MANIFEST = WT / "runs/_experiment_v2/manifests/sample_seed_20260531.json"

# Per-cohort, per-step (1=Qwen, 2=model-gradient) bookkeeping.
ARMS = ["scitex", "plain"]
MODELS_STEP1 = ["qwen36-35b-a3b"]
MODELS_STEP2 = ["claude-haiku-4-5", "claude-opus-4-8[1m]"]


def _ts():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_solver_jsonl_summary(p: Path) -> dict:
    """Extract input/output token counts + duration from solver.jsonl
    (claude --output-format stream-json)."""
    if not p.exists():
        return {}
    in_tok = out_tok = 0
    duration_ms = None
    last_ts = None
    first_ts = None
    try:
        with open(p) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    j = json.loads(line)
                except Exception:
                    continue
                # stream-json: usage events carry input_tokens / output_tokens
                usage = (j.get("message") or {}).get("usage") if isinstance(j, dict) else None
                if isinstance(usage, dict):
                    in_tok += int(usage.get("input_tokens") or 0)
                    out_tok += int(usage.get("output_tokens") or 0)
                # last final-result event carries duration_ms
                if j.get("type") == "result" and "duration_ms" in j:
                    duration_ms = j.get("duration_ms")
    except Exception:
        return {}
    return {
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "duration_ms": duration_ms,
    }


def _claims_for(rundir: Path) -> list:
    p = rundir / "data/results/claims.json"
    if not p.exists():
        return []
    try:
        d = json.loads(p.read_text())
        return d.get("claims", []) if isinstance(d, dict) else []
    except Exception:
        return []


def scan(manifest: dict, step: int, models: list[str]) -> dict:
    """Walk SCR/clew_runs/<cohort>/<arm>/<capsule_id>/ for each capsule in
    the manifest's step slice. Returns a {cohort, model, arm} -> {capsule:
    {status, ...}} dict.
    """
    out = {}
    for cohort, info in manifest["cohorts"].items():
        # cohort C: use hbid sample for the runner; capsule_id IS the hb-id
        if cohort == "C":
            caps = info[f"capsules_step{step}_hbid"]
        else:
            caps = info[f"capsules_step{step}"]
        for model in models:
            for arm in ARMS:
                key = f"{cohort}|{model}|{arm}"
                d = {}
                for cap in caps:
                    # Step-1 runs land under clew_runs/<cohort>/<arm>/ (no
                    # model bucket — runner doesn't know). For Step-2 we
                    # will use clew_runs/<cohort>/<arm>_<model_tag>/.
                    if model == "qwen36-35b-a3b":
                        rundir = SCR / "clew_runs" / cohort / arm / cap
                    else:
                        rundir = SCR / "clew_runs" / cohort / f"{arm}_{model}" / cap
                    if not rundir.exists():
                        d[cap] = {"status": "pending"}
                        continue
                    claims = _claims_for(rundir)
                    err = rundir / "solver.err"
                    err_tail = ""
                    try:
                        if err.exists() and err.stat().st_size > 0:
                            err_tail = err.read_text()[-200:]
                    except Exception:
                        pass
                    rc_status = "no-claims"
                    if claims:
                        rc_status = "ok"
                    elif (rundir / "data/results").exists() and not (rundir / "data/results/claims.json").exists():
                        rc_status = "running" if not err.exists() or err.stat().st_size == 0 else "no-claims"
                    d[cap] = {
                        "status": rc_status,
                        "n_claims": len(claims),
                        "rundir": str(rundir),
                        "err_tail": err_tail if rc_status != "ok" else "",
                    }
                out[key] = d
    return out


def render_status_md(state: dict, manifest: dict) -> str:
    lines = ["# v2 experiment STATUS",
             f"updated {_ts()}",
             "",
             f"seed: **{manifest['seed']}**  step2_prefix: {manifest['step2_prefix']}",
             ""]
    lines.append("## Step 1 (Qwen, 20 Q/cohort)")
    lines.append("| cohort | arm | done | running | pending | n_claims_sum |")
    lines.append("|---|---|---|---|---|---|")
    for cohort, info in manifest["cohorts"].items():
        n_caps = info["k_picked"]
        for arm in ARMS:
            key = f"{cohort}|qwen36-35b-a3b|{arm}"
            caps = state.get(key, {})
            n_ok = sum(1 for v in caps.values() if v["status"] == "ok")
            n_run = sum(1 for v in caps.values() if v["status"] == "running")
            n_pend = sum(1 for v in caps.values() if v["status"] == "pending")
            n_other = sum(1 for v in caps.values() if v["status"] not in ("ok", "running", "pending"))
            n_claims = sum(v.get("n_claims", 0) for v in caps.values())
            lines.append(
                f"| {cohort} | {arm} | {n_ok}/{n_caps} | {n_run} | {n_pend} | {n_claims} |"
            )
            if n_other:
                lines.append(f"|   |  (other: {n_other}) |  |  |  |  |")
    lines.append("")
    lines.append("## Step 2 (Anthropic — Haiku & Opus, 5 Q/cohort)")
    lines.append("| cohort | model | arm | done | pending |")
    lines.append("|---|---|---|---|---|")
    for cohort, info in manifest["cohorts"].items():
        n_caps = min(manifest["step2_prefix"], info["k_picked"])
        for model in MODELS_STEP2:
            for arm in ARMS:
                key = f"{cohort}|{model}|{arm}"
                caps = state.get(key, {})
                n_ok = sum(1 for v in caps.values() if v["status"] == "ok")
                n_pend = sum(1 for v in caps.values() if v["status"] == "pending")
                lines.append(f"| {cohort} | {model} | {arm} | {n_ok}/{n_caps} | {n_pend} |")
    lines.append("")
    lines.append("## last paths")
    # Show a few sample rundirs for the operator
    sample = []
    for key, caps in state.items():
        for cap, v in caps.items():
            if v.get("rundir"):
                sample.append((key, cap, v["rundir"]))
                break
        if len(sample) >= 6:
            break
    for k, c, rd in sample:
        lines.append(f"- `{k}` {c}: `{rd}`")
    return "\n".join(lines) + "\n"


def write_index_jsonl(state: dict, manifest: dict, out_path: Path) -> int:
    """Emit one row per completed solve. Best-effort token / duration
    extraction from solver.jsonl.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(out_path, "w") as f:
        for key, caps in state.items():
            cohort, model, arm = key.split("|")
            for cap_id, v in caps.items():
                if v["status"] != "ok":
                    continue
                rundir = Path(v["rundir"])
                tok = _read_solver_jsonl_summary(rundir / "solver.jsonl")
                run_cfg = {}
                rcj = rundir / "run_config.json"
                if rcj.exists():
                    try:
                        run_cfg = json.loads(rcj.read_text())
                    except Exception:
                        pass
                row = {
                    "cohort": cohort,
                    "model_id": model,
                    "arm": arm,
                    "capsule_id": cap_id,
                    "verdict": None,  # filled by post-score pass
                    "n_claims": v.get("n_claims", 0),
                    "solve_wall_clock_sec": (tok.get("duration_ms") or 0) / 1000.0,
                    "input_tokens": tok.get("input_tokens", 0),
                    "output_tokens": tok.get("output_tokens", 0),
                    "rundir": str(rundir),
                    "prompt_path": str(rundir / "PROMPT.md"),
                    "transcript_jsonl_path": str(rundir / "solver.jsonl"),
                    "claims_path": str(rundir / "data/results/claims.json"),
                    "run_config": run_cfg,
                }
                f.write(json.dumps(row) + "\n")
                n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, default=0, help="poll interval seconds (0 = one-shot)")
    a = ap.parse_args()

    manifest = json.loads(MANIFEST.read_text())
    while True:
        state = scan(manifest, step=1, models=MODELS_STEP1)
        state2 = scan(manifest, step=2, models=MODELS_STEP2)
        state.update(state2)
        # Write to /work/runs/STATUS.md (operator polls this path)
        (REPO / "runs").mkdir(parents=True, exist_ok=True)
        (REPO / "runs/STATUS.md").write_text(render_status_md(state, manifest))
        # Mirror to worktree so commits pick it up
        (WT / "runs/STATUS.md").write_text(render_status_md(state, manifest))
        # index.jsonl is OWNED BY THE DRIVER(S): they write fail-loud,
        # append-only, one row per attempted solve including error rows
        # (timeout / no-claims / exception / bad-json). The legacy poller
        # opened it in mode "w" and truncate-rewrote an OK-only summary,
        # silently wiping the driver's failure records on every poll.
        # Disabled by default. Set EXP_V2_POLLER_WRITE_INDEX=1 to opt in.
        if os.environ.get("EXP_V2_POLLER_WRITE_INDEX") == "1":
            n = write_index_jsonl(state, manifest, WT / "runs/_experiment_v2/index.jsonl")
            print(f"[{_ts()}] STATUS written; index rows={n} (legacy mode)",
                  flush=True)
        else:
            print(f"[{_ts()}] STATUS written; index left to driver (append-only)",
                  flush=True)
        if a.loop <= 0:
            break
        time.sleep(a.loop)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
