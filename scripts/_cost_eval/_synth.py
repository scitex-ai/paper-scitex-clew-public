"""SYNTHETIC E5 projects: N input files, K part runs, small or large files.

A spec ``N<n>-K<k>-<size>`` (e.g. ``N1000-K10-small``) is a deterministic
project (no benchmark material):

* ``data/f_00000.npy`` ... N float64 arrays, ``small`` = 128 values (1 KiB
  payload) or ``large`` = 131072 values (1 MiB payload); generated once per
  (N, size, seed) under a cache and HARD-LINKED into every copy (inputs are
  only read, so all copies share one set of bytes on disk);
* ``scripts/calc_part_sum.py --part i --nparts K`` (K runs): each sums its
  contiguous N/K share of the inputs into ``summary_<i>.json``;
* ``scripts/calc_total.py`` (1 run): sums the K summaries into ``total.json``;
* ``plain/`` — the same two programs WITHOUT SciTeX (argparse, np.load,
  json), writing the same output paths: the no-SciTeX baseline;
* ``scripts/register_claims.py`` (verify-cost builds only): claim
  ``part_0000`` (slice = 1 run + N/K inputs) and ``total`` (slice = K+1 runs +
  N inputs). Slice size and project size are therefore set independently:
  N1000-K100 and N10-K1 both give a 10-input ``part_0000`` slice.

The project is a git repository (code committed, ``data/`` ignored), as a
research project normally is.
"""

from __future__ import annotations

import os
import random
import re
import shutil
import struct
import threading
from array import array
from pathlib import Path

from scripts._batch_eval._probes import _init_repo

TEMPLATE = Path(__file__).resolve().parent / "synth_project"
C_PROJECT = "/work/project"
#: float64 values per input file
SIZES = {"small": 128, "large": 131_072}
#: one dataset build at a time (verify builds run projects in parallel; two specs share a dataset)
_DATASET_LOCK = threading.Lock()
_SPEC = re.compile(r"^N(\d+)-K(\d+)-(small|large)$")


def parse(spec: str) -> dict:
    m = _SPEC.match(spec)
    if not m:
        raise ValueError(f"synthetic spec must look like N100-K10-small, got {spec!r}")
    n, k, size = int(m[1]), int(m[2]), m[3]
    if not 1 <= k <= n:
        raise ValueError(f"{spec}: need 1 <= K <= N")
    return {"n": n, "k": k, "size": size, "values": SIZES[size]}


def npy_bytes(values) -> bytes:
    """A NumPy ``.npy`` (format 1.0) of a 1-D little-endian float64 array."""
    vals = array("d", values)
    if struct.pack("=d", 1.0) != struct.pack("<d", 1.0):
        vals.byteswap()
    header = "{'descr': '<f8', 'fortran_order': False, 'shape': (%d,), }" % len(vals)
    pad = 64 - (10 + len(header) + 1) % 64
    header = header + " " * pad + "\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header)) + header.encode("latin1") + vals.tobytes()  # fmt: skip


def make_dataset(cache: Path, n: int, size: str, seed: int) -> Path:
    """``cache/N<n>-<size>-s<seed>/f_*.npy`` (idempotent; returns the dir)."""
    d = cache / f"N{n}-{size}-s{seed}"
    with _DATASET_LOCK:
        return _make_dataset(d, n, size, seed)


def _make_dataset(d: Path, n: int, size: str, seed: int) -> Path:
    done = d / ".complete"
    if done.is_file():
        return d
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    rng = random.Random(f"{seed}|{n}|{size}")
    for i in range(n):
        (d / f"f_{i:05d}.npy").write_bytes(npy_bytes(rng.random() for _ in range(SIZES[size])))  # fmt: skip
    done.write_text("ok\n")
    return d


def stage_code(workdir: Path) -> None:
    """The project's code and git history (no data)."""
    shutil.copytree(TEMPLATE, workdir)
    for p in workdir.rglob("__pycache__"):
        shutil.rmtree(p)
    (workdir / ".gitignore").write_text("data/\n")
    _init_repo(workdir)


def link_data(dataset: Path, workdir: Path) -> int:
    """Hard-link the dataset's files into ``workdir/data`` (same bytes, no copy)."""
    dst = workdir / "data"
    dst.mkdir(exist_ok=True)
    n = 0
    for f in sorted(dataset.glob("f_*.npy")):
        os.link(f, dst / f.name)
        n += 1
    return n


def steps(spec: str, condition: str, claims: bool = False) -> list[dict]:
    """The project's steps: K part runs then the total; ``plain`` runs the twins."""
    p = parse(spec)
    d = "plain" if condition == "plain" else "scripts"
    out = [{"argv": [f"{d}/calc_part_sum.py", "--part", str(i), "--nparts", str(p["k"])], "cwd": C_PROJECT}
           for i in range(p["k"])]  # fmt: skip
    out.append({"argv": [f"{d}/calc_total.py"], "cwd": C_PROJECT})
    if claims:
        out.append({"argv": ["scripts/register_claims.py"], "cwd": C_PROJECT, "session": False})  # fmt: skip
    return out
