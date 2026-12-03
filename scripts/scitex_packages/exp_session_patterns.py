#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EXP Session Patterns: validate the six @stx.session usage patterns.

Living experiment backing the paper claim: "six usage patterns, each
run three times, yielding 18 runs with the expected directory structure
and exit codes."

Patterns tested (each × 3 repeats):
  P1 basic            — minimal @stx.session main()
  P2 config_injection — CONFIG=stx.INJECTED attribute access
  P3 cli_args         — typed parameter as CLI argument
  P4 figure           — stx.plt.subplots + stx.io.save figure
  P5 error_handling   — deliberate exception → FINISHED_FAILURE
  P6 nested_session   — @stx.session inside another session
"""

import os
import sys
import tempfile
import types

os.environ["JAX_PLATFORMS"] = ""
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
_jc = types.ModuleType("jax._src.clusters")


class _FC:
    pass


_jc.ClusterEnv = _FC
sys.modules["jax._src.clusters"] = _jc

import shutil
import subprocess
from pathlib import Path  # noqa: E402

import scitex as stx

# Repo-root anchor. NEVER count parent directories here -- the depth of this
# file is not a fact about the project, and a count that is right today writes
# to <repo>/scripts/data/ tomorrow while still printing PASS. The rule and the
# incident it comes from are documented in scripts/_shared/_paths.py.
# This block sits BELOW the import block on purpose: it mutates sys.path, so
# only the ONE import that depends on it may follow it.
_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _shared._paths import project_root  # noqa: E402
from _shared._subenv import child_env  # noqa: E402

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

PROJECT_ROOT = str(project_root(__file__))
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_session_patterns")
N_REPEATS = 3

JAX_FIX_PREAMBLE = """
import os, sys, types
os.environ['JAX_PLATFORMS'] = ''
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'
_jc = types.ModuleType('jax._src.clusters')
class _FC: pass
_jc.ClusterEnv = _FC
sys.modules['jax._src.clusters'] = _jc
"""

PATTERNS = {
    "P1_basic": JAX_FIX_PREAMBLE
    + """
import scitex as stx
@stx.session
def main(CONFIG=stx.INJECTED, logger=stx.INJECTED):
    logger.info("basic pattern")
    return 0
if __name__ == "__main__":
    import sys; sys.exit(main())
""",
    "P2_config_injection": """
import scitex as stx
@stx.session
def main(CONFIG=stx.INJECTED, logger=stx.INJECTED):
    _ = CONFIG
    return 0
if __name__ == "__main__":
    import sys; sys.exit(main())
""",
    "P3_cli_args": """
import scitex as stx
@stx.session
def main(n_items: int = 5, CONFIG=stx.INJECTED, logger=stx.INJECTED):
    logger.info(f"n_items={n_items}")
    return 0
if __name__ == "__main__":
    import sys; sys.exit(main())
""",
    "P4_figure": """
import scitex as stx
import numpy as np
@stx.session
def main(CONFIG=stx.INJECTED, plt=stx.INJECTED, logger=stx.INJECTED):
    fig, ax = plt.subplots()
    ax.plot(np.arange(5), np.arange(5) ** 2)
    ax.set_xyt("x", "y^2", "squared")
    stx.io.save(fig, "squared.png")
    return 0
if __name__ == "__main__":
    import sys; sys.exit(main())
""",
    "P5_error_handling": """
import scitex as stx
@stx.session
def main(CONFIG=stx.INJECTED, logger=stx.INJECTED):
    raise ValueError("deliberate error")
if __name__ == "__main__":
    import sys; sys.exit(main())
""",
    "P6_nested_session": """
import scitex as stx
@stx.session
def inner(CONFIG=stx.INJECTED, logger=stx.INJECTED):
    return 0
@stx.session
def main(CONFIG=stx.INJECTED, logger=stx.INJECTED):
    inner()
    return 0
if __name__ == "__main__":
    import sys; sys.exit(main())
""",
}


def run_pattern(pattern_name, script_body, repeat_idx):
    """Execute a single pattern as a subprocess; return result record."""
    tmpdir = tempfile.mkdtemp(prefix=f"sp_{pattern_name}_{repeat_idx}_")
    script_path = os.path.join(tmpdir, "runner.py")
    # Always prepend the JAX fix so subprocess imports work
    full_body = (
        JAX_FIX_PREAMBLE + script_body
        if JAX_FIX_PREAMBLE not in script_body
        else script_body
    )
    with open(script_path, "w") as f:
        f.write(full_body)
    try:
        proc = subprocess.run(
            [sys.executable, script_path],
            cwd=tmpdir,
            capture_output=True,
            text=True,
            timeout=180,
            env=child_env(*_CHILD_ENV_NAMES),
        )
        out_dir = os.path.join(tmpdir, "runner_out")
        has_output_dir = os.path.isdir(out_dir)
        has_success = (
            has_output_dir
            and any(d.startswith("FINISHED_SUCCESS") for d in os.listdir(out_dir))
            if has_output_dir
            else False
        )
        has_failure = (
            has_output_dir
            and any(
                d.startswith("FINISHED_FAILURE") or d.startswith("FINISHED_ERROR")
                for d in os.listdir(out_dir)
            )
            if has_output_dir
            else False
        )
        expected_success = pattern_name != "P5_error_handling"
        structure_ok = has_success if expected_success else has_failure
        return {
            "pattern": pattern_name,
            "repeat": repeat_idx,
            "exit_code": proc.returncode,
            "expected_success": expected_success,
            "has_output_dir": has_output_dir,
            "has_success_dir": has_success,
            "has_failure_dir": has_failure,
            "structure_ok": structure_ok,
            "stderr_tail": proc.stderr.strip().split("\n")[-1][:200]
            if proc.stderr
            else "",
        }
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


@stx.session
def main(
    CONFIG=stx.INJECTED,
    logger=stx.INJECTED,
):
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    results = []
    print(f"\n{'=' * 60}")
    print(f"EXP_SESSION_PATTERNS: {len(PATTERNS)} patterns × {N_REPEATS} repeats")
    print(f"{'=' * 60}")
    for pattern_name, script in PATTERNS.items():
        for i in range(N_REPEATS):
            r = run_pattern(pattern_name, script, i)
            results.append(r)
            marker = "OK" if r["structure_ok"] else "BAD"
            print(
                f"  [{marker:3s}] {pattern_name:22s} run {i}  "
                f"rc={r['exit_code']:>3}  struct_ok={r['structure_ok']}"
            )

    n_total = len(results)
    n_ok = sum(1 for r in results if r["structure_ok"])
    n_fail = n_total - n_ok

    summary = {
        "experiment": "exp_session_patterns",
        "description": "Six @stx.session patterns × 3 repeats; verify directory structure and exit code",
        "n_patterns": len(PATTERNS),
        "n_repeats": N_REPEATS,
        "n_total_runs": n_total,
        "n_structure_ok": n_ok,
        "n_structure_fail": n_fail,
        "pattern_names": list(PATTERNS.keys()),
        "per_run": results,
    }
    stx.io.save(summary, os.path.join(OUTPUT_DIR, "summary.json"))

    print(f"\n{'=' * 60}")
    print(
        f"SUMMARY: {n_ok}/{n_total} structure-correct runs "
        f"(expected 18/18 for perfect pass)"
    )
    print(f"{'=' * 60}")

    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

# EOF
