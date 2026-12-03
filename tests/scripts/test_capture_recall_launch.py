"""E1 truth: which run a multi-process execution is attributed to.

Everything is traced for real (strace -f). The reads happen in a CHILD
process in every case: a worker spawned by a project script, a worker
spawned by an out-of-project launcher given a project document, and a real
Jupyter kernel started by ``python -m nbconvert --execute``. Subprocesses get
an explicit allowlist environment, never ``os.environ``. Files are written
with plain json on purpose: the tests must not record into a Clew store.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._capture_recall import ROOT_UNIT, parse_strace, trace_run
from scripts._capture_recall._launch import launch

PY = sys.executable

pytestmark = pytest.mark.skipif(
    shutil.which("strace") is None, reason="strace not installed"
)

# an out-of-project "launcher" executes a job document's code in a child
# interpreter, as nbconvert/papermill hand a notebook's cells to a kernel
LAUNCHER = r"""
import json, os, subprocess, sys
args = sys.argv[1:]
out = args[args.index("--report") + 1] if "--report" in args else None
doc = [a for a in args if a.endswith(".json")][-1]
with open(doc) as fh:
    code = json.load(fh)["code"]
subprocess.run([sys.executable, "-c", code], check=True,
               cwd=os.path.dirname(os.path.abspath(doc)), env={})
if out:
    with open(out, "w") as fh:
        fh.write("done")
