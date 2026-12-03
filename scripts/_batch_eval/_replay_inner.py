"""In-container half of a REPLAY (runs under the image's agent venv).

    python _replay_inner.py restore PLAN_JSON OUT_JSON     (network ON)
        pip-installs, one by one, the distributions the agent had installed
        into its run overlay (``plan["restore"]``) into THIS replay's overlay.

    python _replay_inner.py replay PLAN_JSON OUT_JSON      (network OFF)
        /work/project is the cleaned copy of the agent's final project and
        SCITEX_STORE_DSN a FRESH private database. Executes ``plan["steps"]``
        (the original sessions, in start order, with their recorded argv, cwd
        and interpreter), each under ``strace`` into /rlogs/step_NN.strace;
        maps original session ids to the new ones; re-registers every
        original claim the replayed scripts did not register themselves
        (same locator and source, session ids mapped); then runs
        ``clew verify --strict``.

Plain json on purpose: the instrument must not record itself into the store.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _replay_plan import claim_kwargs

PROJECT = "/work/project"


def _dump(path: str, obj) -> None:
    text = json.dumps(obj, indent=1, default=str)  # stx-allow: STX-IO006
    Path(path).write_text(text + "\n")


def _load(path: str):
    return json.loads(Path(path).read_text())  # stx-allow: STX-IO006


def restore(plan_path: str, out: str) -> None:
    plan = _load(plan_path)
    res = []
    for req in plan.get("restore") or []:
        p = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "--no-deps", req],
            capture_output=True, text=True, timeout=1_800,
        )  # fmt: skip
        res.append({"req": req, "rc": p.returncode, "tail": (p.stdout + p.stderr)[-600:]})  # fmt: skip
    _dump(out, {"python": sys.executable, "results": res})


def _session_ids() -> set[str]:
    import scitex_clew as clew

    out = set()
    for r in clew.list_runs(limit=100_000):
        r = r if isinstance(r, dict) else vars(r)
        out.add(r["session_id"])
    return out


def _claims() -> dict[str, dict]:
    import scitex_clew as clew

    out = {}
    for c in clew.list_claims(limit=100_000, include_superseded=True):
        d = {k: v for k, v in vars(c).items() if not k.startswith("_")}
        out[d["claim_id"]] = d
    return out


def replay(plan_path: str, out: str) -> None:
    plan = _load(plan_path)
    if not os.environ.get("SCITEX_STORE_DSN"):
        sys.exit("replay needs SCITEX_STORE_DSN (a fresh private database)")
    strace = ["strace", *shlex.split(plan["strace_flags"])]
    steps, sid_map = [], {}
    for i, st in enumerate(plan["steps"]):
        row = {k: st.get(k) for k in ("orig_session_id", "orig_status", "source", "cwd")}  # fmt: skip
        if not st.get("argv"):
            row.update(rc=None, skipped="no executable argv in the record")
            steps.append(row)
            continue
        before = _session_ids()
        log = f"/rlogs/step_{i:02d}.strace"
        argv = [st.get("python") or sys.executable, *st["argv"]]
        t0 = time.time()
        try:
            # the tracee starts in /work/project and changes to the recorded
            # cwd itself, so the trace parser sees the chdir (strace does not
            # log a tracee's initial cwd)
            p = subprocess.run(
                [*strace, "-o", log, "sh", "-c", 'cd "$0" && exec "$@"',
                 st.get("cwd") or PROJECT, *argv], cwd=PROJECT,
                capture_output=True, text=True, timeout=plan.get("timeout", 1_800),
            )  # fmt: skip
            rc, tail = p.returncode, (p.stdout + p.stderr)[-2_500:]
        except subprocess.TimeoutExpired:
            rc, tail = 124, "TIMEOUT"
        new = sorted(_session_ids() - before)
        if len(new) == 1:
            sid_map[st["orig_session_id"]] = new[0]
        row.update(rc=rc, wall_s=round(time.time() - t0, 1), new_sessions=new,
                   strace_log=log, argv0=argv[:2], tail=tail)  # fmt: skip
        steps.append(row)
    by_script = _claims()
    registered = []
    for c in plan["claims"]:
        if c["claim_id"] in by_script:
            continue
        kw = claim_kwargs(c, sid_map)
        try:
            import scitex_clew as clew

            # the container's --pwd is /work/project, as for the agent
            clew.add_claim(**kw)
            registered.append({"claim_id": c["claim_id"], "ok": True})
        except (
            Exception
        ) as exc:  # stx-allow: fallback (reason: recorded per claim, never hidden)
            registered.append({"claim_id": c["claim_id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"[:500]})  # fmt: skip
    v = subprocess.run(
        ["clew", "verify", "--strict"], cwd=PROJECT, capture_output=True, text=True, timeout=1_800,
    )  # fmt: skip
    final = _claims()
    _dump(out, {
        "python": sys.executable,
        "steps": steps,
        "sid_map": sid_map,
        "claims_by_scripts": sorted(set(by_script) & {c["claim_id"] for c in plan["claims"]}),
        "claims_extra_by_scripts": sorted(set(by_script) - {c["claim_id"] for c in plan["claims"]}),
        "claims_reregistered": registered,
        "claims_final": final,
        "verify_strict": {"rc": v.returncode, "tail": (v.stdout + v.stderr)[-4_000:]},
    })  # fmt: skip


if __name__ == "__main__":
    {"restore": restore, "replay": replay}[sys.argv[1]](sys.argv[2], sys.argv[3])
