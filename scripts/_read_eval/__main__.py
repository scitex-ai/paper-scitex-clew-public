"""E4 — is the minimal DAG readable? (DEVELOPMENT harness)

    python -m scripts._read_eval materials --e3-root DIR --out DIR --seed N \\
        [--per-class K] [--controls C] [--image SIF] [--jobs J] [--keep-work]
    python -m scripts._read_eval design --materials DIR --readers R --seed N
    python -m scripts._read_eval specs --materials DIR [--budget-s S]   # SAC specs, NOT launched
    python -m scripts._read_eval dryrun --materials DIR --reader {oracle,random} --seed N
    python -m scripts._read_eval calibrate --materials DIR [--seeds 200]  # type-I rate, random reader
    python -m scripts._read_eval launch --materials DIR --runs DIR --units U1,U2 [--jobs 2]  # LIVE, via SAC
    python -m scripts._read_eval score --materials DIR --runs DIR      # score run dirs
    python -m scripts._read_eval effort --materials DIR --runs DIR     # where readers spent their reading

``materials`` turns E3 planted copies (``_items``) into items with two reader
packets each (``_packets``); the planted KEY goes to ``<out>/key/``, never
into a packet. ``design`` assigns the within-item crossover (``_design``).
``specs`` emits one SAC spec per unit without launching (``_launch``).
``dryrun`` answers every unit with a deterministic reader and scores it
(``_readers``, ``_score``); ``score`` scores ``_sac_runner``-layout run dirs
(``<runs>/<unit_id>/``) the same way.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts._runner._files import read_json, write_json
from scripts._runner._layout import IMAGE_MANIFEST

from . import _design, _effort, _items, _launch, _packets, _readers, _score
from ._outcome import from_sac_run, record
from ._question import answer_text


def materials(e3_root: Path, out: Path, seed: int, per_class: int, n_controls: int,
              image: str | None, jobs: int, keep_work: bool) -> dict:  # fmt: skip
    picked, avail = _items.select(e3_root, seed, per_class, n_controls)
    # The tracked solver image by default: the Clew-condition packet is the
    # reviewer export, which needs scitex-live-paper + clew >= 0.34 in it.
    img = Path(image or read_json(IMAGE_MANIFEST)["image_path"])

    def one(r):
        return _packets.build_item(e3_root, r["project"], r["plant"], r["row"], img, out, seed, keep_work)  # fmt: skip

    with ThreadPoolExecutor(jobs) as pool:
        metas = list(pool.map(one, picked))
    built = [m for m in metas if m["status"] == "built"]
    doc = {"e3_root": str(e3_root), "image": str(img), "seed": seed, "per_class": per_class, "controls": n_controls,
           "available": avail, "n_selected": len(metas), "n_built": len(built),
           "failed": [{"item_id": m["item_id"], "error": m.get("error")} for m in metas if m["status"] != "built"],
           "not_reproducing_e3": [m["item_id"] for m in built if not m["reproduces_e3"]],
           "leaks": {m["item_id"]: {c: m["packets"][c]["leaks"] for c in ("slice", "raw") if m["packets"][c]["leaks"]}
                     for m in built if any(m["packets"][c]["leaks"] for c in ("slice", "raw"))},
           # the reader-facing list: blinded ids + the design stratum only
           "items": [{"item_id": m["item_id"], "stratum": _items._stratum(m["fault"])} for m in built]}  # fmt: skip
    write_json(out / "materials.json", doc)
    return doc


def keys(mat: Path) -> dict[str, dict]:
    return {p.stem: read_json(p) for p in sorted((mat / "key").glob("*.json"))}


def score_outcomes(mat: Path, outcomes: list[dict], seed: int, out: Path) -> dict:
    ks = keys(mat)
    rows = [_score.score_unit(o, ks[o["item_id"]]) for o in outcomes]
    an = _score.analyse(rows, seed)
    write_json(out / "scores.json", {"rows": rows, "analysis": an})
    (out / "table.md").write_text(_score.table(an))
    return an


def calibrate(mat: Path, n_seeds: int, alpha: float = 0.05) -> dict:
    """Type-I check of the analysis plan: the random reader has NO condition
    effect, so the share of seeds whose paired test rejects at ``alpha``
    estimates the false-positive rate of each comparison on this design."""
    design, ks = read_json(mat / "design.json"), keys(mat)
    tests = ("primary", "class_correct", "per_reader_localised")
    rej = {t: 0 for t in tests}
    defined = {t: 0 for t in tests}
    for seed in range(n_seeds):
        rows = []
        for u in design["units"]:
            ans = _readers.random_answer(ks[u["item_id"]], u["unit_id"], seed)
            rows.append(
                _score.score_unit(
                    record(u, answer_text=answer_text(ans)), ks[u["item_id"]]
                )
            )
        faults = [r for r in rows if not r["control"]]
        res = {"primary": _score.paired(*_score._by_item(faults, "localised"), "p"),
               "class_correct": _score.paired(*_score._by_item(faults, "class_correct"), "c"),
               "per_reader_localised": _score.paired(*_score._by_reader(faults, "localised"), "r")}  # fmt: skip
        for t, r in res.items():
            if r.get("test"):
                defined[t] += 1
                rej[t] += r["test"]["pvalue"] < alpha
    out = {"n_seeds": n_seeds, "alpha": alpha, "units": len(design["units"]),
           "rejections": rej, "test_defined": defined,
           "type1_rate": {t: rej[t] / n_seeds for t in tests}}  # fmt: skip
    write_json(mat / "dryrun" / "calibration.json", out)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts._read_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("materials")
    m.add_argument("--e3-root", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--seed", type=int, required=True)
    m.add_argument("--per-class", type=int, default=4)
    m.add_argument("--controls", type=int, default=8)
    m.add_argument(
        "--image",
        help="default: the tracked solver image (scripts/solver_image/image.lock.json)",
    )
    m.add_argument("--jobs", type=int, default=3)
    m.add_argument("--keep-work", action="store_true")
    d = sub.add_parser("design")
    d.add_argument("--materials", required=True)
    d.add_argument("--readers", type=int, required=True)
    d.add_argument("--seed", type=int, required=True)
    s = sub.add_parser("specs", help="emit SAC specs per unit; launches nothing")
    s.add_argument("--materials", required=True)
    s.add_argument("--budget-s", type=int, default=_launch.DEFAULT_BUDGET_S)
    r = sub.add_parser("dryrun")
    r.add_argument("--materials", required=True)
    r.add_argument("--reader", choices=_readers.READERS, required=True)
    r.add_argument("--seed", type=int, required=True)
    k = sub.add_parser(
        "calibrate", help="type-I rate of the paired tests under the random reader"
    )
    k.add_argument("--materials", required=True)
    k.add_argument("--seeds", type=int, default=200)
    lc = sub.add_parser(
        "launch", help="run the named units LIVE through SAC (<= 2 at once)"
    )
    lc.add_argument("--materials", required=True)
    lc.add_argument("--runs", required=True)
    lc.add_argument(
        "--units", required=True, help="comma-separated unit ids of design.json"
    )
    lc.add_argument("--budget-s", type=int, default=_launch.DEFAULT_BUDGET_S)
    lc.add_argument("--jobs", type=int, default=1)
    ef = sub.add_parser(
        "effort", help="per-unit reading allocation from SAC's tool-call log"
    )
    ef.add_argument("--materials", required=True)
    ef.add_argument("--runs", required=True)
    c = sub.add_parser("score")
    c.add_argument("--materials", required=True)
    c.add_argument("--runs", required=True)
    a = ap.parse_args(argv)
    mat = Path(a.materials if a.cmd != "materials" else a.out)

    if a.cmd == "materials":
        doc = materials(Path(a.e3_root), mat, a.seed, a.per_class, a.controls, a.image, a.jobs, a.keep_work)  # fmt: skip
        print({k: doc[k] for k in ("n_selected", "n_built", "failed", "not_reproducing_e3", "leaks")})  # fmt: skip
    elif a.cmd == "design":
        items = read_json(mat / "materials.json")["items"]
        units = _design.assign(items, a.readers, a.seed)
        bal = _design.balance(units)
        write_json(mat / "design.json", {"seed": a.seed, "readers": a.readers, "balance": bal, "units": units})  # fmt: skip
        print(bal)
    elif a.cmd == "specs":
        plan = _launch.emit(
            mat, read_json(mat / "design.json"), mat / "sac_specs", a.budget_s
        )
        print({k: plan[k] for k in ("launched", "status", "units", "sac_card")})
    elif a.cmd == "dryrun":
        design = read_json(mat / "design.json")
        ks = keys(mat)
        runs = mat / "dryrun" / a.reader
        outs = [_readers.run_unit(a.reader, u, ks[u["item_id"]], runs / "runs" / u["unit_id"], a.seed) for u in design["units"]]  # fmt: skip
        an = score_outcomes(mat, outs, a.seed, runs)
        print(_score.table(an))
    elif a.cmd == "launch":
        rows = _launch.launch(mat, read_json(mat / "design.json"), a.units.split(","), Path(a.runs), a.budget_s, a.jobs)  # fmt: skip
        for row in rows:
            print(row, flush=True)
    elif a.cmd == "effort":
        doc = _effort.effort(mat, Path(a.runs))
        summ = _effort.summary(doc)
        write_json(Path(a.runs) / "effort.json", {**doc, "_summary": summ})
        for uid, e in doc.items():
            print(uid, e["condition"], e["fault"], {k: e.get(k) for k in ("n_tool_calls", "review_tool_calls", "share_calls_flagged", "base_share_flagged", "targeted_calls_flagged", "targeted_calls_unflagged", "planted_opened", "planted_claim_source_opened", "first_category")})  # fmt: skip
        print(_effort.table(summ))
    elif a.cmd == "calibrate":
        print(calibrate(mat, a.seeds))
    else:
        design = read_json(mat / "design.json")
        runs = Path(a.runs)
        # a unit without a run is scored as an invalid (missing) answer, never dropped
        outs = [from_sac_run(u, runs / u["unit_id"]) if (runs / u["unit_id"] / "result.json").is_file()
                else record(u, launcher="sac", completion="missing", synthetic=False) for u in design["units"]]  # fmt: skip
        missing = sum(1 for o in outs if o["completion"] == "missing")
        an = score_outcomes(mat, outs, design["seed"], runs)
        print(_score.table(an) + (f"\nunits without a run (scored as invalid): {missing}\n" if missing else ""))  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
