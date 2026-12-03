"""E3 — is the Clew trace faithful under planted faults? (DEVELOPMENT harness)

    python -m scripts._fault_eval run --image SIF --out-root DIR --seed N \\
        [--per-class K] [--controls C] [--jobs J] [--reuse-base] [--keep] SOURCE ...
    python -m scripts._fault_eval table DIR
    python -m scripts._fault_eval rescore DIR   # re-score kept verify outputs, then table
    python -m scripts._fault_eval claims DIR    # re-score per REGISTERED claim (``_claims``)

SOURCE is ``probe:<name>`` (``scripts/_batch_eval/probes``) or ``run:<RUN_DIR>``
(a finished batch run, replayed from its final workdir). Each project is
built once (``_build``), then copied once per planted fault and per control
(``_copy``: own workdir, home, /tmp and a cloned store), planted (``_faults``),
verified with ``clew verify --strict`` plus ``clew chain`` over the full chain
and the level-1 slice, and scored against what was planted (``_score``, per
copy; ``_claims``, per registered claim — the primary E3 framing).
Everything runs in the solver image with network none and private databases.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from scripts._runner._files import read_json, write_json

from ._claims import (
    baseline_states,
    fault_breakdown,
    fault_table,
    raw_values,
    score_project,
    untouched_table,
)
from ._run import run_project
from ._score import baseline_table, breakdown, score, table


def summarize(out_root: Path) -> str:
    projects = [read_json(p) for p in sorted(out_root.glob("*/project.json"))]
    used = [p for p in projects if not p.get("excluded")]
    rows = [r for p in used for r in p.get("results") or []]
    avail = {p["key"]: p.get("available") or {} for p in used}
    seeds = sorted({p.get("seed") for p in used})
    head = f"projects: {len(used)} scored, {len(projects) - len(used)} excluded; seed(s) {seeds}\n\n"  # fmt: skip
    excl = "".join(f"- excluded `{p['key']}`: {p['excluded']}\n" for p in projects if p.get("excluded"))  # fmt: skip
    base = (
        "Untouched baselines (before any plant):\n\n" + baseline_table(projects) + "\n"
    )
    return (head + excl + ("\n" if excl else "") + base + table(rows, avail)
            + "\nBreakdown (material: probe = synthetic probe project, agent project = replayed batch run):\n\n"
            + breakdown(rows))  # fmt: skip


def rescore(out_root: Path) -> int:
    """Re-score every scored copy from its kept ``plan/verify.json`` against
    its planned fault (``plan.json``), after a change to the scoring rule.
    Nothing is re-run; returns the number of copies re-scored."""
    n = 0
    for pj in sorted(out_root.glob("*/project.json")):
        proj = read_json(pj)
        if proj.get("excluded"):
            continue
        plans = {c["copy_id"]: c for c in read_json(pj.parent / "plan.json")["copies"]}
        mode = proj.get("verify_mode") or "strict"
        for row in proj.get("results") or []:
            vj = pj.parent / "copies" / row["copy_id"] / "plan" / "verify.json"
            if row.get("status") != "scored" or not vj.is_file():
                continue
            ver = read_json(vj)
            both = {
                m: score(plans[row["copy_id"]], ver, m) for m in ("strict", "default")
            }
            row.update(score=both[mode], scores=both)
            write_json(pj.parent / "copies" / row["copy_id"] / "result.json", row)
            n += 1
        write_json(pj, proj)
    return n


def claims_summary(out_root: Path) -> str:
    """E3 per registered claim from the kept outputs (nothing re-run); writes
    ``claims_summary.json`` (every per-claim row and the tables)."""
    invs, rows, scored = {}, [], set()
    for pj in sorted(out_root.glob("*/project.json")):
        proj = read_json(pj)
        inv_p = pj.parent / "base" / "plan" / "inventory.json"
        if not inv_p.is_file():
            continue
        invs[proj["key"]] = inv = read_json(inv_p)
        if proj.get("excluded"):
            continue
        scored.add(proj["key"])
        copies = pj.parent / "copies"
        verifies = {
            r["copy_id"]: read_json(copies / r["copy_id"] / "plan" / "verify.json")
            for r in proj.get("results") or []
            if (copies / r["copy_id"] / "plan" / "verify.json").is_file()
        }
        rows += score_project(proj, read_json(pj.parent / "plan.json"), inv, verifies)
    raw_md, raw_rows = raw_values(invs)
    text = (f"projects: {len(scored)} scored, {len(invs) - len(scored)} excluded (baseline only); "
            f"registered-claim rows: {len(rows)}\n\n"
            "No fault — untouched projects, state of every registered claim (`clew verify --strict`):\n\n"
            + baseline_states(invs, scored)
            + "\nRegistered claims reached by the planted fault:\n\n" + fault_table(rows)
            + "\nRegistered claims no plant reaches (state must equal the untouched project's):\n\n"
            + untouched_table(rows)
            + "\nBreakdown of the claims reached (material, locator):\n\n" + fault_breakdown(rows)
            + "\nDescriptive: values not connected to their source by a locator, in the untouched projects:\n\n"
            + raw_md)  # fmt: skip
    write_json(out_root / "claims_summary.json", {"table_md": text, "rows": rows, "raw_values": raw_rows})  # fmt: skip
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts._fault_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("sources", nargs="+")
    r.add_argument("--image", required=True)
    r.add_argument("--out-root", required=True)
    r.add_argument("--seed", type=int, required=True)
    r.add_argument("--per-class", type=int, default=3)
    r.add_argument("--controls", type=int, default=1, help="copies per control kind (>= 1)")  # fmt: skip
    r.add_argument("--jobs", type=int, default=3)
    r.add_argument("--reuse-base", action="store_true", help="reuse an existing base build")  # fmt: skip
    r.add_argument("--keep", action="store_true", help="keep each copy's workdir")
    t = sub.add_parser("table")
    t.add_argument("out_root")
    rs = sub.add_parser("rescore", help="re-score kept verify outputs (nothing re-run)")
    rs.add_argument("out_root")
    cl = sub.add_parser("claims", help="re-score per registered claim (nothing re-run)")
    cl.add_argument("out_root")
    a = ap.parse_args(argv)
    if a.cmd == "claims":
        print(claims_summary(Path(a.out_root)))
        return 0
    if a.cmd == "rescore":
        print(f"re-scored {rescore(Path(a.out_root))} copies", file=sys.stderr)
    if a.cmd == "run":
        if a.controls < 1:
            ap.error(
                "--controls must be >= 1 (false alarms need a control per project)"
            )
        out_root = Path(a.out_root)
        for src in a.sources:
            out = run_project(src, Path(a.image), out_root, a.seed, a.per_class, a.controls,
                              a.jobs, rebuild=not a.reuse_base, keep=a.keep)  # fmt: skip
            print(src, out.get("excluded") or f"{len(out.get('results') or [])} copies", flush=True)  # fmt: skip
        text = summarize(out_root)
        write_json(out_root / "summary.json", {"table_md": text})
    print(summarize(Path(a.out_root)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
