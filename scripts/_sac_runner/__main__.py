"""CLI: python -m scripts._sac_runner {run,check,pilot}."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from scripts._runner._files import read_json, read_yaml, write_json

from ._driver import complete_outcome, evaluate, load_image_manifest, run

PILOT_DIR = Path(__file__).resolve().parent / "pilot"


def toy_expected(project: Path) -> dict:
    """The toy project's answer, computed from its own data (no benchmark)."""
    threshold = float(read_yaml(project / "config" / "PARAMS.yaml")["THRESHOLD"])
    with open(project / "data" / "raw.csv", newline="") as fh:
        scores = [float(r["score"]) for r in csv.DictReader(fh)]
    kept = [s for s in scores if s >= threshold]
    return {"MEAN": round(sum(kept) / len(kept), 3), "N": len(kept)}


def parse_answer(text: str | None) -> dict | None:
    if not text:
        return None
    out = {}
    for tok in text.replace(",", " ").split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            try:
                out[k.strip().upper()] = float(v)
            except ValueError:
                continue
    return out or None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts._sac_runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="one arm, one task, through SAC")
    r.add_argument("--arm", required=True)
    r.add_argument("--project", required=True)
    r.add_argument("--task", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--budget-s", type=int, default=2_700)
    r.add_argument("--no-check", action="store_true")
    r.add_argument("--keep", action="store_true", help="keep spec/runtime/run root")
    c = sub.add_parser("check", help="re-run the evaluation of a finished run")
    c.add_argument("out")
    o = sub.add_parser("outcome", help="complete an unfinalized SAC outcome from the collected state.db")
    o.add_argument("out")
    p = sub.add_parser("pilot", help="toy project x arms (no benchmark material)")
    p.add_argument("--out", required=True)
    p.add_argument("--arms", default="A0,A3")
    p.add_argument("--budget-s", type=int, default=2_700)
    a = ap.parse_args(argv)

    if a.cmd == "run":
        res = run(
            a.arm,
            a.project,
            a.task,
            a.out,
            budget_s=a.budget_s,
            check=not a.no_check,
            keep=a.keep,
        )
        print(res.get("answer"), res.get("manipulation_check"))
        return 0
    if a.cmd == "outcome":
        out = Path(a.out)
        res = read_json(out / "result.json")
        complete_outcome(out, res, out / "driver.log")
        write_json(out / "result.json", res)
        print({k: (res.get("sac_outcome") or {}).get(k) is not None for k in ("tool_calls", "files", "token_usage", "derived_by")})  # fmt: skip
        return 0
    if a.cmd == "check":
        img = Path(load_image_manifest()["image_path"])
        print(evaluate(Path(a.out), img)["summary"])
        return 0
    project, task = PILOT_DIR / "toy_project", PILOT_DIR / "task_toy.txt"
    expected = toy_expected(project)
    rows = []
    for arm in a.arms.split(","):
        out = Path(a.out) / arm
        try:
            res = run(arm, project, task, out, budget_s=a.budget_s)
        except Exception as exc:  # stx-allow: fallback (reason: one arm's failure is recorded in the pilot table, never hidden)
            rows.append({"arm": arm, "error": f"{type(exc).__name__}: {exc}"})
            continue
        got = parse_answer(res.get("answer"))
        mc = res.get("manipulation_check") or {}
        rows.append(
            {
                "arm": arm,
                "run_id": res["run_id"],
                "completion": res.get("completion"),
                "agent_wall_s": res.get("agent_wall_s"),
                "answer": res.get("answer"),
                "correct": bool(got)
                and got.get("MEAN") == expected["MEAN"]
                and got.get("N") == expected["N"],
                "token_totals": (res.get("hermes_usage") or {}).get("token_totals"),
                "claims_registered": mc.get("claims_registered"),
                "verify_strict_exit": mc.get("verify_strict_exit"),
                "all_scripts_session": mc.get("all_scripts_session"),
                "undelivered_factors": (res.get("to_home") or {}).get("undelivered"),
            }
        )
    write_json(Path(a.out) / "pilot_summary.json", {"expected": expected, "rows": rows})
    for row in rows:
        print(row)
    return 0


if __name__ == "__main__":
    sys.exit(main())
