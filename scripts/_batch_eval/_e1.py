"""E1: capture recall/precision per unit, scored inside the image."""

from __future__ import annotations

import json
from pathlib import Path

from scripts._runner._check import uses_session
from scripts._runner._files import read_json

from ._common import NO_UNIT, REPO, _apptainer, _dsn


def e1(
    run: Path, ev: Path, image: Path, clone: str, sessions: list[str],
    logs: list[Path] | None = None, project: str = "/work/project",
) -> dict | None:  # fmt: skip
    """``logs``: strace logs under ``run`` (default: the agent run's strace.log);
    ``project``: the path the agent worked in (mapped onto the workdir copy)."""
    logs = [p for p in (logs or [run / "strace.log"]) if p.is_file()]
    if not logs:
        return None
    argv = ["python", "-m", "scripts._capture_recall", "--project", "/r/workdir",
            "--path-map", f"{project}=/r/workdir",
            "--dsn", _dsn(clone), "--out", "/o/e1.json"]  # fmt: skip
    for p in logs:
        argv += ["--strace-log", f"/r/{p.relative_to(run)}"]
    for s in sessions:
        argv += ["--session", s]
    rc = _apptainer(
        image, [(REPO, "/repo:ro"), (run, "/r:ro"), (ev, "/o")], argv,
        pwd="/repo", env={"PYTHONPATH": "/repo"}, log=ev / "e1.log",
    )  # fmt: skip
    if not (ev / "e1.json").is_file():
        return {"error": f"rc={rc}"}
    rep = read_json(ev / "e1.json")
    return per_unit(rep, run / "workdir")


def _notebook_code(p: Path) -> str:
    """A notebook's code cells as one Python source (IPython magics dropped)."""
    try:
        nb = json.loads(p.read_text(errors="replace"))  # stx-allow: STX-IO006
    except ValueError:
        return ""
    lines: list[str] = []
    for cell in nb.get("cells", []) if isinstance(nb, dict) else []:
        if cell.get("cell_type") == "code":
            src = cell.get("source", "")
            src = "".join(src) if isinstance(src, list) else src
            lines += [ln for ln in src.splitlines() if not ln.lstrip().startswith(("%", "!"))]  # fmt: skip
    return "\n".join(lines)


def _is_session_script(workdir: Path, unit: str) -> bool:
    """The unit's program uses ``@session`` (a script, or a notebook's code cells)."""
    p = workdir / unit
    if unit == NO_UNIT or not p.is_file():
        return False
    if p.suffix == ".ipynb":
        return uses_session(_notebook_code(p))
    return p.suffix == ".py" and uses_session(p.read_text(errors="replace"))


def miss_class(row: dict, session_unit: bool) -> str:
    unit, path, role = row["unit"], row["path"], row["role"]
    if unit == NO_UNIT:
        if path.endswith(".ipynb"):
            return "notebook executed or edited outside any session"
        return "agent's direct file activity outside any script"
    if not session_unit:
        return "script run without @session"
    if "only for another run" in row["reason"]:
        return "recorded under another session of the same script"
    if role == "script":
        return "session script not recorded (session failed before recording)"
    if role == "input" and path.endswith(".py"):
        return "project code module read but not recorded (import or read+exec)"
    if role == "input" and (
        path.startswith(".git") or "/.git" in path or path.endswith(".gitignore")
    ):
        return "VCS/tool probe by a spawned subprocess"
    if role == "input":
        return "data file read but not recorded"
    if "/FINISHED_" in path:
        return (
            "output recorded at the transient RUNNING/<sid> path (dir renamed at close)"
        )
    return "output written but not recorded"


def pooled(items: list[dict]) -> dict:
    """Recall/precision over (path, role) with the run attribution dropped.

    The per-unit scores need the OS trace and Clew to agree on WHICH run
    executed the code. The trace sees only exec boundaries: a script run
    in-process by another (``%run script.py`` in a notebook's kernel) is part
    of the launching notebook's run for the OS, while Clew files it as a
    session of the script, so every item counts as both missed and extra.
    (A kernel's own accesses are attributed to the notebook it executes; see
    ``scripts._capture_recall._launch``.) Pooling asks only whether each
    accessed path was recorded in the right role; a ``script`` record counts
    as the code ``input`` it is.
    """

    def key(r: dict) -> tuple[str, str]:
        return r["path"], "input" if r["role"] == "script" else r["role"]

    truth = {key(r) for r in items if r["status"] != "EXTRA"}
    rec = {key(r) for r in items if r["status"] != "MISSED"}
    tp = len(truth & rec)
    return {"n_truth": len(truth), "n_recorded": len(rec), "tp": tp,
            "missed": sorted(map(list, truth - rec)), "extra": sorted(map(list, rec - truth)),
            "recall": tp / len(truth) if truth else None,
            "precision": tp / len(rec) if rec else None}  # fmt: skip


def per_unit(rep: dict, workdir: Path) -> dict:
    units: dict[str, dict] = {}
    classes: dict[str, int] = {}
    for row in rep["items"]:
        u = units.setdefault(row["unit"], {"tp": 0, "fn": 0, "fp": 0})
        u[{"RECORDED": "tp", "MISSED": "fn", "EXTRA": "fp"}[row["status"]]] += 1
    for name, u in units.items():
        u["session"] = _is_session_script(workdir, name)
        u["recall"] = u["tp"] / (u["tp"] + u["fn"]) if u["tp"] + u["fn"] else None
        u["precision"] = u["tp"] / (u["tp"] + u["fp"]) if u["tp"] + u["fp"] else None
    for row in rep["items"]:
        if row["status"] == "MISSED":
            c = miss_class(row, units[row["unit"]]["session"])
            classes[c] = classes.get(c, 0) + 1
    sess = {k: v for k, v in units.items() if v["session"]}
    tp = sum(u["tp"] for u in sess.values())
    fn = sum(u["fn"] for u in sess.values())
    fp = sum(u["fp"] for u in sess.values())
    # in-project vs external items (outside-root reads: clew's external inputs)
    by_scope: dict[str, dict] = {}
    for row in rep["items"]:
        if row["unit"] in sess:
            c = by_scope.setdefault(row.get("scope", "project"), {"tp": 0, "fn": 0, "fp": 0})  # fmt: skip
            c[{"RECORDED": "tp", "MISSED": "fn", "EXTRA": "fp"}[row["status"]]] += 1
    for c in by_scope.values():
        c["recall"] = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else None
        c["precision"] = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else None
    truth_paths = sorted({r["path"] for r in rep["items"] if r["status"] != "EXTRA"})
    touched = 0
    for rel in truth_paths:
        p = workdir / rel
        if not rel.startswith("/") and p.is_file():
            touched += p.stat().st_size
    return {
        "overall": {**{k: rep[k] for k in ("n_truth", "n_recorded", "tp", "fn", "fp", "recall", "precision")},
                    "by_scope": rep.get("by_scope") or {}},
        "pooled": pooled(rep["items"]),
        "session_scripts": {"n_units": len(sess), "tp": tp, "fn": fn, "fp": fp,
                            "recall": tp / (tp + fn) if tp + fn else None,
                            "precision": tp / (tp + fp) if tp + fp else None,
                            "by_scope": by_scope},
        "units": units,
        "missed_classes": classes,
        "touched_files": len(truth_paths),
        "touched_bytes": touched,
    }  # fmt: skip
