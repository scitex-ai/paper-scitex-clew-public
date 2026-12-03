"""Subprocess helpers of the SAC driver: plain runs, git with the driver's
own identity, and ``sac`` with the allowlisted environment."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from scripts._runner._run import RunError
from scripts._shared._subenv import APPTAINER_NAMES, child_env

from . import _layout as L

#: Identity for the driver's own commits: NEUTRAL, because an agent sees the
#: staged project's commit (``git log``) and a role word there ("solver",
#: "reader") would tell an E4 reader whose material it reads (live pilot
#: 2026-11-19). And NO hooks: the operator's git
#: init templates install hooks (e.g. a formatter in pre-commit) that would
#: rewrite staged files and leave the spec repo "dirty" for SAC's authority gate.
GIT_ID = [
    "-c",
    "user.name=project",
    "-c",
    "user.email=project@localhost",
    "-c",
    "core.hooksPath=/dev/null",
]

def _last_json(stdout: str):
    """The JSON object on the last stdout line of a helper subprocess."""
    line = stdout.strip().splitlines()[-1]
    return json.loads(line)  # stx-allow: STX-IO006 (CLI stdout, not a file)


def _run(argv, *, log: Path | None = None, env=None, timeout=600, check=True, cwd=None):
    """``env=None`` is the base allowlist + apptainer's own host names
    (scripts/_shared/_subenv.py), never this process' environment."""
    if env is None:
        env = child_env(*APPTAINER_NAMES)
    proc = subprocess.run(
        argv, capture_output=True, text=True, env=env, timeout=timeout, cwd=cwd
    )
    if log is not None:
        with open(log, "a") as fh:
            fh.write(
                f"\n$ {' '.join(map(str, argv[:4]))} ...\n{proc.stdout}{proc.stderr}"
            )
    if check and proc.returncode != 0:
        raise RunError(
            f"{argv[0]} {argv[1:3]} failed rc={proc.returncode}: {proc.stderr[-800:]}"
        )
    return proc


def _git(repo: Path, *args, log=None):
    return _run(["git", "-C", str(repo), *GIT_ID, *args], log=log, timeout=120)


def sac(*args, log: Path, env=None, timeout=900, check=True):
    return _run(
        [str(L.SAC_BIN), *args],
        log=log,
        env=env or L.sac_env(),
        timeout=timeout,
        check=check,
    )