"""

WORKER_CODE = "open('../data/x.csv').read(); open('../results/out.txt', 'w').write('1')"
WORKER_ITEMS = {("data/x.csv", "input"), ("results/out.txt", "output")}

NOTEBOOK = {
    "cells": [
        {
            "cell_type": "code",
            "execution_count": None,
            "id": "c1",
            "metadata": {},
            "outputs": [],
            "source": [WORKER_CODE],
        }
    ],
    "metadata": {
        "kernelspec": {
            "display_name": "Python 3",
            "language": "python",
            "name": "python3",
        }  # fmt: skip
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}


def _env(tmp: Path, **extra: str) -> dict[str, str]:
    """Allowlist environment for traced commands (no inherited variables)."""
    (tmp / "home").mkdir(exist_ok=True)
    (tmp / "tmp").mkdir(exist_ok=True)
    env = {
        "PATH": os.path.dirname(PY) + os.pathsep + "/usr/bin:/bin",
        "HOME": str(tmp / "home"),
        "TMPDIR": str(tmp / "tmp"),
        "LANG": "C.UTF-8",
    }
    env.update(extra)
    return env


def _project(base: Path) -> tuple[Path, Path]:
    proj = base / "proj"
    for d in ("data", "results", "jobs", "scripts", "notebooks"):
        (proj / d).mkdir(parents=True)
    (proj / "data" / "x.csv").write_text("a\n1\n")
    job = json.dumps({"code": WORKER_CODE})  # stx-allow: STX-IO006
    (proj / "jobs" / "job.json").write_text(job)
    tools = base / "tools"  # the launcher lives OUTSIDE the project
    tools.mkdir()
    (tools / "launcher.py").write_text(LAUNCHER)
    return proj.resolve(), tools


def _rel_units(units, proj: Path) -> dict[str, set[tuple[str, str]]]:
    def rel(p: str) -> str:
        return p if p == ROOT_UNIT else os.path.relpath(p, proj)

    return {rel(u): {(rel(p), r) for p, r in items} for u, items in units.items()}


def _traced(tmp_path_factory, name: str, setup, argv, **env_extra):
    base = tmp_path_factory.mktemp(name)
    proj, tools = _project(base)
    setup(proj, tools)
    env = _env(base, **{k: v.format(tools=tools) for k, v in env_extra.items()})
    log = trace_run(
        argv, proj, base / f"{name}.strace", env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
    )  # fmt: skip
    return _rel_units(parse_strace(log, proj), proj)


# --- script: the reads happen in a child interpreter of a project script ---


@pytest.fixture(scope="module")
def script_units(tmp_path_factory):
    def setup(proj, _tools):
        (proj / "scripts" / "run.py").write_text(
            textwrap.dedent(f"""
            import subprocess, sys
            subprocess.run([sys.executable, "-c", {WORKER_CODE!r}],
                           check=True, cwd="scripts", env={{}})
            """)
        )

    return _traced(tmp_path_factory, "script", setup, [PY, "scripts/run.py"])


def test_script_run_is_the_only_unit(script_units):
    # Arrange
    expected = {"scripts/run.py"}
    # Act
    names = set(script_units)
    # Assert
    assert names == expected


def test_script_child_process_reads_belong_to_the_script_run(script_units):
    # Arrange
    expected = WORKER_ITEMS | {("scripts/run.py", "script")}
    # Act
    items = script_units["scripts/run.py"]
    # Assert
    assert items == expected


# --- launcher: `python -m launcher --report results/report.txt jobs/job.json`


@pytest.fixture(scope="module")
def launcher_units(tmp_path_factory):
    def setup(proj, _tools):
        # exists beforehand but is WRITTEN, never read: not the program
        (proj / "results" / "report.txt").write_text("old")

    argv = [PY, "-m", "launcher", "--report", "results/report.txt", "jobs/job.json"]
    return _traced(tmp_path_factory, "launcher", setup, argv, PYTHONPATH="{tools}")


def test_launcher_run_is_named_by_the_document_it_read(launcher_units):
    # Arrange
    expected = {"jobs/job.json"}
    # Act
    names = set(launcher_units)
    # Assert
    assert names == expected


def test_launcher_child_reads_belong_to_the_document_run(launcher_units):
    # Arrange
    expected = WORKER_ITEMS | {
        ("jobs/job.json", "script"),
        ("results/report.txt", "output"),
    }
    # Act
    items = launcher_units["jobs/job.json"]
    # Assert
    assert items == expected


# --- a tool that only READS a project file (a linter, `pip -r`) is no run ---


@pytest.fixture(scope="module")
def reader_units(tmp_path_factory):
    def setup(_proj, tools):
        (tools / "inspect_doc.py").write_text("import sys\nopen(sys.argv[1]).read()\n")

    argv = [PY, "-m", "inspect_doc", "jobs/job.json"]
    return _traced(tmp_path_factory, "reader", setup, argv, PYTHONPATH="{tools}")


def test_tool_reading_a_project_file_without_a_worker_names_no_run(reader_units):
    # Arrange
    expected = {ROOT_UNIT}
    # Act
    names = set(reader_units)
    # Assert
    assert names == expected


# --- a launcher invoked BY a project script stays part of that run ----------


@pytest.fixture(scope="module")
def pipeline_units(tmp_path_factory):
    def setup(proj, tools):
        (proj / "scripts" / "pipeline.py").write_text(
            textwrap.dedent(f"""
            import subprocess, sys
            subprocess.run([sys.executable, "-m", "launcher", "jobs/job.json"],
                           check=True, env={{"PYTHONPATH": {str(tools)!r}}})
            """)
        )

    return _traced(tmp_path_factory, "pipeline", setup, [PY, "scripts/pipeline.py"])


def test_launcher_inside_a_project_run_stays_part_of_that_run(pipeline_units):
    # Arrange: the document is the pipeline's input, not a run of its own
    expected = {
        "scripts/pipeline.py": WORKER_ITEMS
        | {("scripts/pipeline.py", "script"), ("jobs/job.json", "input")}
    }
    # Act
    units = dict(pipeline_units)
    # Assert
    assert units == expected


# --- `-m` and `-c` -----------------------------------------------------------


@pytest.fixture(scope="module")
def module_units(tmp_path_factory):
    def setup(proj, _tools):
        (proj / "scripts" / "__init__.py").write_text("")
        (proj / "scripts" / "mod.py").write_text("open('data/x.csv').read()\n")

    return _traced(tmp_path_factory, "module", setup, [PY, "-m", "scripts.mod"])


def test_project_module_run_with_dash_m_is_its_own_run(module_units):
    # Arrange: the package __init__ it imports is project code it read
    expected = {
        "scripts/mod.py": {
            ("scripts/mod.py", "script"),
            ("scripts/__init__.py", "input"),
            ("data/x.csv", "input"),
        }
    }
    # Act
    units = dict(module_units)
    # Assert
    assert units == expected


def test_dash_c_with_a_project_operand_names_no_run(tmp_path_factory):
    # Arrange
    argv = [PY, "-c", "import sys; open(sys.argv[1]).read()", "data/x.csv"]
    # Act
    units = _traced(tmp_path_factory, "dashc", lambda *_: None, argv)
    # Assert
    assert set(units) == {ROOT_UNIT}


# --- `#!python` console scripts (papermill, jupyter-nbconvert) --------------


def test_shebang_console_script_takes_its_operands(tmp_path):
    # Arrange
    exe = tmp_path / "tool"
    exe.write_text("#!/usr/bin/env python3\nprint(1)\n")
    # Act
    ln = launch(str(exe), ["tool", "nb.ipynb"], "/w")
    # Assert
    assert ln.operands == ("/w/nb.ipynb",)


def test_binary_takes_no_operands(tmp_path):
    # Arrange
    exe = tmp_path / "binary"
    exe.write_bytes(b"\x7fELF")
    # Act
    ln = launch(str(exe), ["binary", "nb.ipynb"], "/w")
    # Assert
    assert ln.operands == ()


# --- a real Jupyter kernel ----------------------------------------------------


@pytest.fixture(scope="module")
def notebook_units(tmp_path_factory):
    if not all(importlib.util.find_spec(m) for m in ("nbconvert", "ipykernel")):
        pytest.skip("nbconvert/ipykernel not installed")

    def setup(proj, _tools):
        nb = json.dumps(NOTEBOOK)  # stx-allow: STX-IO006
        (proj / "notebooks" / "plain.ipynb").write_text(nb)

    # the cell runs in the kernel, a CHILD process (`python -m
    # ipykernel_launcher`) with no program of its own
    argv = [PY, "-m", "nbconvert", "--to", "notebook", "--execute", "--stdout", "notebooks/plain.ipynb"]  # fmt: skip
    return _traced(tmp_path_factory, "notebook", setup, argv)


def test_jupyter_kernel_reads_belong_to_the_notebook_run(notebook_units):
    # Arrange
    nb = "notebooks/plain.ipynb"
    # Act
    items = notebook_units[nb]
    # Assert
    assert items >= WORKER_ITEMS | {(nb, "script")}


def test_jupyter_kernel_leaves_no_project_access_outside_a_run(notebook_units):
    # Arrange
    units = notebook_units
    # Act
    names = set(units)
    # Assert
    assert ROOT_UNIT not in names
