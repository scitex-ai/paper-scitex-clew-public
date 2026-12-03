"""E5 part 1 — RECORDING OVERHEAD: the same steps under each condition.

Conditions (env of the unit's container; everything else identical):

* ``full``    — normal use: @stx.session + stx.io + Clew (store, lineage
                hooks, audit-hook ``open`` capture). Nothing set.
* ``noaudit`` — Clew's supported partial opt-outs ``SCITEX_CLEW_AUDIT_CAPTURE=0``
                and ``SCITEX_CLEW_EXTERNAL_CAPTURE=0``: no ``open`` capture;
                stx.io lineage and session records remain.
* ``noclew``  — session + io with recording OFF through Clew's supported
                whole-capture switch ``SCITEX_CLEW_CAPTURE=0`` (scitex-clew >=
                0.30.0): the hooks open no run, record no file, install no
                audit hook. Clew is still imported and explicit calls in a
                script (``clew.add_claim``) still run. Checked: the unit's
                store holds no run / file / lineage rows.
* ``noclewstub`` — optional cross-check (``extra_conditions``): the former
                baseline, ``PYTHONPATH`` carries the ``shim/noclew``
                sitecustomize, which serves ``scitex_clew`` as an inert stub
                (Clew not even imported; explicit calls do nothing). Checked:
                the unit's store stays empty. Runs the ``noclew`` steps.
* ``plain``   — no SciTeX at all: the synthetic project's ``plain/`` twins
                (same arithmetic, same output paths). Only synthetic projects.

Every unit is one container run against a fresh copy of the staged project,
a fresh home (warm caches), an empty /tmp and a FRESH private database. Units
are run in a seeded random order (warm-ups first, one per workload x
condition, discarded), ``jobs`` at a time.
"""

from __future__ import annotations

import random
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts._batch_eval._common import _apptainer, _dsn
from scripts._fault_eval._build import root_tag
from scripts._runner import _store
from scripts._runner._files import read_json, write_json

from . import _measure, _workloads

E5_INNER = Path(__file__).resolve().parent
SHIM = E5_INNER / "shim"
C_PROJECT = "/work/project"


def cond_env(cond: str) -> dict:
    if cond == "noaudit":
        return {"SCITEX_CLEW_AUDIT_CAPTURE": "0", "SCITEX_CLEW_EXTERNAL_CAPTURE": "0"}
    if cond == "noclew":
        return {"SCITEX_CLEW_CAPTURE": "0"}
    if cond == "noclewstub":
        return {"PYTHONPATH": "/e5shim/noclew"}
    if cond in ("full", "plain"):
        return {}
    raise ValueError(cond)


def schedule(recs: list[dict], repeats: int, seed: int) -> list[dict]:
    """Warm-ups (shuffled) then every timed (workload, condition, repeat), shuffled."""
    rng = random.Random(seed)
    warm = [{"key": r["key"], "cond": c, "rep": -1} for r in recs for c in r["conditions"]]  # fmt: skip
    timed = [{"key": r["key"], "cond": c, "rep": i} for r in recs for c in r["conditions"] for i in range(repeats)]  # fmt: skip
    rng.shuffle(warm)
    rng.shuffle(timed)
    return [{**u, "order": n} for n, u in enumerate(warm + timed)]


def unit_name(u: dict) -> str:
    return f"{u['cond']}-{'warm' if u['rep'] < 0 else u['rep']}"


