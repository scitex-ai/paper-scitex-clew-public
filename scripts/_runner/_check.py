"""Manipulation check: did the agent actually work the SciTeX way?

Two halves:

* static (host): over the files the agent ADDED to the workdir, are research
  steps scripts, decorated with @stx.session, using stx.io, registering claims?
* store (container, agent venv): claims/runs in the run's Clew store and the
  exit code of ``clew verify --strict``. It runs against a COPY of the
  workdir and a CLONE of the run database (createdb -T), so checking never
  mutates the evidence.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path

from . import _store
from ._files import read_json, write_json
from ._layout import CONTAINER_DIR, STAGE_ROOT
from ._run import _exec, apptainer_argv, check_free_space, new_run_id, write_paths

_SKIP_PARTS = re.compile(r"(^|/)(\.git|\.scitex|__pycache__)(/|$)|_out/")
#: Modules whose ``session`` attribute is the session decorator.
_SESSION_MODULES = {"scitex", "scitex_session"}


def uses_session(text: str) -> bool:
    """True if a function is decorated with the SciTeX session decorator.

    Import-aware (any alias): ``import scitex as stx`` / ``@stx.session``,
    ``import scitex_session as sess`` / ``@sess.session``,
    ``from scitex_session import session`` / ``@session``, also called forms
    (``@stx.session()``). A file that does not parse cannot run, so False.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    # local names bound to a module that has a `.session` decorator, and to
    # the decorator itself (`stx.session` is both callable and a module)
    modules: set[str] = set()
    funcs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {
                a.asname or a.name for a in node.names if a.name in _SESSION_MODULES
            }
        elif isinstance(node, ast.ImportFrom) and node.module in _SESSION_MODULES:
            funcs |= {a.asname or a.name for a in node.names if a.name == "session"}
    modules |= funcs
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            if isinstance(target, ast.Name) and target.id in funcs:
                return True
            if (
                isinstance(target, ast.Attribute)
                and target.attr == "session"
                and isinstance(target.value, ast.Name)
                and target.value.id in modules
            ):
                return True
    return False


STX_IO = re.compile(
    r"\b(stx|scitex)\.io\.(save|load)\b|\bscitex_io\.(save|load)\b"
    r"|\bfrom\s+scitex_io\s+import\b|\bsio\.(save|load)\b"
)
RAW_IO = re.compile(
    r"\bpd\.read_csv\b|\bjson\.(dump|load)\b|\bnp\.(save|load)\b|\.savefig\("
    r"|\bopen\(|\.to_csv\("
)
CLAIM = re.compile(r"\badd_claim\(")


def static_check(workdir: str | Path, added: list[str]) -> dict:
    workdir = Path(workdir)
    scripts = []
    for rel in sorted(added):
        if not rel.endswith(".py") or _SKIP_PARTS.search(rel):
            continue
        text = (workdir / rel).read_text(errors="replace")
        scripts.append(
            {
                "path": rel,
                "under_scripts_dir": rel.startswith("scripts/"),
                "session": uses_session(text),
                "stx_io": bool(STX_IO.search(text)),
                "raw_io_calls": len(RAW_IO.findall(text)),
                "add_claim": bool(CLAIM.search(text)),
            }
        )
    session_runs = sorted(
        p.relative_to(workdir).as_posix()
        for p in workdir.glob("**/*_out/FINISHED_SUCCESS/*")
        if p.is_dir()
    )
    return {
        "scripts": scripts,
        "session_runs_success": session_runs,
        "summary": {
            "n_scripts": len(scripts),
            "research_code_as_scripts": any(s["under_scripts_dir"] for s in scripts),
            "all_scripts_session": bool(scripts) and all(s["session"] for s in scripts),
            "any_session": any(s["session"] for s in scripts),
            "uses_stx_io": any(s["stx_io"] for s in scripts),
            "n_successful_session_runs": len(session_runs),
        },
    }


def capture_states(runs: list) -> dict[str, int]:
    """Count recorded runs by clew's file-access capture state.

    clew >= 0.23 writes ``metadata["capture"]["audit"]`` on every session run:
    ``"active"`` when its audit hook was installed, ``"unavailable (...)"`` /
    ``"failed"`` when not, ``"disabled (...)"`` on opt-out. A run without
    the key is counted as ``"absent"`` (an older clew, or not a session run).
    """
    counts: dict[str, int] = {}
    for run in runs:
        meta = run.get("metadata") if isinstance(run, dict) else None
        if isinstance(meta, str):
            # a store column, not a file:
            try:
                meta = json.loads(meta)  # stx-allow: STX-IO006
            except ValueError:
                meta = None
        capture = meta.get("capture") if isinstance(meta, dict) else None
        state = capture.get("audit") if isinstance(capture, dict) else None
        key = str(state) if state else "absent"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def manipulation_check(out_dir: str | Path, image: str | Path | None = None) -> dict:
    """Write and return out_dir/manipulation_check.json for a finished run."""
    out_dir = Path(out_dir)
    result = read_json(out_dir / "result.json")
    added = read_json(out_dir / "workdir_manifest.json")["diff"]["added"]
    report = {"run_id": result["run_id"], "arm": result["arm"]}
    report["static"] = static_check(out_dir / "workdir", added)

    image = Path(image or result["image"])
    check_free_space(write_paths(out_dir))
    check_id = new_run_id()
    stage = STAGE_ROOT / check_id
    clone = f"chk_{check_id}"
    try:
        for d in ("home", "task", "bin", "out", "work", "overlay"):
            (stage / d).mkdir(parents=True)
        shutil.copytree(out_dir / "workdir", stage / "project", symlinks=True)
        for name in ("entry.sh", "check_inner.py"):
            shutil.copyfile(CONTAINER_DIR / name, stage / "bin" / name)
        _store.create_db(clone, template=result["store"]["db"])
        argv = apptainer_argv(image, stage, _store.container_dsn(clone), ["check"])
        rc = _exec(argv, 900, out_dir / "check.log")
        inner_path = stage / "out" / "manipulation_check.json"
        report["store"] = (
            read_json(inner_path) if inner_path.is_file() else {"error": f"rc={rc}"}
        )
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        _store.drop_db(clone)

    store = report["store"]
    verify = store.get("verify_strict") or {}
    s = report["static"]["summary"]
    report["summary"] = {
        **s,
        "claims_registered": len(store.get("claims") or []),
        "clew_runs_recorded": len(store.get("runs") or []),
        "clew_capture_states": capture_states(store.get("runs") or []),
        "verify_strict_exit": verify.get("exit_code"),
        "verify_strict_pass": verify.get("exit_code") == 0,
    }
    write_json(out_dir / "manipulation_check.json", report)
    return report
