"""Batch-2 driver (DEVELOPMENT): 4 projects x {A0, A3} x 3 repeats via scripts/_runner.

Operator-side. Every agent runs inside apptainer through ``python -m scripts._runner
run``; this file only schedules, rotates keys and keeps a resumable state file.

    python docs/dev-runs/2026-11-18-capsule-batch2.driver.py   # (re)start; skips finished

* order: the 24 (arm, project, repeat) cells shuffled with ``random.Random(SEED)``
* concurrency: at most CONCURRENCY runner processes at once
* keys: re-probed (names only) before every launch; an alive slot not in use by a
  concurrent run is taken round-robin. No alive slot -> stop cleanly.
* free space: >= MIN_FREE_GB on / and /scratch before every launch (the runner's
  own pre-flight is set to the same threshold).
* a run whose agent ended non-zero with a rate-limit/quota signature is not
  finished: its out dir is moved to _quota_failed/ and it is retried (max 2 tries).
* state.json: finished runs, attempts, the order, the seed, key probes.
"""

from __future__ import annotations

import datetime as dt
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SAC_SRC = Path.home() / "proj/scitex-agent-container/src"
sys.path[:0] = [str(REPO), str(SAC_SRC)]
from scripts._runner._files import read_json, write_json  # noqa: E402
from scripts._runner._keys import DEFAULT_KEY_VARS, probe_keys  # noqa: E402

OUT = Path("/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-18-batch2")
STATE = OUT / "state.json"
PROJECTS = Path("/scratch/ywatanabe/paper-scitex-clew-data/batch2v4/projects")
IMAGE = Path.home() / ".cache/stx-oneshot/images/agent-99665cb5882b.sif"
TASK = REPO / "scripts/_runner/tasks/reproduce_and_answer.txt"
SEED = 20261118
ARMS = ("A0", "A3")
PROJ = ("p1", "p2", "p3", "p4")
REPEATS = 3
CONCURRENCY = 3
MAX_TURNS = 150
BUDGET_S = 2700  # 45 min agent wall
MIN_FREE_GB = 50
MAX_TRIES = 2
QUOTA_RE = re.compile(
    r"\b429\b|rate.?limit|quota|insufficient.?(credit|balance)|usage limit", re.I
)

ENV = {
    **os.environ,
    "SCITEX_RUNNER_STAGE": "/scratch/ywatanabe/stx-oneshot",
    "APPTAINER_TMPDIR": "/scratch/ywatanabe/stx-oneshot/_apptainer_tmp",
    "SCITEX_RUNNER_MIN_FREE_GB": str(MIN_FREE_GB),
    "PYTHONPATH": f"{REPO}:{SAC_SRC}",
}

lock = threading.Lock()
in_use: set[str] = set()
stop = threading.Event()


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def load_state() -> dict:
    if STATE.is_file():
        return read_json(STATE)
    cells = [f"{a}-{p}-r{k}" for a in ARMS for p in PROJ for k in range(1, REPEATS + 1)]
    order = sorted(cells)
    random.Random(SEED).shuffle(order)
    return {
        "created": now(),
        "seed": SEED,
        "order": order,
        "image": str(IMAGE),
        "task": str(TASK),
        "max_turns": MAX_TURNS,
        "budget_s": BUDGET_S,
        "concurrency": CONCURRENCY,
        "finished": {},
        "attempts": {},
        "key_probes": [],
        "rotation_last": None,
        "stopped": None,
    }


def save_state(state: dict) -> None:
    tmp = write_json(STATE.with_suffix(".tmp"), state)
    tmp.replace(STATE)


def free_gb() -> dict:
    return {p: round(shutil.disk_usage(p).free / 1e9, 1) for p in ("/", "/scratch")}


def take_key(state: dict) -> str | None:
    """Probe (names only), record, and take an alive slot not in use."""
    probe = probe_keys(DEFAULT_KEY_VARS)
    verdicts = {v: r["verdict"] for v, r in probe.items()}
    state["key_probes"].append({"t": now(), "verdicts": verdicts})
    alive = sorted(v for v, r in verdicts.items() if r == "alive")
    if not alive:
        return None
    free = [v for v in alive if v not in in_use] or alive
    last = state.get("rotation_last")
    later = [v for v in free if last is not None and v > last]
    choice = later[0] if later else free[0]
    state["rotation_last"] = choice
    in_use.add(choice)
    return choice


