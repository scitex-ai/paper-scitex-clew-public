"""REPLAY a finished run's ``@session`` scripts under an image, then score E1/E2.

    python -m scripts._batch_eval replay RUN_DIR --image SIF --label new --out-root DIR

No LLM is involved: the agent's final project (code, configs, data, claim
definitions) is re-executed as the agent ran it, so two SciTeX stacks can be
compared replay-vs-replay on identical material (see _replay_plan for the
cleaning and ordering rules). Layout under ``OUT_ROOT/<label>-<cell>/``:

    workdir/        the cleaned project after the replay (E1/E2 read it)
    stage/          home, /tmp (--workdir), overlay, plan, strace logs
    evaluation/     replay.json, restore.json, e1.json, slices.json,
                    rerun_*.json, summary.json

The run's evidence is never touched (its workdir is copied, its DB unused).
Every store is a fresh database on the private Postgres.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from scripts._runner import _store
from scripts._runner._files import read_json, write_json
from scripts._runner._layout import STAGE_ROOT
from scripts._runner._run import STRACE_FLAGS

from ._common import INNER_DIR, _apptainer, _dsn
from ._e1 import e1
from ._e2 import _image_packages, e2
from ._replay_plan import (
    C_PROJECT,
    agent_project,
    replay_steps,
    relocate,
    restore_requirements,
    stage_input_tree,
)

_CLAIM_FIELDS = ("claim_id", "file_path", "claim_type", "line_number", "claim_value", "source_file",
                 "source_session", "value", "source_keys", "tolerance")  # fmt: skip


def plan_for(run: Path, project: str = C_PROJECT) -> dict:
    """The replay plan of a finished run (its evaluation/slices.json is the
    full dump of the run's session and claim records), relocated from the
    path the agent worked in (``project``) to where the replay runs."""
    sl = read_json(run / "evaluation" / "slices.json")
    env = read_json(run / "env_assert.json") if (run / "env_assert.json").is_file() else {}  # fmt: skip
    return relocate({
        "steps": replay_steps(sl["runs"], run / "transcript.jsonl"),
        "claims": [{k: c.get(k) for k in _CLAIM_FIELDS} for c in sl["claims"]],
        "restore": restore_requirements(env.get("post_drift")),
        "strace_flags": STRACE_FLAGS,
        "timeout": 1_800,
    }, project)


def replay(run: Path, image: Path, label: str, out_root: Path) -> dict:
    res = read_json(run / "result.json")
    rid = f"{label}_{res['run_id']}"
    rd = out_root / f"{label}-{run.name}"
    shutil.rmtree(rd, ignore_errors=True)
    ev, stage = rd / "evaluation", rd / "stage"
    for d in (ev, *(stage / s for s in ("home", "work", "overlay", "plan", "rlogs"))):
        d.mkdir(parents=True)
    staged = replay_tree(run, rd / "workdir")
    write_json(ev / "staged.json", staged)
    plan = plan_for(run, agent_project(res))
    write_json(stage / "plan" / "plan.json", plan)
    binds = [(rd / "workdir", "/work/project"), (stage / "plan", "/plan"),
             (stage / "rlogs", "/rlogs"), (INNER_DIR, "/evbin:ro")]  # fmt: skip
    common = {"overlay": stage / "overlay", "home": stage / "home", "workdir": stage / "work", "log": ev / "replay.log"}  # fmt: skip
    if plan["restore"]:
        _apptainer(image, binds, ["python", "/evbin/_replay_inner.py", "restore", "/plan/plan.json", "/plan/restore.json"],
                   net=True, **common)  # fmt: skip
    db, clone = f"rp_{rid}", f"rpe_{rid}"
    _store.drop_db(db)
    _store.create_db(db)
    rc = _apptainer(image, binds, ["python", "/evbin/_replay_inner.py", "replay", "/plan/plan.json", "/plan/replay.json"],
                    pwd="/work/project", env={"SCITEX_STORE_DSN": _dsn(db)}, timeout=4 * 3_600, **common)  # fmt: skip
    for name in ("replay.json", "restore.json"):
        if (stage / "plan" / name).is_file():
            shutil.copy2(stage / "plan" / name, ev / name)
    rep = read_json(ev / "replay.json") if (ev / "replay.json").is_file() else {"error": f"replay rc={rc}"}  # fmt: skip
    out: dict = {"cell": run.name, "label": label, "image": str(image), "run_id": res["run_id"],
                 "staged": {k: len(v) for k, v in staged.items()}, "replay": summarize(plan, rep),
                 "restore": _restore_summary(ev / "restore.json")}  # fmt: skip
    sessions = sorted({s for st in rep.get("steps") or [] for s in st.get("new_sessions") or []})  # fmt: skip
    _store.drop_db(clone)
    _store.create_db(clone, template=db)
    try:
        logs = sorted((stage / "rlogs").glob("step_*.strace"))
        out["e1"] = e1(rd, ev, image, clone, sessions, logs=logs) if sessions else None
        pk = _image_packages(
            image, STAGE_ROOT / "_ev_image_pkgs" / f"{image.stem}.json"
        )
        roots = {"/tmp": stage / "work" / "tmp", "/var/tmp": stage / "work" / "var_tmp", "/home/agent": stage / "home"}  # fmt: skip
        out["e2"] = e2(rd, ev, image, clone, pk, rid, ext_roots=roots)
    finally:
        _store.drop_db(clone)
        _store.drop_db(db)
        shutil.rmtree(stage / "overlay", ignore_errors=True)
    write_json(ev / "summary.json", out)
    return out


def manuscript_files(run: Path) -> list[str]:
    """Project-relative manuscript files of the run's claims (``file_path``)."""
    res = read_json(run / "result.json")
    top = agent_project(res).rstrip("/") + "/"
    claims = read_json(run / "evaluation" / "slices.json").get("claims") or []
    out = set()
    for c in claims:
        fp = c.get("file_path") or ""
        rel = fp[len(top):] if fp.startswith(top) else (None if fp.startswith("/") else fp)  # fmt: skip
        if rel:
            out.add(rel)
    return sorted(out)


def replay_tree(run: Path, dest: Path) -> dict:
    """The run's INPUT tree + its scripts (+ its manuscript), at ``dest``:
    ``_replay_plan.stage_input_tree`` on the run's final workdir copy and
    workdir manifest; the prepared project (``result.json: project_dir``,
    recorded by the SAC driver) restores inputs the agent changed."""
    res = read_json(run / "result.json")
    original = Path(res["project_dir"]) if res.get("project_dir") else None
    return stage_input_tree(run / "workdir", read_json(run / "workdir_manifest.json"), dest,
                            keep=manuscript_files(run),
                            original=original if original and original.is_dir() else None)  # fmt: skip


def _restore_summary(path: Path) -> dict | None:
    if not path.is_file():
        return None
    rows = read_json(path)["results"]
    return {"requested": len(rows), "failed": [r["req"] for r in rows if r["rc"] != 0]}


def summarize(plan: dict, rep: dict) -> dict:
    """Step and claim outcome of one replay, against the original records."""
    steps = rep.get("steps") or []
    ran = [s for s in steps if s.get("rc") is not None]
    agree = sum((s["rc"] == 0) == (s.get("orig_status") == "success") for s in ran)
    rereg = rep.get("claims_reregistered") or []
    return {
        "n_steps": len(steps),
        "n_ran": len(ran),
        "n_rc0": sum(s["rc"] == 0 for s in ran),
        "n_orig_success": sum(s.get("orig_status") == "success" for s in steps),
        "n_outcome_agrees": agree,
        "sources": {
            k: sum(s.get("source") == k for s in steps)
            for k in ("record", "transcript", "unrecoverable")
        },  # fmt: skip
        "n_claims_orig": len(plan["claims"]),
        "n_claims_by_scripts": len(rep.get("claims_by_scripts") or []),
        "n_claims_reregistered_ok": sum(r["ok"] for r in rereg),
        "claims_reregistered_failed": [r for r in rereg if not r["ok"]],
        "verify_strict_rc": (rep.get("verify_strict") or {}).get("rc"),
        "error": rep.get("error"),
    }
