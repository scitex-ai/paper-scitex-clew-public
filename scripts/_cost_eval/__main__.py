"""E5 — is recording cheap, and does verification scale with the slice? (DEVELOPMENT harness)

    python -m scripts._cost_eval overhead --image SIF --out-root DIR --seed N \\
        [--repeats R] [--jobs J] [--keep] [--extra-conditions noclewstub] SOURCE ...
    python -m scripts._cost_eval verify --image SIF --out-root DIR --seed N \\
        [--repeats R] [--max-claims M] [--jobs J] [--reuse-base] SOURCE ...
    python -m scripts._cost_eval table OVERHEAD_DIR [VERIFY_DIR]

SOURCE is ``synth:N<n>-K<k>-<small|large>`` (``_synth``), ``probe:<name>``
(``scripts/_batch_eval/probes``) or ``run:<RUN_DIR>`` (a finished batch run).
``overhead`` runs every workload under the conditions of ``_overhead`` (full,
noaudit, noclew, and plain for synthetic projects; ``--extra-conditions
noclewstub`` adds the stub baseline as a cross-check, reusing units already
measured in the same out-root); ``verify`` times per-claim
verification on E3-style builds (``_verify``). Everything runs in the solver
image, network none, private databases; host, CPU, load and versions are
written to ``<DIR>/env.json``.
"""

from __future__ import annotations

import argparse
import os
import platform
import socket
import subprocess
import sys
import time
from pathlib import Path

from scripts._batch_eval._common import _apptainer
from scripts._runner._files import read_json, write_json
from scripts._runner._layout import IMAGE_MANIFEST
from scripts._shared._subenv import APPTAINER_NAMES, child_env

from . import _overhead, _report, _verify

E5_INNER = Path(__file__).resolve().parent


