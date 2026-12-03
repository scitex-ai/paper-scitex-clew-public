"""E2: claim slices (levels 0/1/2) and level-1 slice sufficiency re-execution."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from scripts._runner import _store
from scripts._runner._files import read_json, write_json
from scripts._runner._layout import STAGE_ROOT

from ._common import INNER_DIR, _apptainer, _dsn
from ._perturb import perturb_file
from ._replay_plan import C_PROJECT, external_host_path


def _image_packages(image: Path, cache: Path) -> dict[str, str]:
    if not cache.is_file():
        tmp = cache.parent / "_pkgs"
        tmp.mkdir(parents=True, exist_ok=True)
        _apptainer(
            image,
            [(tmp, "/o")],
            ["bash", "-c", "python -m pip list --format json > /o/pkgs.json"],
        )
        rows = read_json(tmp / "pkgs.json")
        write_json(
            cache, {r["name"].lower().replace("_", "-"): r["version"] for r in rows}
        )
    return read_json(cache)


def run_argv(metadata: dict) -> list[str]:
    """The recorded argv of a run, for re-execution.

    A ``python -c`` session records ``argv == ["-c"]``; scitex-session >= 0.3.6
    also records the code as ``entry.command`` (kind ``command``), which is
    then put back after ``-c``. Without it the argv stays as recorded (the
    re-execution then fails loudly, as the record is incomplete).
    """
    argv = list(metadata.get("argv") or [])
    entry = metadata.get("entry") or {}
    if argv[:1] == ["-c"] and len(argv) == 1 and entry.get("kind") == "command" and entry.get("command"):  # fmt: skip
        return ["-c", entry["command"]]
    return argv


def run_step(run: dict, recipe: dict | None) -> dict:
    """How the sufficiency re-execution runs one slice run.

    A run with a re-execution recipe in its slice (clew >= 0.26: a run a
    Jupyter notebook made, ``reruns[sid]``) runs the recipe, i.e. the
    notebook headless from the recorded cwd; a kernel's argv is not a
    command line. Every other run replays its recorded argv from its cwd.
    """
    meta = run.get("metadata") or {}
    python = (meta.get("python") or {}).get("executable")
    if recipe:
        return {"session_id": run["session_id"], "argv": list(recipe["argv"]),
                "cwd": recipe.get("cwd"), "python": recipe.get("python") or python,
                "recipe": recipe.get("kind")}  # fmt: skip
    return {"session_id": run["session_id"], "argv": run_argv(meta),
            "cwd": meta.get("cwd"), "python": python}  # fmt: skip


def externals(slice_json: dict, project: str = C_PROJECT) -> list[dict]:
    """``[{path, hash}]`` of a slice's inputs outside the project: the
    ``required_not_bundled`` list (clew >= 0.24), plus any slice file outside
    ``project`` (older records)."""
    out = {x["path"]: x.get("hash") for x in slice_json.get("required_not_bundled") or []}  # fmt: skip
    for f in slice_json.get("files") or []:
        p = f["path"]
        if f.get("external") or not (p == project or p.startswith(project + "/")):
            out.setdefault(p, f.get("hash"))
    return [{"path": p, "hash": h} for p, h in sorted(out.items())]


def place_externals(exts: list[dict], roots: dict[str, Path], stage: Path, perturb=(), how: str = "rotate") -> dict:  # fmt: skip
    """Make each external available at its recorded path for a sandbox.

    /tmp and /var/tmp go into ``stage/extwork`` (the container's --workdir),
    /home/agent into ``stage/home``; anything else is bound file by file.
    ``roots`` maps container prefixes to where the replay left them on the
    host. An external named in ``perturb`` (E2 minimality) is placed as its
    hash-different placeholder (a perturbed COPY; the source is untouched).
    Returns ``{"binds", "available", "unavailable"}``.
    """
    res: dict = {"binds": [], "available": [], "unavailable": []}
    homes = {"/tmp": stage / "extwork" / "tmp", "/var/tmp": stage / "extwork" / "var_tmp", "/home/agent": stage / "home"}  # fmt: skip
    for x in exts:
        p = x["path"]
        src = external_host_path(p, roots)
        if src is None or not src.is_file():
            res["unavailable"].append(p)
            continue
        dst = external_host_path(p, homes)
        if dst is None and p in perturb:
            dst = stage / "extbind" / p.lstrip("/")
            res["binds"].append((dst, f"{p}:ro"))
        elif dst is None:
            res["binds"].append((src, f"{p}:ro"))
        if dst is not None:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            if p in perturb:
                perturb_file(dst, how)
        res["available"].append(p)
    return res


def slice_plan(j: dict, runs: dict[str, dict], image_pkgs: dict, project: str = C_PROJECT) -> dict | None:  # fmt: skip
    """The sandbox re-execution plan of ONE claim slice (any level's
    ``clew slice --json``), or None when the slice holds no run.

    ``runs`` maps session id -> run record (``_inner.py slices``). The plan
    copies the slice's non-produced files, the slice runs' scripts and code
    inputs from the snapshot, recreates its links, places its externals and
    replays its runs in start order; ``claims`` is left empty for the caller.
    """
    if not j or not j.get("runs"):
        return None
    produced = {e["target"][5:] for e in j["edges"] if e["kind"] == "output"}
    # external inputs (outside the project; clew >= 0.24 lists them as
    # required_not_bundled): never copied from the snapshot, made
    # available at their recorded path when the replay host has them
    ext = externals(j, project)
    inputs = sorted({f["path"] for f in j["files"]} - produced - {x["path"] for x in ext})  # fmt: skip
    sruns = sorted((runs[r] for r in j["runs"] if r in runs), key=lambda r: r.get("started_at") or "")  # fmt: skip
    code = set()
    for r in sruns:
        cap = (r.get("metadata") or {}).get("capture") or {}
        code |= set(cap.get("code_inputs") or [])
    # a `python -c` run has no script file (script_path "")
    files = sorted(set(inputs) | {r["script_path"] for r in sruns if r.get("script_path")} | code)  # fmt: skip
    # parent dirs of every output the slice runs recorded (incl. siblings
    # dropped at level 1): directory structure the record implies
    outs = set(produced)
    for v in (j.get("dropped_outputs") or {}).values():
        outs |= set(v)
    out_dirs = sorted({os.path.dirname(o) for o in outs})
    target = j["targets"][0]
    thash = next((f["hash"] for f in j["files"] if f["path"] == target), None)
    pip = set()
    for r in sruns:
        for name, ver in ((r.get("metadata") or {}).get("packages") or {}).items():
            if image_pkgs.get(name.lower().replace("_", "-")) != ver:
                pip.add(f"{name}=={ver}")
    return {"target": target, "target_hash": thash, "files": files, "dirs": out_dirs,
            "externals": ext,
            # symlinks the runs opened (clew >= 0.24.3)
            "links": [{k: x.get(k) for k in ("link", "recreate", "in_project")} for x in j.get("links") or []],
            "code_inputs": sorted(code), "pip": sorted(pip),
            # each run's own script (not a slice node: a run attribute)
            "scripts": {r["session_id"]: r.get("script_path") or "" for r in sruns},
            "runs": [run_step(r, (j.get("reruns") or {}).get(r["session_id"])) for r in sruns],
            "claims": [], "timeout": 1_800}  # fmt: skip


def e2(
    run: Path, ev: Path, image: Path, clone: str, image_pkgs: dict, run_id: str,
    ext_roots: dict[str, Path] | None = None, project: str = C_PROJECT,
) -> dict | None:  # fmt: skip
    """``project``: the path the agent worked in (Clew's records name it);
    the workdir copy and every sandbox are bound there."""
    stage = STAGE_ROOT / f"_ev_{run.name}"
    shutil.rmtree(stage, ignore_errors=True)
    for d in ("home", "proj"):
        (stage / d).mkdir(parents=True)
    shutil.copytree(run / "workdir", stage / "proj" / "project", symlinks=True)
    try:
        _apptainer(
            image, [(stage / "proj/project", project), (ev, "/out"), (INNER_DIR, "/evbin:ro")],
            ["python", "/evbin/_inner.py", "slices", "/out/slices.json"],
            home=stage / "home", pwd=project,
            env={"SCITEX_STORE_DSN": _dsn(clone), "STX_EVAL_PROJECT": project}, log=ev / "e2.log",
        )  # fmt: skip
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    if not (ev / "slices.json").is_file():
        return {"error": "slices failed"}
    sl = read_json(ev / "slices.json")
    if not sl["claims"]:
        return {"n_claims": 0}
    runs = {r["session_id"]: r for r in sl["runs"]}
    wd = run / "workdir"

    def fbytes(paths):
        tot = 0
        for p in paths:
            q = wd / os.path.relpath(p, project)
            tot += q.stat().st_size if q.is_file() else 0
        return tot

    claims_out, groups = {}, {}
    for c in sl["claims"]:
        cid = c["claim_id"]
        s = sl["slices"][cid]
        row = {"status": c.get("status"), "levels": {}}
        for lvl in ("0", "1", "2"):
            j = (s.get(lvl) or {}).get("json")
            if not j:
                row["levels"][lvl] = None
                continue
            files = [f["path"] for f in j["files"]]
            scripts = sorted(
                {
                    runs[r]["script_path"]
                    for r in j["runs"]
                    if r in runs and runs[r].get("script_path")
                }
            )
            row["levels"][lvl] = {**j["counts"], "file_bytes": fbytes(files),
                                  "script_bytes": fbytes(scripts)}  # fmt: skip
        j1 = (s.get("1") or {}).get("json")
        plan = slice_plan(j1, runs, image_pkgs, project) if j1 else None
        if plan:
            key = (plan["target"], tuple(r["session_id"] for r in plan["runs"]))
            g = groups.setdefault(key, plan)
            g["claims"].append(
                {
                    k: c.get(k)
                    for k in ("claim_id", "claim_value", "source_keys", "tolerance")
                }
            )
            row["group"] = (
                len(groups) - 1 if key not in groups else list(groups).index(key)
            )
        else:
            row["sufficiency"] = {
                "feasible": False,
                "reason": "level-1 slice has no run",
            }
        claims_out[cid] = row
    reruns = []
    for i, g in enumerate(groups.values()):
        reruns.append(sufficiency(run, ev, image, i, g, run_id, ext_roots, project))
    for cid, row in claims_out.items():
        if "group" in row:
            r = reruns[row["group"]]
            v = (r.get("values") or {}).get(cid) or {}
            row["sufficiency"] = {
                "feasible": True,
                "runs_ok": r.get("runs_ok"),
                "hash_match": r.get("hash_match"),
                "value_match": v.get("match") if v.get("checked") else None,
                "sufficient": bool(
                    r.get("runs_ok") and (r.get("hash_match") or v.get("match"))
                ),
                "missing_in_snapshot": r.get("missing_in_snapshot"),
                "pip_restored": len(r.get("plan", {}).get("pip") or []),
                "target_via_run_dir": bool(r.get("target_via_run_dir")),
                "externals": len(r.get("plan", {}).get("externals") or []),
                "externals_unavailable": (r.get("externals") or {}).get("unavailable"),
            }  # fmt: skip
    return {
        "n_claims": len(sl["claims"]),
        "claims": claims_out,
        "n_rerun_groups": len(groups),
    }


def sufficiency(
    run: Path, ev: Path, image: Path, i: int | str, plan: dict, run_id: str,
    ext_roots: dict[str, Path] | None = None, project: str = C_PROJECT,
) -> dict:  # fmt: skip
    """Re-execute ``plan`` in a fresh sandbox (see ``_inner.py rerun``).

    ``i`` names the outputs (``ev/rerun_<i>.json``, ``ev/suff<i>.log``), the
    stage and the private database, so it must be unique per concurrent call
    and match ``[a-z0-9_]``.
    """
    db = f"sf_{run_id}_{i}"
    _store.drop_db(db)
    _store.create_db(db)
    stage = STAGE_ROOT / f"_suff_{run.name}_{i}"
    shutil.rmtree(stage, ignore_errors=True)
    for d in ("home", "sandbox", "overlay", "plan", "work", "extwork", "extbind"):
        (stage / d).mkdir(parents=True)
    write_json(stage / "plan" / "plan.json", plan)
    placed = place_externals(plan.get("externals") or [], ext_roots or {}, stage,
                             perturb=set(plan.get("perturb") or []), how=plan.get("perturb_how") or "rotate")  # fmt: skip
    binds = [(stage / "sandbox", project), (run / "workdir", "/snap:ro"),
             (stage / "plan", "/plan"), (INNER_DIR, "/evbin:ro"), *placed["binds"]]  # fmt: skip
    try:
        if plan["pip"]:
            _apptainer(image, binds, ["python", "/evbin/_inner.py", "pip", "/plan/plan.json", "/plan/pip.json"],
                       net=True, overlay=stage / "overlay", home=stage / "home", log=ev / f"suff{i}.log")  # fmt: skip
        _apptainer(image, binds, ["python", "/evbin/_inner.py", "rerun", "/plan/plan.json", "/plan/rerun.json"],
                   overlay=stage / "overlay", home=stage / "home", pwd=project,
                   workdir=stage / "extwork",
                   env={"SCITEX_STORE_DSN": _dsn(db), "STX_EVAL_PROJECT": project}, timeout=7_200, log=ev / f"suff{i}.log")  # fmt: skip
        out = (
            read_json(stage / "plan" / "rerun.json")
            if (stage / "plan" / "rerun.json").is_file()
            else {"error": "no rerun output"}
        )
        if (stage / "plan" / "pip.json").is_file():
            out["pip_result"] = read_json(stage / "plan" / "pip.json")
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        _store.drop_db(db)
    out["externals"] = {k: placed[k] for k in ("available", "unavailable")}
    out["runs_ok"] = bool(out.get("runs")) and all(
        r["rc"] == 0 for r in out.get("runs", [])
    )
    write_json(ev / f"rerun_{i}.json", out)
    return out