def run_unit(rec: dict, u: dict, image: Path, out_root: Path, keep: bool = False) -> dict:  # fmt: skip
    root = out_root / rec["key"] / "units" / unit_name(u)
    res_path = root / "result.json"
    if res_path.is_file():
        return read_json(res_path)
    db = f"e5u_{root_tag(out_root)}_{u['order']}"
    _workloads.make_unit_dirs(rec, out_root, root)
    write_json(root / "plan" / "steps.json", {"steps": rec["steps"][u["cond"]], "timeout": 3_600})  # fmt: skip
    _store.drop_db(db)
    _store.create_db(db)
    areas = {"workdir": root / "workdir", "home": root / "home", "tmp": root / "work"}
    before = {a: _measure.snapshot(p) for a, p in areas.items()}
    db0 = _measure.db_stats(db)
    t0 = time.time()
    rc = _apptainer(image, [(root / "workdir", C_PROJECT), (E5_INNER, "/e5bin:ro"), (SHIM, "/e5shim:ro"), (root / "plan", "/plan")],
                    ["python", "/e5bin/_inner.py", "steps", "/plan/steps.json", "/plan/timing.json"],
                    pwd=C_PROJECT, env={"SCITEX_STORE_DSN": _dsn(db), **cond_env(u["cond"])},
                    overlay=_workloads.overlay_of(rec, out_root), home=root / "home",
                    workdir=root / "work", log=root / "unit.log", timeout=6 * 3_600)  # fmt: skip
    container_s = time.time() - t0
    timing = read_json(root / "plan" / "timing.json") if (root / "plan" / "timing.json").is_file() else {}  # fmt: skip
    files = _measure.merge(*(_measure.written(before[a], _measure.snapshot(p), a) for a, p in areas.items()))  # fmt: skip
    db1 = _measure.db_stats(db)
    _store.drop_db(db)
    st = timing.get("steps") or []
    row = {"key": rec["key"], "source": rec["source"], "kind": rec["kind"], **u,
           "container_rc": rc, "container_s": round(container_s, 3),
           "steps_rc": [s["rc"] for s in st], "n_steps": len(st),
           "wall_s": sum(s["wall_s"] for s in st), "cpu_s": sum(s["cpu_s"] for s in st),
           "user_s": sum(s["user_s"] for s in st), "sys_s": sum(s["sys_s"] for s in st),
           "maxrss_kb": max((s["maxrss_kb"] for s in st), default=None),
           "step_wall_s": [round(s["wall_s"], 4) for s in st],
           "load_before": st[0]["load_before"] if st else None,
           "files": files, "db_before": db0, "db": {k: db1[k] for k in ("tables", "rows", "bytes")},
           "db_rows_by_table": db1["rows_by_table"]}  # fmt: skip
    if not timing:
        row["error"] = f"no timing (container rc={rc}); see {root / 'unit.log'}"
    write_json(res_path, row)
    if not keep:
        for d in ("workdir", "home", "work"):
            shutil.rmtree(root / d, ignore_errors=True)
    return row


EXTRA_CONDITIONS = ("noclewstub",)


def with_extra(rec: dict, extra: tuple[str, ...]) -> dict:
    """``rec`` with each extra condition added; it runs the ``noclew`` steps."""
    bad = [c for c in extra if c not in EXTRA_CONDITIONS]
    if bad:
        raise ValueError(f"unknown extra condition(s) {bad}; known {EXTRA_CONDITIONS}")
    add = [c for c in extra if c not in rec["conditions"]]
    return {**rec, "conditions": [*rec["conditions"], *add],
            "steps": {**rec["steps"], **{c: rec["steps"]["noclew"] for c in add}}}  # fmt: skip


def run(sources: list[str], image: Path, out_root: Path, repeats: int, seed: int, jobs: int,
        keep: bool = False, extra_conditions: tuple[str, ...] = ()) -> list[dict]:  # fmt: skip
    """``extra_conditions`` adds cross-check conditions to these sources; units
    already measured under ``out_root`` are reused, so a later invocation with
    a subset of sources and an extra condition only runs the new units."""
    recs = [with_extra(_workloads.stage(s, image, out_root, seed), tuple(extra_conditions)) for s in sources]  # fmt: skip
    by_key = {r["key"]: r for r in recs}
    units = schedule(recs, repeats, seed)
    name = "schedule.json" if not extra_conditions else f"schedule-{'-'.join(extra_conditions)}.json"  # fmt: skip
    write_json(out_root / name, {"seed": seed, "repeats": repeats, "jobs": jobs, "units": units})  # fmt: skip
    with ThreadPoolExecutor(jobs) as pool:
        rows = list(pool.map(lambda u: run_unit(by_key[u["key"]], u, image, out_root, keep), units))  # fmt: skip
    return rows


def collect(out_root: Path) -> list[dict]:
    return [read_json(p) for p in sorted(out_root.glob("*/units/*/result.json"))]