def quota_suspect(out: Path) -> bool:
    res = out / "result.json"
    if res.is_file():
        r = read_json(res)
        if r.get("hermes_exit_code") == 0:
            return False
    text = ""
    for name in ("stderr.txt", "runner.log"):
        p = out / name
        if p.is_file():
            text += p.read_text(errors="replace")[-20000:]
    return bool(QUOTA_RE.search(text))


def run_one(cell: str, key: str) -> dict:
    arm, proj, rep = cell.split("-")
    out = OUT / cell
    logf = OUT / "_logs" / f"{cell}.{int(time.time())}.log"
    logf.parent.mkdir(parents=True, exist_ok=True)
    argv = [
        sys.executable, "-m", "scripts._runner", "run",
        "--arm", arm, "--project", str(PROJECTS / proj), "--task", str(TASK),
        "--out", str(out), "--image", str(IMAGE), "--key-var", key,
        "--max-turns", str(MAX_TURNS), "--budget-s", str(BUDGET_S),
        "--trace", "--check",
    ]  # fmt: skip
    t0 = time.time()
    with open(logf, "w") as fh:
        try:
            rc = subprocess.run(
                argv, cwd=REPO, env=ENV, stdout=fh, stderr=subprocess.STDOUT,
                timeout=BUDGET_S + 3600,
            ).returncode  # fmt: skip
        except subprocess.TimeoutExpired:
            rc = 124
    return {"cell": cell, "key_var": key, "runner_rc": rc, "wall_s": round(time.time() - t0, 1),
            "log": str(logf), "ended": now()}  # fmt: skip


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    state = load_state()
    state["stopped"] = None
    state.setdefault("restarts", []).append(now())
    pending = [c for c in state["order"] if c not in state["finished"]]
    for c in pending:  # leftovers of an interrupted attempt are kept, never reused
        if (OUT / c).exists():
            dest = OUT / "_incomplete" / f"{c}-{int(time.time())}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(OUT / c), dest)
    save_state(state)
    queue = list(pending)
    running = {}
    with ThreadPoolExecutor(CONCURRENCY) as pool:
        while queue or running:
            while queue and len(running) < CONCURRENCY and not stop.is_set():
                fg = free_gb()
                if min(fg.values()) < MIN_FREE_GB:
                    state["stopped"] = {"t": now(), "reason": f"free space {fg}"}
                    stop.set()
                    break
                with lock:
                    key = take_key(state)
                    if key is None:
                        state["stopped"] = {"t": now(), "reason": "no alive key slot"}
                        stop.set()
                        save_state(state)
                        break
                    cell = queue.pop(0)
                    state["attempts"].setdefault(cell, []).append(
                        {"started": now(), "key_var": key, "free_gb": fg}
                    )
                    save_state(state)
                print(f"{now()} launch {cell} key={key}", flush=True)
                running[pool.submit(run_one, cell, key)] = cell
                time.sleep(20)  # stagger container start-up
            if not running:
                break
            done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            for fut in done:
                cell = running.pop(fut)
                info = fut.result()
                out = OUT / cell
                with lock:
                    in_use.discard(info["key_var"])
                    state["attempts"][cell][-1].update(info)
                    quota = quota_suspect(out)
                    ok = (out / "result.json").is_file() and not quota
                    if ok:
                        state["finished"][cell] = info
                    else:
                        tries = len(state["attempts"][cell])
                        sub = "_quota_failed" if quota else "_failed"
                        if out.exists():
                            dest = OUT / sub / f"{cell}-{int(time.time())}"
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            shutil.move(str(out), dest)
                            state["attempts"][cell][-1]["moved_to"] = str(dest)
                        if tries < MAX_TRIES:
                            queue.append(cell)
                    save_state(state)
                print(
                    f"{now()} end {cell} rc={info['runner_rc']} ok={ok} wall={info['wall_s']}",
                    flush=True,
                )
            if stop.is_set() and not running:
                break
    state["missing"] = [c for c in state["order"] if c not in state["finished"]]
    state["completed_at"] = now()
    save_state(state)
    print(f"{now()} done: {len(state['finished'])}/{len(state['order'])} finished; "
          f"missing {state['missing']}", flush=True)  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
