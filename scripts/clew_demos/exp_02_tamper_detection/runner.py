#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-03-27 (ywatanabe)"
# File: scripts/exp_02_tamper_detection/runner.py

"""Trial runner: executes pipeline, applies tamper, verifies detection."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from .tampers import TAMPER_TYPES
from .templates import COLLECT_HASHES_SCRIPT, HASH_VERIFY_SCRIPT, PIPELINE_SCRIPT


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


def find_output_dir(workdir):
    """Find the pipeline_out directory (named after the script).

    @stx.session outputs go to <workdir>/pipeline_out/ with structure:
      pipeline_out/
        <output_files>          # actual data files
        FINISHED_SUCCESS/
          <session_id>/         # session metadata (logs, configs)
    """
    pout = os.path.join(workdir, "pipeline_out")
    if os.path.isdir(pout):
        return pout
    # Fallback: try script_out
    sout = os.path.join(workdir, "script_out")
    if os.path.isdir(sout):
        return sout
    return None


def run_script(script_content, workdir, script_name, args=None, timeout=120):
    """Run a Python script as a subprocess, return (result, elapsed)."""
    script_path = os.path.join(workdir, script_name)
    with open(script_path, "w") as f:
        f.write(script_content)
    from _shared._subenv import child_env  # scripts/ is on sys.path (driver)

    cmd = [sys.executable, script_path] + (args or [])
    t0 = time.perf_counter()
    result = subprocess.run(
        cmd,
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=child_env(*_CHILD_ENV_NAMES),
    )
    elapsed = time.perf_counter() - t0
    return result, elapsed


def _error_record(tamper_name, repeat, pipeline_time, error, **overrides):
    """Build an error record with defaults."""
    rec = {
        "tamper_type": tamper_name,
        "repeat": repeat,
        "pipeline_ok": False,
        "tamper_applied": False,
        "tamper_detected": None,
        "expected_detection": tamper_name != "no_tamper",
        "correct": False,
        "detection_time_s": None,
        "pipeline_time_s": pipeline_time,
        "error": error,
    }
    rec.update(overrides)
    return rec


def run_single_trial(tamper_name, tamper_fn, repeat):
    """Run one trial: pipeline -> hash -> tamper -> verify. Returns a dict."""
    tmpdir = tempfile.mkdtemp(prefix=f"clew_tamper_{tamper_name}_")
    try:
        # Step 1: Run pipeline
        print("  [1] Running pipeline...")
        result, pipeline_time = run_script(
            PIPELINE_SCRIPT,
            tmpdir,
            "pipeline.py",
            timeout=180,
        )
        if result.returncode != 0:
            print(f"  PIPELINE FAILED (rc={result.returncode})")
            if result.stderr:
                for line in result.stderr.strip().split("\n")[-5:]:
                    print(f"    ERR: {line[:150]}")
            return _error_record(
                tamper_name,
                repeat,
                pipeline_time,
                f"pipeline failed rc={result.returncode}",
            )

        # Find output dir (pipeline_out/ contains data files)
        output_dir = find_output_dir(tmpdir)
        if not output_dir:
            print("  ERROR: output directory not found")
            return _error_record(
                tamper_name,
                repeat,
                pipeline_time,
                "output dir not found",
                pipeline_ok=True,
            )
        print(f"  Output dir: {os.path.basename(output_dir)}")

        # Step 2: Collect ground truth hashes
        print("  [2] Collecting ground truth hashes...")
        hashes_json = os.path.join(tmpdir, "ground_truth_hashes.json")
        hash_res, _ = run_script(
            COLLECT_HASHES_SCRIPT,
            tmpdir,
            "collect_hashes.py",
            args=[output_dir, hashes_json],
        )
        if hash_res.returncode != 0 or not os.path.exists(hashes_json):
            print("  ERROR: hash collection failed")
            return _error_record(
                tamper_name,
                repeat,
                pipeline_time,
                "hash collection failed",
                pipeline_ok=True,
            )

        # Step 3: Apply tamper
        print(f"  [3] Applying tamper: {tamper_name}...")
        tamper_ok, tamper_detail = tamper_fn(output_dir)
        print(f"      {tamper_detail}")
        if not tamper_ok:
            return _error_record(
                tamper_name,
                repeat,
                pipeline_time,
                f"tamper failed: {tamper_detail}",
                pipeline_ok=True,
            )

        # Step 4: Verify
        print("  [4] Running verification...")
        verify_json = os.path.join(tmpdir, "verification_result.json")
        verify_res, verify_time = run_script(
            HASH_VERIFY_SCRIPT,
            tmpdir,
            "verify.py",
            args=[hashes_json, output_dir, verify_json],
        )
        if verify_res.returncode != 0 or not os.path.exists(verify_json):
            print("  ERROR: verification script failed")
            if verify_res.stderr:
                print(f"    {verify_res.stderr.strip()[-200:]}")
            return _error_record(
                tamper_name,
                repeat,
                pipeline_time,
                "verification failed",
                pipeline_ok=True,
                tamper_applied=True,
                detection_time_s=verify_time,
            )

        with open(verify_json) as f:
            vresult = json.load(f)

        detected = vresult.get("tamper_detected", False)
        expected = tamper_name != "no_tamper"
        correct = detected == expected
        n_mm = vresult.get("n_mismatched", 0)
        n_ms = vresult.get("n_missing", 0)
        n_ok = vresult.get("n_verified", 0)

        status_str = "DETECTED" if detected else "CLEAN"
        correct_str = "CORRECT" if correct else "WRONG"
        print(
            f"  Result: {status_str} ({correct_str}) "
            f"[verified={n_ok}, mismatch={n_mm}, missing={n_ms}] "
            f"in {verify_time:.3f}s"
        )

        return {
            "tamper_type": tamper_name,
            "repeat": repeat,
            "pipeline_ok": True,
            "tamper_applied": True,
            "tamper_detected": detected,
            "expected_detection": expected,
            "correct": correct,
            "detection_time_s": verify_time,
            "pipeline_time_s": pipeline_time,
            "n_mismatched": n_mm,
            "n_missing": n_ms,
            "n_verified": n_ok,
            "error": None,
        }

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def run_all_trials(n_repeats=5):
    """Run all tamper types for n_repeats. Returns list of record dicts."""
    all_records = []
    for repeat in range(n_repeats):
        print(f"\n{'=' * 70}")
        print(f"  REPEAT {repeat + 1}/{n_repeats}")
        print(f"{'=' * 70}")
        for tamper_name, tamper_fn in TAMPER_TYPES.items():
            print(f"\n--- Tamper: {tamper_name} (repeat {repeat + 1}) ---")
            record = run_single_trial(tamper_name, tamper_fn, repeat)
            all_records.append(record)
    return all_records


# EOF
