"""Shared paths and the apptainer wrapper for the batch evaluation."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts._runner import _store
from scripts._runner._layout import PG_PORT, PG_SOCKET_DIR

from scripts._shared._paths import project_root
from scripts._shared._subenv import APPTAINER_NAMES, child_env

REPO = project_root(__file__)
INNER_DIR = Path(__file__).resolve().parent
DATASET_CLI = Path(
    "/scratch/ywatanabe/paper-scitex-clew-data/.venv-dataset-0110/bin/scitex-dataset"
)
C_PG = "/run/stxpg"
NO_UNIT = "<no-project-script>"


def _dsn(db: str) -> str:
    return f"postgresql:///{db}?host={C_PG}&port={PG_PORT}&user={_store.PG_USER}"


def _apptainer(image, binds, argv, net=False, overlay=None, home=None, pwd=None, env=None, timeout=3_600, log=None, workdir=None):  # fmt: skip
    """``workdir`` backs the container's /tmp and /var/tmp with a host dir
    (kept after exit), as the runner does for agent runs."""
    cmd = ["apptainer", "exec", "--containall", "--cleanenv"]
    if not net:
        cmd += ["--net", "--network", "none"]
    if overlay:
        cmd += ["--overlay", str(overlay)]
    if workdir:
        cmd += ["--workdir", str(workdir)]
    if home:
        cmd += ["--home", f"{home}:/home/agent"]
    for src, dst in binds:
        cmd += ["--bind", f"{src}:{dst}"]
    cmd += ["--bind", f"{PG_SOCKET_DIR}:{C_PG}"]
    if pwd:
        cmd += ["--pwd", pwd]
    for k, v in {"PATH": "/opt/venv-agent/bin:/usr/local/bin:/usr/bin:/bin", **(env or {})}.items():  # fmt: skip
        cmd += ["--env", f"{k}={v}"]
    cmd += [str(image), *argv]
    with open(log or os.devnull, "a") as fh:
        try:
            return subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout, env=child_env(*APPTAINER_NAMES)).returncode  # fmt: skip
        except subprocess.TimeoutExpired:
            return 124
