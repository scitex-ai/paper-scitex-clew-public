"""E5 part 2 — VERIFICATION COST per claim vs slice size and project size.

Each project is BUILT once with recording on (the E3 base build: steps
replayed in the solver image, fresh private database, then the claim
inventory with each claim's level-1 ``clew slice``):

* ``probe:`` / ``run:`` sources use ``scripts._fault_eval._build.build``
  unchanged (the material E3 scored);
* ``synth:`` sources are built the same way from ``_synth`` (code staged,
  data hard-linked, steps + ``register_claims.py`` replayed, inventory).

Then, per claim (up to ``max_claims`` per project, seeded sample), a COPY of
the base (own workdir/home//tmp, store cloned with ``createdb -T``) keeps
only that claim, and ``_inner.py vcost`` times ``clew verify``, ``clew verify
--strict``, ``clew claim verify <id>`` and the CLI floor ``clew --version``
(``repeats`` timed rounds after one warm-up round, order shuffled per round).
With one claim left in the store, ``clew verify [--strict]`` is the cost of
verifying exactly that claim.
"""

from __future__ import annotations

import random
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts._fault_eval._build import base_db, build, ctr, root_tag
from scripts._fault_eval._run import verify_mode
from scripts._runner import _store
from scripts._runner._files import read_json, write_json
from scripts._runner._run import STRACE_FLAGS

from . import _synth, _workloads

E5_INNER = Path(__file__).resolve().parent


def build_synth(source: str, image: Path, out_root: Path, seed: int) -> dict:
    """The E3-style base of a synthetic project (see ``_fault_eval._build.build``)."""
    spec = source.partition(":")[2]
    p = _synth.parse(spec)
    key = _workloads.key_of(source)
    root = out_root / key / "base"
    shutil.rmtree(out_root / key, ignore_errors=True)
    for d in ("home", "work", "overlay", "plan", "rlogs", "evaluation"):
        (root / d).mkdir(parents=True)
    _synth.stage_code(root / "workdir")
    dataset = _synth.make_dataset(out_root / "_data", p["n"], p["size"], seed)
    _synth.link_data(dataset, root / "workdir")
    steps = [{"orig_session_id": f"{key}-step{i}", "orig_status": "success", "argv": s["argv"],
              "cwd": s["cwd"], "python": None, "source": "synth", "session": s.get("session", True)}
             for i, s in enumerate(_synth.steps(spec, "full", claims=True))]  # fmt: skip
    write_json(root / "plan" / "plan.json", {"steps": steps, "claims": [], "restore": [],
                                             "strace_flags": STRACE_FLAGS, "timeout": 3_600})  # fmt: skip
    db = base_db(out_root, key)
    _store.drop_db(db)
    _store.create_db(db)
    ev = root / "evaluation"
    rc = ctr(image, root, ["python", "/evbin/_replay_inner.py", "replay", "/plan/plan.json", "/plan/replay.json"],
             db, ev / "build.log", root / "overlay", root / "plan", timeout=6 * 3_600,
             extra_binds=[(root / "rlogs", "/rlogs")])  # fmt: skip
    ctr(image, root, ["python", "/e3bin/_inner.py", "inventory", "/plan/inventory.json"],
        db, ev / "inventory.log", f"{root / 'overlay'}:ro", root / "plan")  # fmt: skip
    inv = read_json(root / "plan" / "inventory.json") if (root / "plan" / "inventory.json").is_file() else {}  # fmt: skip
    rep = read_json(root / "plan" / "replay.json") if (root / "plan" / "replay.json").is_file() else {}  # fmt: skip
    rec = {"source": source, "key": key, "image": str(image), "db": db, "replay_rc": rc,
           "dataset": str(dataset), "steps_rc": [s.get("rc") for s in rep.get("steps") or []],
           "baseline_verify_strict_rc": (inv.get("verify_strict") or {}).get("rc"),
           "baseline_verify_default_rc": (inv.get("verify_default") or {}).get("rc"),
           "n_claims": len([c for c in inv.get("claims") or [] if c.get("status") != "superseded"])}  # fmt: skip
    write_json(root / "build.json", rec)
    return rec


