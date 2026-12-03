"""CLI: python -m scripts._runner {run,check,probe-keys,arms,neutral-project,submission}."""

from __future__ import annotations

import argparse
import sys

from ._arms import load_arms
from ._check import manipulation_check
from ._files import read_json, write_json
from ._keys import DEFAULT_KEY_VARS, ROTATION_STATE, alive, next_key, probe_keys
from ._neutral import dataset_submission, neutral_project
from ._run import run


def _summary(res: dict) -> dict:
    keep = (
        "run_id",
        "arm",
        "key_var",
        "agent_exit_code",
        "hermes_exit_code",
        "tokens",
        "duration_ms",
        "agent_wall_s",
        "answer",
        "stx_gate",
        "error",
    )
    out = {k: res.get(k) for k in keep}
    eg = res.get("egress") or {}
    out["egress"] = {k: eg.get(k) for k in ("mode", "blocked_total", "allowed")}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts._runner")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run one arm once in the container")
    r.add_argument("--arm", required=True)
    r.add_argument(
        "--project", required=True, help="project dir (copied, never mutated)"
    )
    r.add_argument(
        "--task", required=True, help="task text file (identical across arms)"
    )
    r.add_argument("--out", required=True)
    r.add_argument("--image", required=True)
    r.add_argument(
        "--key-var", help="env var NAME; default: next alive slot (round-robin)"
    )
    r.add_argument("--skills", help="comma list overriding the arm's skills")
    r.add_argument(
        "--agents-md", help="path overriding the arm's AGENTS.md ('none' = drop)"
    )
    r.add_argument("--max-turns", type=int, default=60)
    r.add_argument("--budget-s", type=int, default=900)
    r.add_argument("--trace", action="store_true", help="E1: strace the agent tree")
    r.add_argument("--keep-stage", action="store_true")
    r.add_argument(
        "--dry-run", action="store_true", help="stop after the env assertion"
    )
    r.add_argument(
        "--check", action="store_true", help="run the manipulation check after"
    )
    r.add_argument(
        "--egress",
        choices=("allowlist", "open"),
        default="allowlist",
        help="allowlist (default): model endpoint + PyPI only, every blocked "
        "attempt logged; open: host network, DEBUGGING ONLY (recorded)",
    )

    c = sub.add_parser("check", help="manipulation check of a finished run")
    c.add_argument("out")
    c.add_argument("--image")

    k = sub.add_parser("probe-keys", help="liveness of key slots (names only)")
    k.add_argument("--vars", default=",".join(DEFAULT_KEY_VARS))

    sub.add_parser("arms", help="list arms")

    n = sub.add_parser(
        "neutral-project", help="dataset task dir -> neutral solver project"
    )
    n.add_argument("task_dir", help="prepared task dir (input/ + task.jsonl)")
    n.add_argument("out", help="new project dir handed to the solver")
    n.add_argument("--mapping", required=True, help="q-id -> task-id (operator side)")
    n.add_argument("--eval-dir", default=None,
                   help="the dataset's eval/ (default: <bench>/eval of the capsule dir)")  # fmt: skip

    s = sub.add_parser(
        "submission", help="solver answers.json -> dataset submission array"
    )
    s.add_argument("answers", help="the run's workdir/answers.json (may be missing)")
    s.add_argument("--mapping", required=True)
    s.add_argument("--out", required=True)

    a = ap.parse_args(argv)
    if a.cmd == "neutral-project":
        doc = neutral_project(a.task_dir, a.out, a.mapping, a.eval_dir)
        print(f"{doc['project']}: {len(doc['ids'])} question(s)")
        return 0
    if a.cmd == "submission":
        rows = dataset_submission(a.answers, a.mapping)
        write_json(a.out, rows)
        n_ans = sum(r["answer"] is not None for r in rows)
        print(f"{a.out}: {n_ans}/{len(rows)} answered")
        return 0
    if a.cmd == "arms":
        for arm in load_arms().values():
            print(f"{arm.name} [{arm.status}] {arm.description}")
        return 0
    if a.cmd == "probe-keys":
        res = probe_keys(a.vars.split(","))
        for var, r_ in res.items():
            print(f"{var}: {r_['verdict']} ({r_['reason']})")
        return 0 if alive(res) else 1
    if a.cmd == "check":
        rep = manipulation_check(a.out, a.image)
        print(rep["summary"])
        return 0
    key_var = a.key_var or next_key(alive(probe_keys()), ROTATION_STATE)
    agents_md = (
        ... if a.agents_md is None else (None if a.agents_md == "none" else a.agents_md)
    )
    res = run(
        a.arm,
        a.project,
        a.task,
        a.out,
        key_var,
        a.image,
        skills=a.skills.split(",") if a.skills is not None else None,
        agents_md=agents_md,
        max_turns=a.max_turns,
        budget_s=a.budget_s,
        trace=a.trace,
        keep_stage=a.keep_stage,
        dry_run=a.dry_run,
        egress=a.egress,
    )
    if a.check and not a.dry_run:
        res["manipulation_check"] = manipulation_check(a.out)["summary"]
        write_json(f"{a.out}/result.json", {**read_json(f"{a.out}/result.json"), **res})
    print(_summary(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
