"""Which E3 copies become E4 items (seeded, balanced by fault class).

Eligible: a copy E3 SCORED (``status == "scored"``) in a project E3 did
not exclude. Refused or failed plants never become items. Undetected
faults stay eligible: a fault Clew misses is exactly where the slice view
may not help, and dropping it would bias E4 towards Clew.

Per E3 fault class, up to ``per_class`` copies are drawn, spread over
projects: the class's projects are visited in a seeded order and one copy
is taken from each in turn (``random.Random(f"{seed}|e4|{class}")``), so a
class is not filled from one project when others have candidates. Controls
(``control_copy`` and ``control_touch`` pooled) are drawn the same way, up
to ``n_controls``. Every draw is recorded, with the per-class number of
eligible copies, so a thin class is visible rather than silently small.
"""

from __future__ import annotations

import random
from pathlib import Path

from scripts._fault_eval._faults import CONTROLS, FAULTS
from scripts._runner._files import read_json

CONTROL = "control"


def eligible(e3_root: Path) -> list[dict]:
    """Every scored copy: ``{"project", "copy_id", "fault", "plant", "row"}``."""
    out = []
    for pj in sorted(Path(e3_root).glob("*/project.json")):
        proj = read_json(pj)
        if proj.get("excluded"):
            continue
        plans = {c["copy_id"]: c for c in read_json(pj.parent / "plan.json")["copies"]}
        for row in proj.get("results") or []:
            if row.get("status") == "scored" and row["copy_id"] in plans:
                out.append({"project": proj, "copy_id": row["copy_id"], "fault": row["fault"],
                            "plant": plans[row["copy_id"]], "row": row})  # fmt: skip
    return out


def _stratum(fault: str) -> str:
    return CONTROL if fault in CONTROLS else fault


def _draw(rows: list[dict], k: int, rng: random.Random) -> list[dict]:
    by_proj: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: (r["project"]["key"], r["copy_id"])):
        by_proj.setdefault(r["project"]["key"], []).append(r)
    for v in by_proj.values():
        rng.shuffle(v)
    order = sorted(by_proj)
    rng.shuffle(order)
    picked: list[dict] = []
    while len(picked) < k and any(by_proj.values()):
        for p in order:
            if by_proj[p] and len(picked) < k:
                picked.append(by_proj[p].pop())
    return picked


def select(e3_root: Path, seed: int, per_class: int, n_controls: int) -> tuple[list[dict], dict]:  # fmt: skip
    """The drawn copies and, per stratum, ``{"eligible": n, "drawn": m}``."""
    rows = eligible(e3_root)
    picked, avail = [], {}
    for s in (*FAULTS, CONTROL):
        pool = [r for r in rows if _stratum(r["fault"]) == s]
        k = n_controls if s == CONTROL else per_class
        got = _draw(pool, k, random.Random(f"{seed}|e4|{s}"))
        avail[s] = {"eligible": len(pool), "drawn": len(got),
                    "projects": len({r["project"]["key"] for r in pool})}  # fmt: skip
        picked += got
    return picked, avail
