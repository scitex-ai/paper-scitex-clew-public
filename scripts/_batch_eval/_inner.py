"""In-container half of the E2 evaluation (runs under the image's agent venv).

    python _inner.py slices OUT_JSON
        cwd = a COPY of the run's workdir at PROJECT, SCITEX_STORE_DSN = a
        CLONE of the run database. Writes every claim (all attributes), every
        run (metadata parsed) and, per claim, ``clew slice --compare`` plus
        ``clew slice --level {0,1,2}``.

    python _inner.py rerun PLAN_JSON OUT_JSON
        Sufficiency: PROJECT is a FRESH EMPTY sandbox, /snap the run's
        workdir snapshot (read-only). Copies ONLY the plan's files (the claim's
        level-1 slice files + the slice runs' recorded scripts) from /snap,
        executes the slice runs in recorded order with their recorded argv and
        cwd, then hashes the claim's target file and compares it with the hash
        the slice recorded; for a value claim it also re-reads the value.

PROJECT is the path the agent worked in (env ``STX_EVAL_PROJECT``; the
hand-made runner's ``/work/project`` by default, the agent's own worktree
path for a SAC run): Clew records absolute paths, so the copy is bound there.

Plain json on purpose: this is the instrument, it must not register its own
files in a Clew store.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# run as /evbin/_inner.py inside the image: siblings import by bare name
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _perturb import perturb_file
from _replay_plan import map_session_ids

PROJECT = os.environ.get("STX_EVAL_PROJECT", "/work/project")
#: What a re-executed session gets from this (container) process, by name:
#: the POSIX basics, the image's venv (%environment), apptainer's library
#: path, and the evaluation's own store/project/import settings.
RERUN_ENV_NAMES = (
    "PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR",
    "VIRTUAL_ENV", "LD_LIBRARY_PATH",
    "SCITEX_STORE_DSN", "STX_EVAL_PROJECT", "PYTHONPATH",
    "XDG_CACHE_HOME", "MPLCONFIGDIR",
)  # fmt: skip


def _dump(path: str, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1, default=str)  # stx-allow: STX-IO006
    Path(path).write_text(text + "\n")


def _load(path: str):
    return json.loads(Path(path).read_text())  # stx-allow: STX-IO006


def _clew_json(args: list[str]) -> dict:
    p = subprocess.run(
        ["clew", *args, "--json"], capture_output=True, text=True, timeout=600
    )
    try:
        parsed = json.loads(p.stdout)  # stx-allow: STX-IO006
        return {"rc": p.returncode, "json": parsed}
    except ValueError:
        return {
            "rc": p.returncode,
            "stdout": p.stdout[-2_000:],
            "stderr": p.stderr[-2_000:],
        }


def slices(out: str) -> None:
    import scitex_clew as clew

    claims = []
    for c in clew.list_claims(limit=100_000, include_superseded=True):
        d = {k: v for k, v in vars(c).items() if not k.startswith("_")}
        claims.append(d)
    runs = []
    for r in clew.list_runs(limit=100_000):
        r = dict(r) if isinstance(r, dict) else dict(vars(r))
        if isinstance(r.get("metadata"), str):
            try:
                r["metadata"] = json.loads(r["metadata"])  # stx-allow: STX-IO006
            except ValueError:
                pass
        runs.append(r)
    sl = {}
    for c in claims:
        cid = c["claim_id"]
        sl[cid] = {"compare": _clew_json(["slice", cid, "--compare"])}
        for lvl in (0, 1, 2):
            sl[cid][str(lvl)] = _clew_json(["slice", cid, "--level", str(lvl)])
    _dump(out, {"python": sys.executable, "claims": claims, "runs": runs, "slices": sl})


def _sha(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_RUN_STATE = re.compile(r"/(RUNNING|FINISHED_[A-Z]+)/")


def run_dir_twin(path: str, sid_map: dict[str, str]) -> Path | None:
    """``path`` with original session ids replaced by the re-executed ones,
    in whichever run-state directory (RUNNING / FINISHED_*) exists."""

    mapped = map_session_ids(path, sid_map)
    if mapped == path or not _RUN_STATE.search(mapped):
        return None
    root = Path(_RUN_STATE.split(mapped, 1)[0])
    states = sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []  # fmt: skip
    for state in states:
        cand = Path(_RUN_STATE.sub(f"/{state}/", mapped, count=1))
        if cand.is_file():
            return cand
    return None


def recreate_links(links: list[dict], sandbox: Path, project: str = PROJECT) -> list[str]:  # fmt: skip
    """Recreate a slice's symlinks (clew >= 0.24.3 ``links``) in ``sandbox``.

    The recorded scripts open the LINK paths; the slice's files are the
    resolved targets. Each in-project link is made with its ``recreate`` text
    (relative for an in-project target, the resolved absolute path for an
    external one). Returns the project-relative links made.
    """
    made = []
    for x in links:
        link = x.get("link") or ""
        if not link.startswith(project + "/") or not x.get("recreate"):
            continue
        rel = os.path.relpath(link, project)
        dst = sandbox / rel
        if os.path.lexists(dst):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(x["recreate"], dst)
        made.append(rel)
    return made


def _session_ids() -> set[str]:
    import scitex_clew as clew

    rows = clew.list_runs(limit=100_000)
    return {(r if isinstance(r, dict) else vars(r))["session_id"] for r in rows}


def rerun(plan_path: str, out: str) -> None:
    plan = _load(plan_path)
    sandbox, snap = Path(PROJECT), Path("/snap")
    res: dict = {"plan": plan, "copied": [], "missing_in_snapshot": [], "runs": []}
    for d in plan.get("dirs") or []:
        (sandbox / os.path.relpath(d, PROJECT)).mkdir(
            parents=True, exist_ok=True
        )
    for f in plan["files"]:
        rel = os.path.relpath(f, PROJECT)
        src, dst = snap / rel, sandbox / rel
        if not (src.is_file() or src.is_symlink()):
            res["missing_in_snapshot"].append(rel)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=True)
        res["copied"].append(rel)
    # E2 minimality: an ablated input is replaced by its hash-different
    # placeholder after the copy (_perturb); absent inputs are simply not in
    # plan["files"]
    res["perturbed"] = {}
    for f in plan.get("perturb") or []:
        dst = sandbox / os.path.relpath(f, PROJECT)
        if f.startswith(PROJECT + "/") and dst.is_file():
            res["perturbed"][f] = perturb_file(dst, plan.get("perturb_how") or "rotate")
    res["links_made"] = recreate_links(plan.get("links") or [], sandbox)
    # SCITEX_STORE_DSN is a FRESH empty private database set by the host: the
    # re-executed sessions must never fall back to a default (fleet) store.
    # An explicit allowlist (cf. scripts/_shared/_subenv.py, not importable
    # here): the container env the host set with --cleanenv/--env, by name.
    env = {k: os.environ[k] for k in RERUN_ENV_NAMES if k in os.environ}
    if not env.get("SCITEX_STORE_DSN"):
        sys.exit("rerun needs SCITEX_STORE_DSN (a fresh private database)")
    sid_map: dict[str, str] = {}
    for r in plan["runs"]:
        argv = [r.get("python") or sys.executable, *r["argv"]]
        cwd = r.get("cwd") or PROJECT
        # the recorded cwd is part of the record (a notebook kernel runs in the
        # notebook's directory, which may hold no slice file): make it exist
        if cwd.startswith(PROJECT + "/"):
            (sandbox / os.path.relpath(cwd, PROJECT)).mkdir(parents=True, exist_ok=True)  # fmt: skip
        before = _session_ids()
        t0 = time.time()
        try:
            p = subprocess.run(
                argv, cwd=cwd, env=env,
                capture_output=True, text=True, timeout=plan.get("timeout", 1_800),
            )  # fmt: skip
            rc, tail = p.returncode, (p.stdout + p.stderr)[-3_000:]
        except subprocess.TimeoutExpired:
            rc, tail = 124, "TIMEOUT"
        except (
            OSError
        ) as exc:  # e.g. a recorded interpreter or cwd that cannot exist here
            rc, tail = 127, f"{type(exc).__name__}: {exc}"
        new = sorted(_session_ids() - before)
        if len(new) == 1:
            sid_map[r["session_id"]] = new[0]
        res["runs"].append(
            {"session_id": r["session_id"], "new_session_id": new[0] if len(new) == 1 else None,
             "argv": argv, "rc": rc, "wall_s": round(time.time() - t0, 1), "tail": tail}
        )  # fmt: skip
    target = sandbox / os.path.relpath(plan["target"], PROJECT)
    # a target inside a session's own run directory (<x>_out/<state>/<sid>-*/)
    # is re-produced under the RE-EXECUTED session's id: resolve that twin
    if not target.is_file():
        twin = run_dir_twin(str(target), sid_map)
        if twin is not None:
            target = twin
            res["target_via_run_dir"] = str(target)
    res["target_hash_after"] = _sha(target)
    res["target_hash_recorded"] = plan.get("target_hash")
    res["hash_match"] = res["target_hash_after"] == plan.get("target_hash")
    res["values"] = {
        c["claim_id"]: _value_check(c, target) for c in plan.get("claims") or []
    }
    _dump(out, res)


def pip(plan_path: str, out: str) -> None:
    """Restore packages the slice runs recorded but the image lacks (network on)."""
    plan = _load(plan_path)
    res = {"requested": plan.get("pip") or []}
    if res["requested"]:
        p = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "--no-deps", *res["requested"]],
            capture_output=True, text=True, timeout=1_800,
        )  # fmt: skip
        res.update({"rc": p.returncode, "tail": (p.stdout + p.stderr)[-2_000:]})
    _dump(out, res)


def _value_check(claim: dict, target: Path) -> dict:
    """Re-read the claim's value from the re-produced file via Clew itself."""
    if not target.is_file():
        return {"checked": False, "reason": "target not produced"}
    keys = claim.get("source_keys")
    if isinstance(keys, str):
        try:
            keys = json.loads(keys)  # stx-allow: STX-IO006
        except ValueError:
            keys = None
    # clew 0.23 form: {".": {"pointer": "/a/b"}} (RFC 6901 JSON pointer)
    pointers = [
        v["pointer"]
        for v in (keys.values() if isinstance(keys, dict) else [])
        if isinstance(v, dict) and "pointer" in v
    ]
    if not pointers:
        return {"checked": False, "reason": f"no JSON pointer in source_keys {keys!r}"}
    if target.suffix.lower() not in (".json", ".yaml", ".yml"):
        return {"checked": False, "reason": f"pointer into {target.suffix} file"}
    import yaml

    obj = yaml.safe_load(target.read_text())  # stx-allow: STX-IO010
    try:
        for part in pointers[0].lstrip("/").split("/") if pointers[0] != "" else []:
            part = part.replace("~1", "/").replace("~0", "~")
            obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    except (KeyError, IndexError, ValueError, TypeError):
        return {"checked": True, "match": False, "reason": "pointer does not resolve"}
    want = claim.get("claim_value")
    nums = re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(want))
    # a labelled value ("q1 = 3.2") carries its number last
    want_num = nums[-1] if nums else want
    tol = claim.get("tolerance") or 0.0
    if isinstance(tol, dict):
        tol = tol.get("abs_tol") or 0.0
    try:
        ok = abs(float(obj) - float(want_num)) <= max(float(tol), 1e-12)
    except (TypeError, ValueError):
        ok = str(obj) == str(want)
    return {"checked": True, "match": ok}


if __name__ == "__main__":
    if sys.argv[1] == "slices":
        slices(sys.argv[2])
    elif sys.argv[1] == "pip":
        pip(sys.argv[2], sys.argv[3])
    elif sys.argv[1] == "rerun":
        rerun(sys.argv[2], sys.argv[3])
    else:
        sys.exit(f"unknown mode {sys.argv[1]}")
