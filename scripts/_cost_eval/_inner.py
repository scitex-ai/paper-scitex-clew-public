"""In-container half of E5 (runs under the image's agent venv; plain stdlib).

    python _inner.py env OUT_JSON
        interpreter, package versions, CPU/memory/kernel as seen in the container.

    python _inner.py steps PLAN_JSON OUT_JSON
        executes ``plan["steps"]`` in order exactly as recorded (argv, cwd,
        interpreter), each timed: wall (monotonic), user+sys CPU and peak RSS
        of the step's process tree (``os.wait4`` rusage: the child plus every
        descendant it reaped), exit code, load average around the step.

    python _inner.py vcost SPEC_JSON OUT_JSON
        verification cost of ONE claim in a copy of a built project: removes
        every other claim from this copy's store, measures the claim's slice
        (level 0 and 1: runs, files, nodes, edges, bytes) and the project, then
        times ``clew --version`` (CLI floor), ``clew verify``, ``clew verify
        --strict`` and ``clew claim verify <id>``: ``repeats`` + 1 rounds, the
        command order shuffled per round (seeded), round 0 discarded as warm-up.

The instrument never imports SciTeX while timing and records nothing into the
store (``vcost`` deletes claims of its own copy before timing, by design).
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

PROJECT = "/work/project"


def _dump(path: str, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1, default=str)  # stx-allow: STX-IO006
    Path(path).write_text(text + "\n")


def _load(path: str):
    return json.loads(Path(path).read_text())  # stx-allow: STX-IO006


def _loadavg() -> list[float]:
    try:
        return [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]
    except OSError:
        return []


def timed(argv: list[str], cwd: str, log: str | None, timeout: float) -> dict:
    """Run ``argv`` to completion; wall, CPU and peak RSS of its process tree."""
    fh = open(log, "ab") if log else subprocess.DEVNULL  # noqa: SIM115
    try:
        t0 = time.perf_counter()
        p = subprocess.Popen(argv, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT)
        killer = threading.Timer(timeout, p.kill)
        killer.start()
        try:
            _, status, ru = os.wait4(p.pid, 0)
        finally:
            killer.cancel()
        wall = time.perf_counter() - t0
        rc = os.waitstatus_to_exitcode(status)
        p.returncode = rc  # already reaped by wait4
    finally:
        if log:
            fh.close()
    return {"rc": rc, "wall_s": wall, "user_s": ru.ru_utime, "sys_s": ru.ru_stime,
            "cpu_s": ru.ru_utime + ru.ru_stime, "maxrss_kb": ru.ru_maxrss,
            "timed_out": wall >= timeout}  # fmt: skip


def steps(plan_path: str, out: str) -> None:
    plan = _load(plan_path)
    rows = []
    for i, st in enumerate(plan["steps"]):
        argv = [st.get("python") or sys.executable, *st["argv"]]
        load0 = _loadavg()
        row = timed(argv, st.get("cwd") or PROJECT, f"{Path(out).parent}/step_{i:02d}.log",
                    plan.get("timeout", 1_800))  # fmt: skip
        row.update(argv=st["argv"][:3], cwd=st.get("cwd"), load_before=load0, load_after=_loadavg())  # fmt: skip
        rows.append(row)
    _dump(out, {"python": sys.executable, "steps": rows})


def env(out: str) -> None:
    from importlib.metadata import PackageNotFoundError, version

    vers = {}
    for d in ("scitex", "scitex-clew", "scitex-session", "scitex-io", "scitex-logging", "numpy"):  # fmt: skip
        try:
            vers[d] = version(d)
        except PackageNotFoundError:
            vers[d] = None
    cpu = ""
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            cpu = line.split(":", 1)[1].strip()
            break
    mem = Path("/proc/meminfo").read_text().splitlines()[0]
    _dump(out, {"python": sys.executable, "python_version": sys.version.split()[0],
                "packages": vers, "cpu_model": cpu, "cpu_count": os.cpu_count(),
                "mem_total": mem.split(":", 1)[1].strip(), "kernel": os.uname().release,
                "loadavg": _loadavg()})  # fmt: skip


# ---------------------------------------------------------------- verify cost
def _clew_json(args: list[str]) -> dict:
    p = subprocess.run(["clew", *args, "--json"], cwd=PROJECT, capture_output=True, text=True, timeout=1_800)  # fmt: skip
    try:
        doc = json.loads(p.stdout)  # stx-allow: STX-IO006
        return {"rc": p.returncode, "json": doc}
    except ValueError:
        return {"rc": p.returncode, "stdout": p.stdout[-2_000:], "stderr": p.stderr[-2_000:]}  # fmt: skip


def _size(paths) -> tuple[int, int]:
    n = b = 0
    for p in paths:
        if os.path.isfile(p):
            n += 1
            b += os.path.getsize(p)
    return n, b


def slice_stats(j: dict) -> dict:
    files = [f["path"] for f in j.get("files") or []]
    n_present, nbytes = _size(files)
    c = j.get("counts") or {}
    return {"runs": c.get("runs"), "files": c.get("files"), "nodes": c.get("nodes"),
            "edges": c.get("edges"), "bytes": nbytes, "files_present": n_present}  # fmt: skip


def project_stats(root: str = PROJECT) -> dict:
    n = b = 0
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            if os.path.isfile(p) and not os.path.islink(p):
                n += 1
                b += os.path.getsize(p)
    return {"files": n, "bytes": b}


def vcost(spec_path: str, out: str) -> None:
    import scitex_clew as clew

    spec = _load(spec_path)
    cid = spec["claim_id"]
    others = [c.claim_id for c in clew.list_claims(limit=100_000, include_superseded=True) if c.claim_id != cid]  # fmt: skip
    for o in others:
        clew.remove_claim(o)
    runs = clew.list_runs(limit=100_000)
    s1 = _clew_json(["slice", cid, "--level", "1"])
    s0 = _clew_json(["slice", cid, "--level", "0"])
    cmds = {"cli_floor": ["clew", "--version"], "verify": ["clew", "verify"],
            "verify_strict": ["clew", "verify", "--strict"],
            "claim_verify": ["clew", "claim", "verify", cid]}  # fmt: skip
    rng = random.Random(f"{spec['seed']}|{cid}")
    rows = []
    for rnd in range(spec["repeats"] + 1):
        order = list(cmds)
        rng.shuffle(order)
        for name in order:
            r = timed(cmds[name], PROJECT, None, 1_800)
            rows.append({"round": rnd, "warmup": rnd == 0, "cmd": name, **r})
    _dump(out, {"claim_id": cid, "removed_other_claims": len(others),
                "project": {**project_stats(), "runs_recorded": len(runs)},
                "slice1": slice_stats(s1.get("json") or {}) if "json" in s1 else {"error": s1},
                "slice0": slice_stats(s0.get("json") or {}) if "json" in s0 else {"error": s0},
                "timings": rows})  # fmt: skip


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "env":
        env(sys.argv[2])
    else:
        {"steps": steps, "vcost": vcost}[cmd](sys.argv[2], sys.argv[3])
