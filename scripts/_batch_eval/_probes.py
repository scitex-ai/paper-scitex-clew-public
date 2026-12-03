"""E2 PROBES: small synthetic projects for capture paths the batches did not replay.

    python -m scripts._batch_eval probes --image SIF --out-root DIR [--only NAME ...]
    python -m scripts._batch_eval probes-table DIR

Each probe under ``probes/<name>/`` is a deterministic project (no benchmark
material, no LLM): ``project/`` is copied to ``/work/project``, ``probe.json``
says which symlinks to create in it, which files to place OUTSIDE it, the steps
to execute and what to expect. The probe's own scripts register their claims.

A probe runs exactly like a replay (see ``_replay``): its steps execute in the
image under ``strace`` with network none and a fresh private database
(``_replay_inner.py replay``, which ends with ``clew verify --strict``), then
E1 is scored with ``scripts._capture_recall`` against the strace logs and E2
with the level-1 slice sufficiency re-execution of ``_e2``. :func:`judge`
turns the outcome into per-probe checks; a probe passes when all hold.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from scripts._runner import _store
from scripts._runner._files import read_json, write_json
from scripts._runner._layout import STAGE_ROOT
from scripts._runner._run import STRACE_FLAGS

from ._common import INNER_DIR, _apptainer, _dsn
from ._e1 import e1
from ._e2 import _image_packages, e2
from ._minimality import minimality, summarize

PROBES_DIR = Path(__file__).resolve().parent / "probes"
C_PROJECT = "/work/project"
C_HOME = "/home/agent"


def probe_names() -> list[str]:
    return sorted(p.parent.name for p in PROBES_DIR.glob("*/probe.json"))


def load_probe(name: str) -> dict:
    spec = read_json(PROBES_DIR / name / "probe.json")
    if not spec.get("steps") or "expect" not in spec:
        raise ValueError(f"probe {name}: probe.json needs steps and expect")
    return spec


def stage_probe(name: str, spec: dict, workdir: Path, home: Path) -> None:
    """Copy the probe project to ``workdir``, create its links, place externals.

    A link target is written verbatim; an absolute one names the CONTAINER
    path (``/work/project/...``), as a researcher's link inside the run would.
    Externals under ``/home/agent`` go to ``home`` (bound there).
    """
    shutil.copytree(PROBES_DIR / name / "project", workdir, symlinks=True)
    if spec.get("vcs", True):
        _init_repo(workdir)
    for link, target in spec.get("links") or []:
        where = workdir / link
        where.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, where)
    for cpath, src in (spec.get("externals") or {}).items():
        if not (cpath == C_HOME or cpath.startswith(C_HOME + "/")):
            raise ValueError(f"probe {name}: external {cpath} must lie under {C_HOME}")
        dst = home / os.path.relpath(cpath, C_HOME)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROBES_DIR / name / src, dst)


def _init_repo(workdir: Path) -> None:
    """Make the probe project a version-controlled repository with one commit.

    A research project normally is a repository; the probes model that.
    ``"vcs": false`` opts out: scitex-session >= 0.3.7 then finds the root
    from the project layout (session#71; probe ``nonvcs_layout``), where
    0.3.6 fell back to the script's directory.
    """
    import subprocess

    ident = ["-c", "user.name=probe", "-c", "user.email=probe@localhost"]
    for args in (["init", "-q"], ["add", "-A"], [*ident, "commit", "-q", "-m", "probe project"]):  # fmt: skip
        subprocess.run(["git", "-C", str(workdir), *args], check=True, capture_output=True)  # fmt: skip


def probe_plan(name: str, spec: dict) -> dict:
    """The ``_replay_inner.py replay`` plan of a probe (no claims to re-register)."""
    steps = []
    for i, st in enumerate(spec["steps"]):
        argv = st.get("argv")
        if st.get("command_file"):
            argv = ["-c", (PROBES_DIR / name / st["command_file"]).read_text()]
        steps.append({"orig_session_id": f"{name}-step{i}", "orig_status": "success",
                      "argv": argv, "cwd": st.get("cwd") or C_PROJECT, "python": None,
                      "source": "probe", "session": st.get("session", True)})  # fmt: skip
    return {"steps": steps, "claims": [], "restore": [], "strace_flags": STRACE_FLAGS, "timeout": 900}  # fmt: skip


def run_probe(name: str, image: Path, out_root: Path) -> dict:
    spec = load_probe(name)
    rid = f"probe_{name}"
    rd = out_root / f"probe-{name}"
    shutil.rmtree(rd, ignore_errors=True)
    ev, stage = rd / "evaluation", rd / "stage"
    for d in (ev, *(stage / s for s in ("home", "work", "overlay", "plan", "rlogs"))):
        d.mkdir(parents=True)
    stage_probe(name, spec, rd / "workdir", stage / "home")
    plan = probe_plan(name, spec)
    write_json(stage / "plan" / "plan.json", plan)
    binds = [(rd / "workdir", C_PROJECT), (stage / "plan", "/plan"),
             (stage / "rlogs", "/rlogs"), (INNER_DIR, "/evbin:ro")]  # fmt: skip
    db, clone = f"pr_{rid}", f"pre_{rid}"
    _store.drop_db(db)
    _store.create_db(db)
    rc = _apptainer(image, binds, ["python", "/evbin/_replay_inner.py", "replay", "/plan/plan.json", "/plan/replay.json"],
                    pwd=C_PROJECT, env={"SCITEX_STORE_DSN": _dsn(db)}, timeout=3_600,
                    overlay=stage / "overlay", home=stage / "home", workdir=stage / "work",
                    log=ev / "replay.log")  # fmt: skip
    if (stage / "plan" / "replay.json").is_file():
        shutil.copy2(stage / "plan" / "replay.json", ev / "replay.json")
    rep = read_json(ev / "replay.json") if (ev / "replay.json").is_file() else {"error": f"replay rc={rc}"}  # fmt: skip
    sessions = sorted({s for st in rep.get("steps") or [] for s in st.get("new_sessions") or []})  # fmt: skip
    out: dict = {"probe": name, "image": str(image), "purpose": spec.get("purpose"),
                 "steps": [{k: s.get(k) for k in ("rc", "new_sessions", "argv0")} for s in rep.get("steps") or []],
                 "verify_strict_rc": (rep.get("verify_strict") or {}).get("rc"),
                 "verify_strict_tail": ((rep.get("verify_strict") or {}).get("tail") or "")[-1_500:],
                 "error": rep.get("error")}  # fmt: skip
    _store.drop_db(clone)
    _store.create_db(clone, template=db)
    try:
        logs = sorted((stage / "rlogs").glob("step_*.strace"))
        out["e1"] = e1(rd, ev, image, clone, sessions, logs=logs) if sessions else None
        pk = _image_packages(image, STAGE_ROOT / "_ev_image_pkgs" / f"{image.stem}.json")  # fmt: skip
        out["e2"] = e2(rd, ev, image, clone, pk, rid, ext_roots={C_HOME: stage / "home"})  # fmt: skip
    finally:
        _store.drop_db(clone)
        _store.drop_db(db)
        shutil.rmtree(stage / "overlay", ignore_errors=True)
    slices = read_json(ev / "slices.json") if (ev / "slices.json").is_file() else {}
    # E2 minimality (node ablation) + size, in the same sandboxed re-run path
    m = minimality(rd, image, rid, ext_roots={C_HOME: stage / "home"}) if slices else {}  # fmt: skip
    out["minimality"] = summarize(m) if m.get("claims") else None
    out["judge"] = judge(spec, out, slices, m)
    write_json(ev / "summary.json", out)
    return out


def _level1(slices: dict) -> list[dict]:
    return [((s.get("1") or {}).get("json") or {}) for s in (slices.get("slices") or {}).values()]  # fmt: skip


def _project_roots(runs: list[dict]) -> set[str]:
    """Every ``project_root`` value recorded anywhere in the runs' metadata."""
    found: set[str] = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "project_root" and isinstance(v, str):
                    found.add(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    for r in runs:
        walk(r.get("metadata") or {})
    return found


def _rel(path: str) -> str:
    return (
        os.path.relpath(path, C_PROJECT) if path.startswith(C_PROJECT + "/") else path
    )


def judge_minimality(want: dict, m: dict, slices: dict) -> dict[str, bool]:
    """Checks of a probe whose minimal answer is known by construction.

    ``want`` (``expect.minimality``): ``level`` (default "1"), ``necessary`` and
    ``unnecessary`` node names (project-relative files, ``run:<script>``),
    ``exec_only`` (read, content unused) and ``not_in_slice`` (files or
    ``run:<script>`` that must not appear in the level's slice at all).
    """
    lvl = str(want.get("level", "1"))
    rows = [((r.get(lvl) or {}).get("minimality") or {}) for r in (m.get("claims") or {}).values()]  # fmt: skip
    ok = bool(rows) and all("nodes" in r for r in rows)
    verdict = [{n["name"]: n["necessary"] for n in r.get("nodes") or []} for r in rows]
    checks = {"minimality_ablated": ok}
    if "necessary" in want:
        checks["minimality_necessary"] = ok and all(all(v.get(n) is True for n in want["necessary"]) for v in verdict)  # fmt: skip
    if "unnecessary" in want:
        checks["minimality_unnecessary"] = ok and all(all(v.get(n) is False for n in want["unnecessary"]) for v in verdict)  # fmt: skip
    if "exec_only" in want:
        checks["minimality_exec_only"] = ok and all(set(want["exec_only"]) <= set(r.get("exec_only") or []) for r in rows)  # fmt: skip
    if "not_in_slice" in want:
        runs = {r["session_id"]: r for r in slices.get("runs") or []}
        seen = []
        for s in (slices.get("slices") or {}).values():
            j = (s.get(lvl) or {}).get("json") or {}
            names = {_rel(f["path"]) for f in j.get("files") or []}
            names |= {"run:" + _rel(runs[r]["script_path"]) for r in j.get("runs") or [] if r in runs and runs[r].get("script_path")}  # fmt: skip
            seen.append(names)
        checks["minimality_not_in_slice"] = bool(seen) and all(not (set(want["not_in_slice"]) & n) for n in seen)  # fmt: skip
    return checks


def judge(spec: dict, out: dict, slices: dict, m: dict | None = None) -> dict:
    """Per-probe checks from the probe's ``expect`` (all must hold to pass)."""
    exp = spec["expect"]
    checks: dict[str, bool] = {}
    # A step's expected exit code is 0 unless the probe declares ``expect_rc``
    # (one code or a list, e.g. a run killed by SIGKILL: -9 / 137 via strace).
    sess = [(s, st) for s, st in zip(out.get("steps") or [], spec["steps"]) if st.get("session", True)]  # fmt: skip
    want_rc = lambda st: (
        st["expect_rc"]
        if isinstance(st.get("expect_rc"), list)
        else [st.get("expect_rc", 0)]
    )
    checks["steps_ran"] = bool(sess) and all(
        s.get("rc") in want_rc(st) and len(s.get("new_sessions") or []) == 1 for s, st in sess)  # fmt: skip
    checks["verify_strict_rc"] = out.get("verify_strict_rc") == exp["verify_strict_rc"]
    e2 = out.get("e2") or {}
    claims = e2.get("claims") or {}
    checks["claims_registered"] = bool(claims)
    suff = [
        bool((c.get("sufficiency") or {}).get("sufficient")) for c in claims.values()
    ]
    checks["sufficiency"] = bool(suff) and all(x == exp["sufficient"] for x in suff)
    l1 = _level1(slices)
    want = exp.get("slice") or {}
    if "required_not_bundled_min" in want:
        checks["required_not_bundled"] = bool(l1) and all(len(j.get("required_not_bundled") or []) >= want["required_not_bundled_min"] for j in l1)  # fmt: skip
    if "required_not_bundled_max" in want:
        checks["required_not_bundled_max"] = bool(l1) and all(len(j.get("required_not_bundled") or []) <= want["required_not_bundled_max"] for j in l1)  # fmt: skip
    if "project_root" in exp:
        roots = _project_roots(slices.get("runs") or [])
        checks["project_root"] = roots == {exp["project_root"]}
    if "files_include" in want:
        checks["files_include"] = bool(l1) and all(set(want["files_include"]) <= {_rel(f["path"]) for f in j.get("files") or []} for j in l1)  # fmt: skip
    if "links_include" in want:
        checks["links_include"] = bool(l1) and all(set(want["links_include"]) <= {_rel(x["link"]) for x in j.get("links") or []} for j in l1)  # fmt: skip
    if "packages" in want:
        # distribution names compare case-insensitively (PyYAML == pyyaml)
        checks["packages"] = bool(l1) and all({p.lower() for p in want["packages"]} <= {p.lower() for p in (j.get("environment") or {}).get("packages") or {}} for j in l1)  # fmt: skip
    if "claim_source_contains" in exp:
        srcs = [c.get("source_file") or "" for c in slices.get("claims") or []]
        checks["claim_source"] = bool(srcs) and all(exp["claim_source_contains"] in s for s in srcs)  # fmt: skip
    if "run_status" in exp:
        # the recorded status of each named script's run(s), e.g. "killed"
        runs = slices.get("runs") or []
        checks["run_status"] = all(
            (got := [r.get("status") for r in runs if _rel(r.get("script_path") or "") == script]) and set(got) == {status}
            for script, status in exp["run_status"].items())  # fmt: skip
    if "minimality" in exp:
        checks.update(judge_minimality(exp["minimality"], m or {}, slices))
    return {"pass": all(checks.values()), "checks": checks}


def table(out_root: Path) -> str:
    """Markdown: one row per probe (E1 session-script R/P, E2 sufficiency)."""
    rows = ["| probe | steps | verify --strict rc | E1 recall | E1 precision | E1 ext recall | E1 ext precision | E1 pooled R / P | E2 sufficient | checks | result |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for p in sorted(out_root.glob("probe-*/evaluation/summary.json")):
        s = read_json(p)
        e1s = ((s.get("e1") or {}).get("session_scripts")) or {}
        if not e1s.get("n_units"):  # a `python -c` session: no script unit
            e1s = ((s.get("e1") or {}).get("overall")) or {}
        ext = (e1s.get("by_scope") or {}).get("external") or {}
        pool = (s.get("e1") or {}).get("pooled") or {}
        claims = ((s.get("e2") or {}).get("claims")) or {}
        n_ok = sum(
            bool((c.get("sufficiency") or {}).get("sufficient"))
            for c in claims.values()
        )
        j = s.get("judge") or {}
        failed = [k for k, v in (j.get("checks") or {}).items() if not v]
        fmt = lambda x: "n/a" if x is None else f"{x:.2f}"
        rows.append(
            f"| {s['probe']} | {sum(st.get('rc') == 0 for st in s.get('steps') or [])}/{len(s.get('steps') or [])} "
            f"| {s.get('verify_strict_rc')} | {fmt(e1s.get('recall'))} | {fmt(e1s.get('precision'))} "
            f"| {fmt(ext.get('recall'))} | {fmt(ext.get('precision'))} "
            f"| {fmt(pool.get('recall'))} / {fmt(pool.get('precision'))} "
            f"| {n_ok}/{len(claims)} | {'all hold' if not failed else 'FAILED: ' + ', '.join(failed)} "
            f"| {'PASS' if j.get('pass') else 'FAIL'} |"
        )  # fmt: skip
    return "\n".join(rows) + "\n"
