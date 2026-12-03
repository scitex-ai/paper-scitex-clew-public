"""E5 WORKLOADS: stage a project once, hand out fresh copies per measured unit.

A source is ``synth:<N..-K..-size>`` (``_synth``), ``probe:<name>`` (an E2
probe, staged as ``make e2-probes`` does) or ``run:<RUN_DIR>`` (a batch-2 run,
cleaned and package-restored exactly as the E2/E3 replay does). Staging writes
``OUT/<key>/stage/{workdir0,home0,overlay,plan}``; every unit then gets its own
copy of ``workdir0`` and ``home0`` (plus synthetic data hard-linked in), an
empty ``/tmp`` and the stage overlay read-only.

Homes start from one warmed home (matplotlib font cache built once), as a
researcher's home would be after the first run; otherwise every unit would
pay the one-off font scan.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from scripts._batch_eval._common import INNER_DIR as BATCH_INNER
from scripts._batch_eval._common import _apptainer
from scripts._batch_eval._probes import load_probe, probe_plan, stage_probe
from scripts._batch_eval._replay import plan_for, replay_tree
from scripts._fault_eval._build import project_key as _e3_key
from scripts._runner._files import read_json, write_json

from . import _synth

C_PROJECT = "/work/project"
CONDITIONS = ("plain", "noclew", "noaudit", "full")


def key_of(source: str) -> str:
    kind, _, ref = source.partition(":")
    if kind == "synth":
        _synth.parse(ref)
        return re.sub(r"[^a-z0-9]+", "_", f"synth_{ref}".lower())
    return _e3_key(source)


def conditions_of(source: str) -> tuple[str, ...]:
    """``plain`` needs a no-SciTeX twin of the code: only synthetic projects have one."""
    return CONDITIONS if source.startswith("synth:") else CONDITIONS[1:]


def warm_home(image: Path, out_root: Path) -> Path:
    home = out_root / "_warm_home"
    if (home / ".complete").is_file():
        return home
    shutil.rmtree(home, ignore_errors=True)
    (home / "home").mkdir(parents=True)
    (home / "work").mkdir()
    rc = _apptainer(image, [], ["python", "-c", "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot"],
                    home=home / "home", workdir=home / "work", log=home / "warm.log")  # fmt: skip
    if rc != 0:
        raise RuntimeError(f"warming the home failed rc={rc}; see {home / 'warm.log'}")
    (home / ".complete").write_text("ok\n")
    return home


def stage(source: str, image: Path, out_root: Path, seed: int) -> dict:
    """Stage ``source`` once (idempotent per out_root); return its record."""
    key = key_of(source)
    st = out_root / key / "stage"
    rec_path = st / "stage.json"
    if rec_path.is_file():
        return read_json(rec_path)
    shutil.rmtree(st, ignore_errors=True)
    st.mkdir(parents=True)
    (st / "overlay").mkdir()
    shutil.copytree(warm_home(image, out_root) / "home", st / "home0", symlinks=True)
    kind, _, ref = source.partition(":")
    rec: dict = {"source": source, "key": key, "kind": kind, "conditions": list(conditions_of(source))}  # fmt: skip
    if kind == "synth":
        p = _synth.parse(ref)
        _synth.stage_code(st / "workdir0")
        rec["dataset"] = str(_synth.make_dataset(out_root / "_data", p["n"], p["size"], seed))  # fmt: skip
        rec["steps"] = {c: _synth.steps(ref, c) for c in rec["conditions"]}
        rec["synth"] = p
    elif kind == "probe":
        spec = load_probe(ref)
        stage_probe(ref, spec, st / "workdir0", st / "home0")
        plan = probe_plan(ref, spec)
        rec["steps"] = {c: _runnable(plan["steps"]) for c in rec["conditions"]}
    elif kind == "run":
        run = Path(ref)
        rec["staged"] = {k: len(v) for k, v in replay_tree(run, st / "workdir0").items()}
        plan = plan_for(run)
        rec["steps"] = {c: _runnable(plan["steps"]) for c in rec["conditions"]}
        rec["restore"] = _restore(image, st, plan) if plan.get("restore") else None
    else:
        raise ValueError(f"source must be synth:, probe: or run:, got {source!r}")
    write_json(rec_path, rec)
    return rec


def _runnable(plan_steps: list[dict]) -> list[dict]:
    """The recorded steps that can be executed (an empty argv cannot)."""
    return [{"argv": s["argv"], "cwd": s.get("cwd") or C_PROJECT, "python": s.get("python")}
            for s in plan_steps if s.get("argv")]  # fmt: skip


def _restore(image: Path, st: Path, plan: dict) -> dict:
    """Install the run's extra distributions into the stage overlay (network on,
    as the E2/E3 replay does), then byte-compile the venv so read-only units do
    not recompile on every start."""
    (st / "plan").mkdir(exist_ok=True)
    write_json(st / "plan" / "plan.json", plan)
    binds = [(st / "plan", "/plan"), (BATCH_INNER, "/evbin:ro")]
    rc = _apptainer(image, binds, ["python", "/evbin/_replay_inner.py", "restore", "/plan/plan.json", "/plan/restore.json"],
                    net=True, overlay=st / "overlay", home=st / "home0", workdir=_tmp(st), log=st / "restore.log")  # fmt: skip
    rc2 = _apptainer(image, [], ["python", "-m", "compileall", "-q", "/opt/venv-agent/lib"],
                     overlay=st / "overlay", workdir=_tmp(st), log=st / "restore.log")  # fmt: skip
    return {"restore_rc": rc, "compileall_rc": rc2,
            "results": (read_json(st / "plan" / "restore.json") if (st / "plan" / "restore.json").is_file() else None)}  # fmt: skip


def _tmp(st: Path) -> Path:
    d = st / "tmp"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    return d


def make_unit_dirs(rec: dict, out_root: Path, root: Path) -> None:
    """Fresh ``root/{workdir,home,work,plan}`` for one unit from the stage."""
    st = out_root / rec["key"] / "stage"
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    shutil.copytree(st / "workdir0", root / "workdir", symlinks=True)
    shutil.copytree(st / "home0", root / "home", symlinks=True)
    (root / "work").mkdir()
    (root / "plan").mkdir()
    if rec.get("dataset"):
        _synth.link_data(Path(rec["dataset"]), root / "workdir")


def overlay_of(rec: dict, out_root: Path) -> str | None:
    ov = out_root / rec["key"] / "stage" / "overlay"
    return f"{ov}:ro" if rec.get("restore") else None
