"""Operator-side evaluation of finished scripts/_runner runs (DEVELOPMENT batches).

    python -m scripts._batch_eval run RUN_DIR --mapping MAP.json --dataset-root ROOT
    python -m scripts._batch_eval table BATCH_DIR          # per-run + per-arm markdown

Per run (written to RUN_DIR/eval/): env assert, manipulation check summary,
answer score vs the operator oracle (host-side scitex-dataset), tokens/time,
egress counts; E1 scored INSIDE the image with scripts._capture_recall against
a CLONE of the run database; E2 per claim: ``clew slice`` levels 0/1/2 and a
sufficiency re-execution of the level-1 slice in a fresh sandbox (inside the
image, no network while the slice runs).

Nothing here is given to a solver. The run's evidence is never mutated: the
store is cloned (createdb -T), the workdir is bound read-only or copied.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from scripts._runner import _store
from scripts._runner._files import read_json, write_json
from scripts._runner._layout import STAGE_ROOT

from ._aggregate import report
from ._e1 import e1, per_unit
from ._e2 import _image_packages, e2
from ._facts import egress, score
from ._replay_plan import agent_project


def evaluate(run: Path, mapping: Path, dataset_root: Path) -> dict:
    ev = run / "evaluation"
    ev.mkdir(exist_ok=True)
    res = read_json(run / "result.json")
    mc = (
        read_json(run / "manipulation_check.json")
        if (run / "manipulation_check.json").is_file()
        else {}
    )
    env = (
        read_json(run / "env_assert.json")
        if (run / "env_assert.json").is_file()
        else {}
    )
    image = Path(res["image"])
    out: dict = {
        "cell": run.name, "arm": res["arm"], "run_id": res["run_id"], "key_var": res.get("key_var"),
        "error": res.get("error"), "agent_exit_code": res.get("agent_exit_code"),
        "hermes_exit_code": res.get("hermes_exit_code"),
        "env_assert_pass": env.get("pass"), "post_drift": env.get("post_drift"),
        "manipulation": mc.get("summary"), "stx_gate": res.get("stx_gate"),
        "tokens": res.get("tokens"), "agent_wall_s": res.get("agent_wall_s"),
        "duration_ms": res.get("duration_ms"),
    }  # fmt: skip
    try:
        out["score"] = score(run, mapping, dataset_root, ev)
    except (
        Exception
    ) as exc:  # stx-allow: fallback (reason: recorded per run, never hidden)
        out["score"] = {"error": f"{type(exc).__name__}: {exc}"}
    out["egress"] = egress(run, res)
    out["log_bytes"] = {
        n: (run / n).stat().st_size
        for n in ("strace.log", "transcript.jsonl")
        if (run / n).is_file()
    }
    clone = f"ev_{res['run_id']}"
    _store.drop_db(clone)
    _store.create_db(clone, template=res["store"]["db"])
    try:
        sessions = [r["session_id"] for r in (mc.get("store") or {}).get("runs") or []]
        # A0 (no session) is scored too: its truth set is the denominator
        out["e1"] = e1(run, ev, image, clone, sessions, project=agent_project(res))
        pk = _image_packages(
            image, STAGE_ROOT / "_ev_image_pkgs" / f"{image.stem}.json"
        )
        out["e2"] = (
            e2(run, ev, image, clone, pk, res["run_id"], project=agent_project(res))
            if (mc.get("summary") or {}).get("claims_registered")
            else {"n_claims": 0}
        )
    finally:
        _store.drop_db(clone)
    write_json(ev / "summary.json", out)
    return out


def _dir_run_id(rd: Path) -> str:
    """The database-name stem of a probe (``probe-<name>``) or replay
    (``<label>-<cell>``, run id in its summary) directory."""
    if rd.name.startswith("probe-"):
        return "probe_" + rd.name[len("probe-") :]
    s = read_json(rd / "evaluation" / "summary.json")
    return f"{s['label']}_{s['run_id']}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts._batch_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("run_dir")
    r.add_argument("--mapping", required=True)
    r.add_argument("--dataset-root", required=True)
    t = sub.add_parser("table")
    t.add_argument("batch_dir")
    g = sub.add_parser(
        "refresh", help="recompute the egress audit and E1 classes from stored reports"
    )
    g.add_argument("batch_dir")
    p = sub.add_parser(
        "replay",
        help="re-execute finished runs' @session scripts under an image, score E1/E2",
    )
    p.add_argument("run_dirs", nargs="+")
    p.add_argument("--image", required=True)
    p.add_argument(
        "--label", required=True, help="stack label, e.g. old / new ([a-z0-9]+)"
    )
    p.add_argument("--out-root", required=True)
    p.add_argument("--jobs", type=int, default=3)
    q = sub.add_parser("replay-table", help="markdown comparison of replay labels")
    q.add_argument("out_root")
    q.add_argument("--labels", nargs="+", required=True)
    e = sub.add_parser(
        "probes", help="run the synthetic E2 probe projects under an image, score E1/E2"
    )
    e.add_argument("--image", required=True)
    e.add_argument("--out-root", required=True)
    e.add_argument("--only", nargs="+", help="probe names (default: all)")
    et = sub.add_parser("probes-table", help="markdown table of probe results")
    et.add_argument("out_root")
    m = sub.add_parser(
        "minimality",
        help="E2 minimality (node ablation) + size of finished probe/replay dirs",
    )
    m.add_argument("out_dirs", nargs="+")
    m.add_argument("--image", required=True)
    m.add_argument("--jobs", type=int, default=4)
    ms = sub.add_parser(
        "minimality-size",
        help="recompute the size part of kept minimality.json files (no re-execution)",
    )
    ms.add_argument("out_dirs", nargs="+")
    mt = sub.add_parser("minimality-table", help="markdown table of minimality.json")
    mt.add_argument("out_root")
    mt.add_argument("--prefix", nargs="+", default=["probe-"])
    p.add_argument(
        "--minimality", action="store_true", help="also run E2 minimality + size"
    )
    a = ap.parse_args(argv)
    if a.cmd == "minimality-size":
        from ._minimality import resize

        for d in a.out_dirs:
            m = resize(Path(d))
            print(d, "size recomputed" if "claims" in m else f"skipped: {m.get('error')}", flush=True)  # fmt: skip
        return 0
    if a.cmd in ("minimality", "minimality-table"):
        from ._minimality import minimality
        from ._minimality import table as mtable

        if a.cmd == "minimality":
            for d in a.out_dirs:
                minimality(Path(d), Path(a.image), _dir_run_id(Path(d)), jobs=a.jobs)
                print(d, "minimality done", flush=True)
            return 0
        print(mtable(Path(a.out_root), a.prefix))
        return 0
    if a.cmd in ("probes", "probes-table"):
        from ._minimality import table as mtable
        from ._probes import probe_names, run_probe, table

        if a.cmd == "probes":
            failed = 0
            for name in a.only or probe_names():
                out = run_probe(name, Path(a.image), Path(a.out_root))
                failed += not out["judge"]["pass"]
                print(name, "PASS" if out["judge"]["pass"] else "FAIL", out["judge"]["checks"], flush=True)  # fmt: skip
            print(table(Path(a.out_root)))
            print(mtable(Path(a.out_root), ["probe-"]))
            return int(failed > 0)
        print(table(Path(a.out_root)))
        return 0
    if a.cmd == "replay":
        from concurrent.futures import ThreadPoolExecutor

        from ._replay import replay

        def one(d):
            try:
                out = replay(Path(d), Path(a.image), a.label, Path(a.out_root))
                if a.minimality:
                    from ._minimality import minimality

                    rd = Path(a.out_root) / f"{a.label}-{Path(d).name}"
                    minimality(rd, Path(a.image), _dir_run_id(rd), jobs=1)
            except Exception as exc:  # stx-allow: fallback (reason: one cell's failure is reported, the batch goes on)
                print(d, a.label, "FAILED", f"{type(exc).__name__}: {exc}", flush=True)
                return 1
            print(out["cell"], a.label, out["replay"], flush=True)
            return 0

        with ThreadPoolExecutor(a.jobs) as pool:
            return int(any(pool.map(one, a.run_dirs)))
    if a.cmd == "replay-table":
        from ._replay_table import table

        print(table(Path(a.out_root), a.labels))
        return 0
    if a.cmd == "refresh":
        for p in sorted(Path(a.batch_dir).glob("*/evaluation/summary.json")):
            run = p.parent.parent
            out = read_json(p)
            out["egress"] = egress(run, read_json(run / "result.json"))
            if (p.parent / "e1.json").is_file():  # re-classify from the stored report
                out["e1"] = per_unit(read_json(p.parent / "e1.json"), run / "workdir")
            write_json(p, out)
        return 0
    if a.cmd == "run":
        out = evaluate(Path(a.run_dir), Path(a.mapping), Path(a.dataset_root))
        print({k: out.get(k) for k in ("cell", "score", "egress")})
        return 0
    print(report(Path(a.batch_dir)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
