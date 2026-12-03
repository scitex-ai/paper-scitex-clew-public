"""One project end to end: build the base, plan the copies, plant, verify, score."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts._runner._files import read_json, write_json

from ._build import build, project_key, root_tag
from ._copy import drop_copy, make_copy, run_inner
from ._faults import Graph, plan_project
from ._score import score


def verify_mode(rec: dict) -> str | None:
    """Which verdict a project's copies are scored on. ``strict`` when the
    untouched baseline passes ``clew verify --strict``; ``default`` when only
    the default verify passes (strict fails on a warning-class finding, e.g.
    24 VALUE_UNCHECKED, so a strict false-alarm rate would be undefined);
    ``None`` (excluded) when the untouched baseline fails both."""
    if rec.get("baseline_verify_strict_rc") == 0:
        return "strict"
    if rec.get("baseline_verify_default_rc") == 0:
        return "default"
    return None


def _one(image: Path, out_root: Path, key: str, plant: dict, n: int, keep: bool, mode: str = "strict") -> dict:  # fmt: skip
    db = f"e3c_{root_tag(out_root)}_{key}"[:58] + f"_{n}"
    root = out_root / key / "copies" / plant["copy_id"]
    row = {"project": key, "copy_id": plant["copy_id"], "fault": plant["fault"],
           "node": plant["node"], "has_locator": plant.get("has_locator"),
           "detail": plant.get("detail"), "verify_mode": mode}  # fmt: skip
    if plant.get("refused"):
        row.update(status="plant_refused", error=plant["refused"])
        write_json(root / "result.json", row)
        return row
    try:
        make_copy(out_root, key, plant["copy_id"], db)
        write_json(root / "plan" / "plant.json", {"ops": plant["ops"]})
        pl = run_inner(image, out_root, key, root, db, ["plant", "/plan/plant.json"], "planted") if plant["ops"] else {"ops": []}  # fmt: skip
        failed = [o for o in pl.get("ops") or [] if not o.get("ok")]
        if pl.get("error") or failed or len(pl.get("ops") or []) != len(plant["ops"]):
            row.update(status="plant_failed", error=pl.get("error") or (failed[0].get("error") if failed else "ops missing"))  # fmt: skip
        else:
            row["plant"] = {k: v for o in pl["ops"] for k, v in o.items() if k in ("located_value_differs", "twin_output", "twin_session")}  # fmt: skip
            ver = run_inner(image, out_root, key, root, db, ["verify"], "verify")
            if ver.get("error"):
                row.update(status="verify_failed", error=ver["error"])
            else:
                both = {m: score(plant, ver, m) for m in ("strict", "default")}
                row.update(status="scored", score=both[mode], scores=both)
    except Exception as exc:  # stx-allow: fallback (reason: recorded as harness_error and counted, never scored)
        row.update(status="harness_error", error=f"{type(exc).__name__}: {exc}"[:800])
    finally:
        drop_copy(root, db, keep)
    write_json(root / "result.json", row)
    return row


def run_project(source: str, image: Path, out_root: Path, seed: int, per_class: int,
                n_controls: int = 1, jobs: int = 3, rebuild: bool = True, keep: bool = False) -> dict:  # fmt: skip
    key = project_key(source)
    bj = out_root / key / "base" / "build.json"
    rec = (
        build(source, image, out_root) if rebuild or not bj.is_file() else read_json(bj)
    )
    out = {
        "source": source,
        "key": key,
        "build": rec,
        "seed": seed,
        "per_class": per_class,
    }
    mode = verify_mode(rec)
    out["verify_mode"] = mode
    if mode is None:
        out["excluded"] = (f"baseline clew verify --strict rc={rec.get('baseline_verify_strict_rc')}, "
                           f"default verify rc={rec.get('baseline_verify_default_rc')}")  # fmt: skip
        write_json(out_root / key / "project.json", out)
        return out
    g = Graph(read_json(out_root / key / "base" / "plan" / "inventory.json"))
    copies, avail = plan_project(g, key, seed, per_class, n_controls)
    write_json(out_root / key / "plan.json", {"seed": seed, "per_class": per_class, "available": avail, "copies": copies})  # fmt: skip
    with ThreadPoolExecutor(jobs) as pool:
        rows = list(pool.map(lambda nc: _one(image, out_root, key, nc[1], nc[0], keep, mode), enumerate(copies)))  # fmt: skip
    out.update(available=avail, results=rows)
    write_json(out_root / key / "project.json", out)
    return out
