"""BUILD a completed project once (the BASE every fault copy is cloned from).

A source project is either a synthetic probe (``probe:<name>``, from
``scripts/_batch_eval/probes``) or a batch-2 run (``run:<RUN_DIR>``), whose
agent-final workdir is cleaned and replayed exactly as ``_batch_eval``'s
replay does. The build executes the project's steps in the image (network
none, fresh private database) and keeps both the resulting workdir and the
database: ``OUT/<project>/base/{workdir,home,work,overlay,plan,rlogs}`` and
database ``e3b_<root tag>_<key>``. Nothing of the source is mutated.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from scripts._batch_eval._common import INNER_DIR as BATCH_INNER
from scripts._batch_eval._common import _apptainer, _dsn
from scripts._batch_eval._probes import load_probe, probe_plan, stage_probe
from scripts._batch_eval._replay import plan_for, replay_tree
from scripts._runner import _store
from scripts._runner._files import read_json, write_json

E3_INNER = Path(__file__).resolve().parent
C_PROJECT = "/work/project"
C_HOME = "/home/agent"


def project_key(source: str) -> str:
    """A database-safe key: ``probe:exec_code`` -> ``probe_exec_code``,
    ``run:/x/A3-p3-r1`` -> ``run_a3_p3_r1``."""
    kind, _, ref = source.partition(":")
    name = Path(ref).name if kind == "run" else ref
    key = re.sub(r"[^a-z0-9]+", "_", f"{kind}_{name}".lower()).strip("_")
    if kind not in ("probe", "run") or not name:
        raise ValueError(f"source must be probe:<name> or run:<dir>, got {source!r}")
    return key[:40]


def root_tag(out_root: Path) -> str:
    """Six hex chars of the output root: databases of two output roots never collide."""
    import hashlib

    return hashlib.sha256(str(Path(out_root).resolve()).encode()).hexdigest()[:6]


def base_db(out_root: Path, key: str) -> str:
    return f"e3b_{root_tag(out_root)}_{key}"


def drop_base(out_root: Path, key: str) -> None:
    """Drop a base database (kept after a run so ``--reuse-base`` can clone it)."""
    _store.drop_db(base_db(out_root, key))


def binds_for(root: Path, plan_dir: Path | None = None) -> list[tuple]:
    """Container binds of a project root (base or copy)."""
    b = [(root / "workdir", C_PROJECT), (BATCH_INNER, "/evbin:ro"), (E3_INNER, "/e3bin:ro")]  # fmt: skip
    if plan_dir is not None:
        b.append((plan_dir, "/plan"))
    return b


def ctr(image, root: Path, argv, db: str, log: Path, overlay: Path | None, plan_dir: Path | None = None,
        net: bool = False, timeout: int = 3_600, extra_binds=()) -> int:  # fmt: skip
    """Run ``argv`` in the image against project root ``root`` and store ``db``.
    ``overlay`` is mounted read-only unless it is the build's own overlay."""
    return _apptainer(image, [*binds_for(root, plan_dir), *extra_binds], argv, net=net,
                      pwd=C_PROJECT, env={"SCITEX_STORE_DSN": _dsn(db)}, timeout=timeout,
                      overlay=overlay, home=root / "home", workdir=root / "work", log=log)  # fmt: skip


def build(source: str, image: Path, out_root: Path) -> dict:
    """Build the base of ``source``; return its record (also ``base/build.json``)."""
    key = project_key(source)
    root = out_root / key / "base"
    shutil.rmtree(out_root / key, ignore_errors=True)
    for d in ("home", "work", "overlay", "plan", "rlogs", "evaluation"):
        (root / d).mkdir(parents=True)
    kind, _, ref = source.partition(":")
    if kind == "probe":
        spec = load_probe(ref)
        stage_probe(ref, spec, root / "workdir", root / "home")
        plan = probe_plan(ref, spec)
    else:
        run = Path(ref)
        staged = replay_tree(run, root / "workdir")
        write_json(root / "plan" / "staged.json", staged)
        plan = plan_for(run)
    write_json(root / "plan" / "plan.json", plan)
    ev = root / "evaluation"
    rlogs = [(root / "rlogs", "/rlogs")]
    if plan.get("restore"):
        _apptainer(image, [*binds_for(root, root / "plan"), *rlogs],
                   ["python", "/evbin/_replay_inner.py", "restore", "/plan/plan.json", "/plan/restore.json"],
                   net=True, overlay=root / "overlay", home=root / "home", workdir=root / "work",
                   log=ev / "build.log")  # fmt: skip
    db = base_db(out_root, key)
    _store.drop_db(db)
    _store.create_db(db)
    rc = ctr(image, root, ["python", "/evbin/_replay_inner.py", "replay", "/plan/plan.json", "/plan/replay.json"],
             db, ev / "build.log", root / "overlay", root / "plan", timeout=4 * 3_600, extra_binds=rlogs)  # fmt: skip
    rep = read_json(root / "plan" / "replay.json") if (root / "plan" / "replay.json").is_file() else {}  # fmt: skip
    ctr(image, root, ["python", "/e3bin/_inner.py", "inventory", "/plan/inventory.json"],
        db, ev / "inventory.log", f"{root / 'overlay'}:ro", root / "plan")  # fmt: skip
    inv = read_json(root / "plan" / "inventory.json") if (root / "plan" / "inventory.json").is_file() else {}  # fmt: skip
    rec = {"source": source, "key": key, "image": str(image), "db": db, "replay_rc": rc,
           "steps_rc": [s.get("rc") for s in rep.get("steps") or []],
           "baseline_verify_strict_rc": (inv.get("verify_strict") or {}).get("rc"),
           "baseline_verify_strict_exit": ((inv.get("verify_strict") or {}).get("json") or {}).get("exit_name"),
           "baseline_verify_default_rc": (inv.get("verify_default") or {}).get("rc"),
           "baseline_verify_default_exit": ((inv.get("verify_default") or {}).get("json") or {}).get("exit_name"),
           "n_claims": len([c for c in inv.get("claims") or [] if c.get("status") != "superseded"])}  # fmt: skip
    write_json(root / "build.json", rec)
    return rec
