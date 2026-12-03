"""E1 truth set for reads OUTSIDE the project root (clew's external inputs).

The rule set in ``scripts/_capture_recall/_external.py`` re-implements the
external-input boundary scitex-clew documents (skill 16_unconscious-capture);
these tests pin each rule, then check a real traced process end to end.
Real files and a real strace; nothing is mocked.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._capture_recall import compare, parse_strace_detailed, trace_run
from scripts._capture_recall._external import (
    ExternalPolicy,
    external_exclusion,
    interpreter_prefix,
    package_dir,
)

ROOT = "/work/project"
SYS_PY = "/usr/bin/python3"


def _policy(**env) -> ExternalPolicy:
    base = {"SCITEX_DIR": "/home/u/.scitex", "TMPDIR": "/scratch/tmp"}
    return ExternalPolicy.from_env(
        {**base, **env},
        interpreter_prefixes=["/home/u/venvs/agent"],
        package_dirs=["/home/u/src/mypkg/src/mypkg"],
    )


# ---------------------------------------------------------------------------
# Rule by rule (paths that do not exist: only the path rules decide)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/home/u/shared/table.csv",  # a shared dataset
        "/data/raw/rec_01.edf",
        "/scratch/lab/run3/features.npy",
        "/work/sibling-project/results/out.csv",  # a sibling project's output
        "/mnt/nas/cohort/subj.json",
    ],
)
def test_external_data_read_is_a_truth_item(path):
    # Arrange
    pol = _policy()
    # Act
    why = external_exclusion(path, ROOT, pol)
    # Assert
    assert why is None


@pytest.mark.parametrize(
    "path, reason",
    [
        ("/home/u/venvs/agent/lib/python3.12/x.txt", "external-interpreter:"),
        (
            "/home/u/lib/site-packages/pkg/data.json",
            "external-package-tree:site-packages",
        ),
        ("/srv/py/dist-packages/pkg/data.json", "external-package-tree:dist-packages"),
        (
            "/home/u/src/other/__pycache__/m.cpython-312.pyc",
            "external-package-tree:__pycache__",
        ),
        ("/home/u/src/other/helper.py", "external-python-code"),
        ("/home/u/src/other/helper.pyc", "external-python-code"),
        ("/home/u/src/mypkg/src/mypkg/data/table.csv", "external-imported-package:"),
        ("/proc/self/status", "external-system:/proc"),
        ("/sys/devices/x", "external-system:/sys"),
        ("/dev/urandom", "external-non-regular"),
        ("/etc/no-such-config", "external-system:/etc"),
        ("/usr/share/no-such-zone", "external-system:/usr"),
        ("/lib/no-such-lib.so", "external-system:/lib*"),
        ("/lib64/no-such-ld.so", "external-system:/lib*"),
        ("/bin/no-such-data", "external-system:/bin"),
        ("/sbin/no-such", "external-system:/sbin"),
        ("/boot/no-such", "external-system:/boot"),
        ("/run/no-such", "external-system:/run"),
        ("/var/no-such", "external-system:/var"),
        ("/snap/no-such", "external-system:/snap"),
        ("/nix/store/no-such", "external-system:/nix"),
        ("/opt/venv-agent/no-such.json", "external-system:/opt"),
        ("/Library/no-such", "external-system:/Library"),
        ("/tmp/no-such-scratch.csv", "external-temp-dir:/tmp"),
        ("/scratch/tmp/run.csv", "external-temp-dir:/scratch/tmp"),
        ("/home/u/.scitex/clew/x.json", "external-scitex-dir:"),
        ("/home/u/.cache/huggingface/model.bin", "external-hidden-path"),
        ("/home/u/.config/app.toml", "external-hidden-path"),
    ],
)
def test_documented_exclusion_applies_with_its_reason(path, reason):
    # Arrange
    pol = _policy()
    # Act
    why = external_exclusion(path, ROOT, pol)
    # Assert
    assert why is not None and why.startswith(reason), why


def test_dot_dir_on_the_project_path_is_not_hidden():
    # Arrange: the project itself lives under a dot-dir (e.g. a worktree)
    root = "/home/u/.worktrees/proj"
    # Act
    why = external_exclusion("/home/u/.worktrees/data.csv", root, _policy())
    # Assert
    assert why is None


def test_dot_dir_off_the_project_path_is_hidden():
    # Arrange
    root = "/home/u/.worktrees/proj"
    # Act
    why = external_exclusion("/home/u/.worktrees/other/.cache/x.bin", root, _policy())
    # Assert
    assert why == "external-hidden-path"


@pytest.mark.parametrize(
    "path",
    ["/opt/lab-data/x.csv", os.path.expanduser("~/.cache/huggingface/m.bin")],
)
def test_include_lifts_builtin_exclusions_with_tilde_expansion(path):
    # Arrange
    pol = _policy(SCITEX_CLEW_EXTERNAL_INCLUDE="/opt/lab-data:~/.cache/huggingface")
    # Act
    why = external_exclusion(path, ROOT, pol)
    # Assert
    assert why is None


def test_include_leaves_paths_outside_it_excluded():
    # Arrange
    pol = _policy(SCITEX_CLEW_EXTERNAL_INCLUDE="/opt/lab-data")
    # Act
    why = external_exclusion("/opt/other/x.csv", ROOT, pol)
    # Assert
    assert why == "external-system:/opt"


def test_exclude_wins_over_include():
    # Arrange
    pol = _policy(
        SCITEX_CLEW_EXTERNAL_INCLUDE="/mnt/data",
        SCITEX_CLEW_EXTERNAL_EXCLUDE="/mnt/data/junk",
    )
    # Act
    why = external_exclusion("/mnt/data/junk/a.csv", ROOT, pol)
    # Assert
    assert why == "external-exclude:/mnt/data/junk"


@pytest.mark.parametrize("value", ["0", "false", "off"])
def test_capture_disabled_yields_no_external_truth(value):
    # Arrange
    pol = _policy(SCITEX_CLEW_EXTERNAL_CAPTURE=value)
    # Act
    why = external_exclusion("/data/raw/a.csv", ROOT, pol)
    # Assert
    assert why == "external-capture-disabled"


@pytest.mark.parametrize("make", [os.mkfifo, os.mkdir], ids=["fifo", "dir"])
def test_included_non_regular_file_is_still_excluded(tmp_path, make):
    # Arrange
    target = tmp_path / "node"
    make(target)
    pol = _policy(SCITEX_CLEW_EXTERNAL_INCLUDE=str(tmp_path))
    # Act
    why = external_exclusion(str(target), ROOT, pol)
    # Assert
    assert why == "external-non-regular"


@pytest.mark.parametrize(
    "exe, prefix",
    [
        ("/opt/venv-agent/bin/python", "/opt/venv-agent"),
        ("/usr/bin/python3.12", "/usr"),
        ("/home/u/venvs/agent/bin/pypy3", "/home/u/venvs/agent"),
        ("/usr/bin/bash", None),
    ],
)
def test_interpreter_prefix_of_executed_binary(exe, prefix):
    # Arrange
    pol_exe = exe
    # Act
    got = interpreter_prefix(pol_exe)
    # Assert
    assert got == prefix


@pytest.mark.parametrize(
    "path, pkg",
    [
        ("/src/mypkg/__init__.py", "/src/mypkg"),
        ("/src/mypkg/__pycache__/__init__.cpython-312.pyc", "/src/mypkg"),
        ("/src/mypkg/core.py", None),
        ("/data/__init__.csv", None),
    ],
)
def test_package_dir_from_init_read(path, pkg):
    # Arrange
    read = path
    # Act
    got = package_dir(read)
    # Assert
    assert got == pkg


# ---------------------------------------------------------------------------
# Scope split in the comparison
# ---------------------------------------------------------------------------


@pytest.fixture()
def scoped_report():
    truth = {"s.py": {("/work/project/a.csv", "input"), ("/data/b.csv", "input")}}
    rec = {"s.py": {("/work/project/a.csv", "input"), ("/data/c.csv", "input")}}
    return compare(truth, rec, project_root=ROOT)


def test_compare_reports_project_scope_separately(scoped_report):
    # Arrange
    m = scoped_report["by_scope"]["project"]
    # Act
    got = (m["tp"], m["fn"], m["fp"])
    # Assert
    assert got == (1, 0, 0)


def test_compare_reports_external_scope_separately(scoped_report):
    # Arrange
    m = scoped_report["by_scope"]["external"]
    # Act
    got = (m["tp"], m["fn"], m["fp"], m["recall"], m["precision"])
    # Assert
    assert got == (0, 1, 1, 0.0, 0.0)


# ---------------------------------------------------------------------------
# End to end: a real traced process reading inside and outside the root
# ---------------------------------------------------------------------------

PROBE = r"""
import sys
sys.path.insert(0, sys.argv[1])
import extpkg                                    # an imported package outside
open(extpkg.DATA).read()                         # its package data
open(sys.argv[2]).read()                         # external data file
open(sys.argv[3]).read()                         # hidden dot-path file
open("/etc/hostname").read()                     # system tree
open(sys.argv[4], "w").write("x")                # write outside: not an output
open(sys.argv[4]).read()                         # ... and its read-back
open("data/in.txt").read()                       # in-project input
"""


@pytest.fixture(scope="module")
def external_trace(tmp_path_factory):
    if shutil.which("strace") is None:
        pytest.skip("strace not installed")
    base = tmp_path_factory.mktemp("ext").resolve()
    proj, ext = base / "proj", base / "outside"
    (proj / "data").mkdir(parents=True)
    (proj / "data" / "in.txt").write_text("in")
    (proj / "probe.py").write_text(PROBE)
    pkg = ext / "lib" / "extpkg"
    (pkg / "data").mkdir(parents=True)
    (pkg / "__init__.py").write_text(
        "import os\nDATA = os.path.join(os.path.dirname(__file__), 'data', 'x.json')\n"
    )
    (pkg / "data" / "x.json").write_text("{}")
    (ext / "shared").mkdir()
    (ext / "shared" / "table.csv").write_text("n\n1\n")
    (ext / ".cache").mkdir()
    (ext / ".cache" / "blob.bin").write_text("b")
    argv = [SYS_PY, "probe.py", str(ext / "lib"), str(ext / "shared" / "table.csv"),
            str(ext / ".cache" / "blob.bin"), str(ext / "shared" / "written.txt")]  # fmt: skip
    log = trace_run(argv, proj, base / "ext.strace")
    # pytest's tmp dir lies under the temp dir, which the boundary excludes;
    # INCLUDE (the documented override) lifts that for `outside/shared` only
    env = {"SCITEX_CLEW_EXTERNAL_INCLUDE": str(ext / "shared")}
    units, excluded = parse_strace_detailed(log, proj, environ=env)
    unit = str(proj / "probe.py")
    why = {p: r for (u, p, _), r in excluded.items() if u == unit}
    return proj, ext, units[unit], why


def test_trace_truth_inputs_are_external_data_and_project_input(external_trace):
    # Arrange
    proj, ext, items, _ = external_trace
    # Act
    inputs = {p for p, r in items if r == "input"}
    # Assert
    assert inputs == {str(ext / "shared" / "table.csv"), str(proj / "data" / "in.txt")}


def test_trace_write_outside_root_is_not_an_output(external_trace):
    # Arrange
    _, ext, _, why = external_trace
    # Act
    reason = why.get(str(ext / "shared" / "written.txt"))
    # Assert
    assert reason == "outside-project-output"


def test_trace_imported_package_code_is_excluded(external_trace):
    # Arrange
    _, ext, _, why = external_trace
    # Act
    reason = why.get(str(ext / "lib" / "extpkg" / "__init__.py"), "")
    # Assert
    assert reason.startswith("external-")


def test_trace_system_file_is_excluded(external_trace):
    # Arrange
    _, _, _, why = external_trace
    # Act
    reasons = {r for p, r in why.items() if p.startswith("/usr/") or p.startswith("/etc/")}  # fmt: skip
    # Assert
    assert reasons and all(r.startswith("external-system:") for r in reasons)
