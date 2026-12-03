#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_09_clew_levels/helpers.py

"""Shared helpers: hashing, script execution, output discovery."""

import hashlib
import os
import subprocess
import sys
import time

JAX_FIX_PREAMBLE = """\
import os, sys, types
os.environ['JAX_PLATFORMS'] = ''
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'
_jc = types.ModuleType('jax._src.clusters')
class _FC:
    pass
_jc.ClusterEnv = _FC
sys.modules['jax._src.clusters'] = _jc
"""


def hash_file(path):
    """Return SHA256 hex digest (first 32 chars) of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:32]


#: What a SciTeX demo pipeline needs from the caller besides the base
#: allowlist (scripts/_shared/_subenv.py): its store/state and interpreter
#: setup, and the JAX/TF workaround this process sets at import.
_CHILD_ENV_NAMES = (
    "SCITEX_STORE_DSN",
    "SCITEX_DIR",
    "VIRTUAL_ENV",
    "PYTHONPATH",
    "JAX_PLATFORMS",
    "TF_CPP_MIN_LOG_LEVEL",
    "XDG_CACHE_HOME",
    "MPLCONFIGDIR",
)


def _get_scitex_env():
    """Return env dict ensuring scitex is importable in subprocesses.

    An explicit allowlist (never a copy of this process' environment).
    """
    from _shared._subenv import child_env  # scripts/ is on sys.path (driver)

    env = child_env(*_CHILD_ENV_NAMES)
    try:
        import scitex as _stx

        src_dir = os.path.dirname(os.path.dirname(_stx.__file__))
        existing = env.get("PYTHONPATH", "")
        if src_dir not in existing:
            env["PYTHONPATH"] = f"{src_dir}:{existing}" if existing else src_dir
    except ImportError:
        pass
    return env


def run_script(script_content, workdir, script_name="pipeline.py", timeout=120):
    """Run a Python script in a subprocess, return (rc, stdout, stderr, elapsed)."""
    script_path = os.path.join(workdir, script_name)
    with open(script_path, "w") as f:
        f.write(script_content)
    t0 = time.perf_counter()
    result = subprocess.run(
        [sys.executable, script_path],
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=_get_scitex_env(),
    )
    elapsed = time.perf_counter() - t0
    return result.returncode, result.stdout, result.stderr, elapsed


def find_session_outputs(workdir):
    """Find output files produced by @stx.session scripts.

    Session outputs go to {script_name}_out/ relative to the script location.
    We scan all *_out/ directories for data files, excluding logs and configs.
    """
    outputs = {}
    skip_dirs = {"FINISHED_SUCCESS", "FINISHED_FAILURE", "RUNNING", "CONFIGS", "logs"}
    skip_exts = {".log", ".yaml", ".pkl"}

    for entry in os.listdir(workdir):
        out_dir = os.path.join(workdir, entry)
        if not (entry.endswith("_out") and os.path.isdir(out_dir)):
            continue
        for root, dirs, files in os.walk(out_dir):
            # Skip metadata subdirectories
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fname in files:
                _, ext = os.path.splitext(fname)
                if ext in skip_exts:
                    continue
                fpath = os.path.join(root, fname)
                outputs[fname] = {
                    "path": fpath,
                    "hash": hash_file(fpath),
                    "size": os.path.getsize(fpath),
                }
    return outputs


# EOF