def _copy(out_root: Path, key: str, cid: str, db: str, dataset: str | None) -> Path:
    base = out_root / key / "base"
    root = out_root / key / "vcopies" / cid
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    ignore = shutil.ignore_patterns("data") if dataset else None
    shutil.copytree(base / "workdir", root / "workdir", symlinks=True, ignore=ignore)
    if dataset:
        _synth.link_data(Path(dataset), root / "workdir")
    for d in ("home", "work"):
        shutil.copytree(base / d, root / d, symlinks=True)
    (root / "plan").mkdir()
    _store.drop_db(db)
    _store.create_db(db, template=base_db(out_root, key))
    return root


def _claims(inv: dict, max_claims: int, seed: int, key: str) -> list[str]:
    ids = sorted(c["claim_id"] for c in inv.get("claims") or [] if (c.get("status") or "") != "superseded")  # fmt: skip
    if len(ids) > max_claims:
        ids = sorted(random.Random(f"{seed}|{key}").sample(ids, max_claims))
    return ids


def run_project(source: str, image: Path, out_root: Path, repeats: int, seed: int,
                max_claims: int, rebuild: bool = True) -> dict:  # fmt: skip
    key = _workloads.key_of(source)
    bj = out_root / key / "base" / "build.json"
    if rebuild or not bj.is_file():
        rec = build_synth(source, image, out_root, seed) if source.startswith("synth:") else build(source, image, out_root)  # fmt: skip
    else:
        rec = read_json(bj)
    out = {"source": source, "key": key, "build": rec, "seed": seed, "repeats": repeats}
    # Same policy as E3 (``_fault_eval._run.verify_mode``): a project whose
    # untouched baseline fails only ``--strict`` (a warning-class finding) is
    # still timed; its strict rc is in the table. Excluded only if both fail.
    if verify_mode(rec) is None:
        out["excluded"] = (f"baseline clew verify --strict rc={rec.get('baseline_verify_strict_rc')}, "
                           f"default verify rc={rec.get('baseline_verify_default_rc')}")  # fmt: skip
        write_json(out_root / key / "vproject.json", out)
        return out
    inv = read_json(out_root / key / "base" / "plan" / "inventory.json")
    rows = []
    for n, cid in enumerate(_claims(inv, max_claims, seed, key)):
        db = f"e5v_{root_tag(out_root)}_{key}"[:56] + f"_{n}"
        root = _copy(out_root, key, cid, db, rec.get("dataset"))
        try:
            write_json(root / "plan" / "spec.json", {"claim_id": cid, "repeats": repeats, "seed": seed})  # fmt: skip
            rc = ctr(image, root, ["python", "/e5bin/_inner.py", "vcost", "/plan/spec.json", "/plan/vcost.json"],
                     db, root / "vcost.log", f"{out_root / key / 'base' / 'overlay'}:ro", root / "plan",
                     extra_binds=[(E5_INNER, "/e5bin:ro")])  # fmt: skip
            res = read_json(root / "plan" / "vcost.json") if (root / "plan" / "vcost.json").is_file() else {"error": f"vcost rc={rc}"}  # fmt: skip
        finally:
            _store.drop_db(db)
            for d in ("workdir", "home", "work"):
                shutil.rmtree(root / d, ignore_errors=True)
        rows.append({"key": key, "source": source, **res})
        write_json(root / "result.json", rows[-1])
    out["claims"] = rows
    write_json(out_root / key / "vproject.json", out)
    return out


def run(sources: list[str], image: Path, out_root: Path, repeats: int, seed: int, max_claims: int,
        jobs: int, rebuild: bool = True) -> list[dict]:  # fmt: skip
    with ThreadPoolExecutor(jobs) as pool:
        return list(pool.map(lambda s: run_project(s, image, out_root, repeats, seed, max_claims, rebuild), sources))  # fmt: skip


def drop_bases(out_root: Path) -> None:
    for bj in out_root.glob("*/base/build.json"):
        _store.drop_db(read_json(bj)["db"])


def collect(out_root: Path) -> list[dict]:
    return [read_json(p) for p in sorted(out_root.glob("*/vproject.json"))]
