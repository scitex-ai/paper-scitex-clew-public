"""One-shot, containerised agent runner for the capsule experiments.

Infrastructure, not a research script: it stages a project, runs ONE Hermes
agent one-shot inside apptainer (derived image with the pinned current
SciTeX stack in /opt/venv-agent), and writes a self-contained run record.

    from scripts._runner import run, manipulation_check
    res = run("A3", project_dir, task_file, out_dir, "OPENCODE_GO_API_KEY_05", image)
    manipulation_check(out_dir)

CLI: ``python -m scripts._runner {run,check,probe-keys,arms} --help``.
E1 capture recall: ``result.json`` records ``store.host_dsn``, the in-container
project path (``container_project``) and, with ``trace=True``, ``strace.log``
for ``python -m scripts._capture_recall``.
"""

from ._arms import Arm, load_arms, resolve_arm
from ._check import manipulation_check, static_check
from ._env import assert_env, parse_lock
from ._keys import alive, next_key, probe_keys
from ._run import RunError, apptainer_argv, parse_transcript, run

__all__ = [
    "Arm",
    "RunError",
    "alive",
    "apptainer_argv",
    "assert_env",
    "load_arms",
    "manipulation_check",
    "next_key",
    "parse_lock",
    "parse_transcript",
    "probe_keys",
    "resolve_arm",
    "run",
    "static_check",
]