def host_env(image: Path, out_root: Path) -> dict:
    """Host + container facts for the record (no environment variables)."""
    cpu = next((ln.split(":", 1)[1].strip() for ln in Path("/proc/cpuinfo").read_text().splitlines()
                if ln.startswith("model name")), None)  # fmt: skip
    ap = subprocess.run(["apptainer", "--version"], capture_output=True, text=True, timeout=60, env=child_env(*APPTAINER_NAMES))  # fmt: skip
    lock = read_json(IMAGE_MANIFEST)
    tmp = out_root / "_env"
    (tmp / "home").mkdir(parents=True, exist_ok=True)
    (tmp / "work").mkdir(exist_ok=True)
    _apptainer(image, [(E5_INNER, "/e5bin:ro"), (tmp, "/envout")], ["python", "/e5bin/_inner.py", "env", "/envout/container.json"],
               home=tmp / "home", workdir=tmp / "work", log=tmp / "env.log")  # fmt: skip
    ctr = (
        read_json(tmp / "container.json")
        if (tmp / "container.json").is_file()
        else None
    )
    return {"host": socket.gethostname(), "kernel": platform.release(), "cpu_model": cpu,
            "cpu_count": os.cpu_count(), "loadavg": list(os.getloadavg()),
            "mem_total": Path("/proc/meminfo").read_text().splitlines()[0].split(":", 1)[1].strip(),
            "apptainer": ap.stdout.strip(), "image": str(image),
            "image_sha256_lock": lock.get("image_sha256") if Path(lock.get("image_path", "")) == image else None,
            "image_key_packages_lock": lock.get("key_packages"), "container": ctr,
            "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}  # fmt: skip


def _record_env(image: Path, out_root: Path, phase: str, args: dict) -> None:
    path = out_root / "env.json"
    cur = read_json(path) if path.is_file() else {}
    # every invocation is kept (a resumed run appends; nothing is overwritten)
    legacy = [{"phase": p, **cur.pop(p)} for p in ("start", "end") if p in cur]
    cur["records"] = [
        *legacy,
        *(cur.get("records") or []),
        {"phase": phase, **host_env(image, out_root)},
    ]
    cur["records"][-1]["args"] = args
    cur.setdefault("args", args)  # the first invocation's; each record has its own
    write_json(path, cur)


def table(overhead_dir: Path, verify_dir: Path | None) -> str:
    parts = []
    for d in (overhead_dir, verify_dir):
        if d and (d / "env.json").is_file():
            e = read_json(d / "env.json")
            recs = e.get("records") or [
                {"phase": p, **e[p]} for p in ("start", "end") if p in e
            ]
            for h in recs:
                phase = h.get("phase")
                c = (h.get("container") or {}).get("packages") or {}
                parts.append(f"- `{d.name}` {phase}: host {h.get('host')}, {h.get('cpu_model')} ×{h.get('cpu_count')}, "
                             f"{h.get('mem_total')}, kernel {h.get('kernel')}, load {h.get('loadavg')}, {h.get('apptainer')}, "
                             f"{h.get('time_utc')}; in-container: {c}")  # fmt: skip
            parts.append(f"- `{d.name}` args: {e.get('args')}")
    out = "\n".join(parts) + "\n\n"
    rows = _overhead.collect(overhead_dir)
    if rows:
        ck = _report.checks(rows)
        out += (f"Checks: {ck['units']} timed units; container failures {len(ck['container_failures'])} "
                f"{ck['container_failures'][:5]}; step exit-code parity violations vs `full` {len(ck['rc_parity_violations'])} "
                f"{ck['rc_parity_violations'][:5]}; `noclew` units with recording rows (runs/files/lineage) "
                f"{ck['noclew_units_with_recording_rows']}/{ck['noclew_units']}, with claim rows from explicit calls "
                f"{ck['noclew_units_with_claim_rows']}/{ck['noclew_units']}"
                + (f"; `noclewstub` units with store rows {ck['noclewstub_units_with_store_rows']}/{ck['noclewstub_units']}"
                   if ck["noclewstub_units"] else "") + ".\n\n")  # fmt: skip
        out += _report.overhead_tables(rows) + "\nPooled by material:\n\n" + _report.pooled(rows)  # fmt: skip
        xc = _report.stub_crosscheck(rows)
        if xc:
            out += ("\nBaseline cross-check: `noclew` (supported switch `SCITEX_CLEW_CAPTURE=0`) vs `noclewstub` "
                    "(Clew replaced by an inert stub, the former baseline), wall median [IQR]:\n\n" + xc)  # fmt: skip
    if verify_dir:
        projects = _verify.collect(verify_dir)
        excl = [f"- excluded `{p['key']}`: {p['excluded']}" for p in projects if p.get("excluded")]  # fmt: skip
        v = _report.verify_rows(projects)
        out += ("\n**Verification cost per claim** (median [IQR] wall of the timed rounds; one claim left in the store):\n\n"
                + ("\n".join(excl) + "\n\n" if excl else "") + _report.verify_table(v)
                + "\nScaling fits (log–log OLS on the median strict − floor):\n\nSynthetic projects (slice and project size set independently):\n\n"
                + _report.scaling(v, ("synth",)) + "\nAll projects:\n\n" + _report.scaling(v)
                + "\nSynthetic claims ordered by slice (matched slices across project sizes):\n\n"
                + _report.matched_slices(v))  # fmt: skip
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts._cost_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("overhead", "verify"):
        p = sub.add_parser(name)
        p.add_argument("sources", nargs="+")
        p.add_argument("--image", required=True)
        p.add_argument("--out-root", required=True)
        p.add_argument("--seed", type=int, required=True)
        p.add_argument("--repeats", type=int, default=5)
        p.add_argument("--jobs", type=int, default=1)
        if name == "overhead":
            p.add_argument(
                "--keep", action="store_true", help="keep each unit's workdir"
            )
            # one value per flag (append): a nargs="*" option would swallow the sources
            p.add_argument("--extra-conditions", action="append", default=[], choices=_overhead.EXTRA_CONDITIONS,
                           help="cross-check conditions added to these sources (existing units are reused)")  # fmt: skip
        else:
            p.add_argument("--max-claims", type=int, default=3)
            p.add_argument("--reuse-base", action="store_true")
    t = sub.add_parser("table")
    t.add_argument("overhead_dir")
    t.add_argument("verify_dir", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "table":
        print(table(Path(a.overhead_dir), Path(a.verify_dir) if a.verify_dir else None))
        return 0
    if a.repeats < 1:
        ap.error("--repeats must be >= 1")
    image, out_root = Path(a.image), Path(a.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    args = {k: v for k, v in vars(a).items() if k != "cmd"}
    _record_env(image, out_root, "start", args)
    if a.cmd == "overhead":
        _overhead.run(a.sources, image, out_root, a.repeats, a.seed, a.jobs, a.keep, tuple(a.extra_conditions))  # fmt: skip
    else:
        _verify.run(a.sources, image, out_root, a.repeats, a.seed, a.max_claims, a.jobs, rebuild=not a.reuse_base)  # fmt: skip
    _record_env(image, out_root, "end", args)
    print(
        table(out_root, None)
        if a.cmd == "overhead"
        else table(Path(os.devnull), out_root)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
