"""Tests for scripts/_capture_recall (E1 capture-recall instrument).

Everything is real: real strace, real files, the develop SciTeX stack, and a
private PostgreSQL database. Nothing is mocked; the tests assert what the
instrument *measures* about Clew, including Clew's known misses.

Run (interpreter must have pytest; the toy steps use E1_TOY_PYTHON):

    createdb -h /run/user/1000/stxpg -p 55999 -U ywatanabe e1_instrument_test
    <venv>/bin/python -m pytest tests/scripts/test_capture_recall.py

Environment:
    E1_TOY_PYTHON  interpreter with the develop SciTeX stack (default: the
                   current interpreter)
    E1_TEST_DSN    private store DSN (default: e1_instrument_test on 55999)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from scripts._shared._subenv import child_env

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._capture_recall import (
    compare,
    parse_strace,
    parse_strace_detailed,
    trace_run,
)

TOY_PY = os.environ.get("E1_TOY_PYTHON", sys.executable)
DSN = os.environ.get(
    "E1_TEST_DSN",
    "postgresql:///e1_instrument_test?host=/run/user/1000/stxpg&port=55999&user=ywatanabe",
)
SYS_PY = "/usr/bin/python3"


def skip_unless_store_reachable() -> None:
    """Skip (never fail, never pass) when the private store is unreachable.

    The toy runs record into Clew's PostgreSQL store at ``DSN``. Without it
    Clew records nothing and every recall row reads MISSED — a property of
    the host (CI has no private database), not of the instrument. A real
    connection attempt decides; the reason names the DSN's host only.
    """
    import psycopg

    try:
        psycopg.connect(DSN, connect_timeout=3).close()
    except psycopg.OperationalError as exc:
        host = psycopg.conninfo.conninfo_to_dict(DSN).get("host", "?")
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
        pytest.skip(
            f"private Clew store unreachable (E1_TEST_DSN host={host}): {first}"
        )


pytestmark = pytest.mark.skipif(
    shutil.which("strace") is None, reason="strace not installed"
)


def _load_json(path: Path):
    # plain read: the tests must not record into the store under test
    return json.loads(path.read_text())  # stx-allow: STX-IO006


# ---------------------------------------------------------------------------
# Parser rules, each exercised by a real traced process
# ---------------------------------------------------------------------------

PROBE = r"""
import os, subprocess, sys
here = os.getcwd()
open("data/in.txt").read()                       # plain input
tmp = "out/result.json.tmp"                      # atomic write: tmp + rename
with open(tmp, "w") as fh:
    fh.write("{}")
os.rename(tmp, "out/result.json")
open("out/result.json").read()                   # read-back of own output
os.chdir("data")                                 # relative path after chdir
open("sub.txt").read()
os.chdir(here)
open('data/we"ird é.txt').read()                 # quote + non-ASCII escapes
with open("out/scratch.bin", "w") as fh:         # temp file, then deleted
    fh.write("x")
os.unlink("out/scratch.bin")
subprocess.run([sys.executable, "-c",            # child process writes
                "open('out/child.txt','w').write('c')"], check=True)
"""


@pytest.fixture(scope="module")
def probe_project(tmp_path_factory):
    base = tmp_path_factory.mktemp("probe")
    proj = base / "proj"
    (proj / "data").mkdir(parents=True)
    (proj / "out").mkdir()
    (proj / "data" / "in.txt").write_text("in")
    (proj / "data" / "sub.txt").write_text("sub")
    (proj / "data" / 'we"ird é.txt').write_text("w")
    (proj / "probe.py").write_text(PROBE)
    log = trace_run([SYS_PY, "probe.py"], proj, base / "probe.strace")
    return proj.resolve(), log


def test_trace_run_writes_nonempty_log(probe_project):
    # Arrange
    _, log = probe_project
    # Act
    size = Path(log).stat().st_size
    # Assert
    assert size > 0


def test_parse_yields_one_unit_per_project_script(probe_project):
    # Arrange
    proj, log = probe_project
    # Act
    units = parse_strace(log, proj)
    # Assert
    assert set(units) == {str(proj / "probe.py")}


def test_parse_applies_all_role_rules(probe_project):
    # Arrange
    proj, log = probe_project
    script = str(proj / "probe.py")
    expected = {
        (script, "script"),
        (str(proj / "data/in.txt"), "input"),
        (str(proj / "data/sub.txt"), "input"),  # resolved against chdir'd cwd
        (str(proj / 'data/we"ird é.txt'), "input"),  # escapes decoded
        (str(proj / "out/result.json"), "output"),  # tmp->final; no read-back input
        (str(proj / "out/child.txt"), "output"),  # -f child attributed to unit
    }
    # Act
    items = parse_strace(log, proj)[script]
    # Assert
    assert items == expected


def test_parse_does_not_take_a_clustered_shell_command_as_a_unit(tmp_path):
    # Arrange: agent shells call `bash -lic "<cmd>"`; `-xc` is the same
    # clustered form without reading login/interactive startup files
    proj = tmp_path / "proj"
    (proj / "data").mkdir(parents=True)
    (proj / "data" / "in.txt").write_text("in")
    (proj / "s.py").write_text("open('data/in.txt').read()\n")
    cmd = f"cd '{proj}' && {SYS_PY} s.py"
    log = trace_run(
        ["bash", "-xc", cmd],
        proj,
        tmp_path / "s.strace",
        stderr=subprocess.DEVNULL,
    )
    # Act
    units = parse_strace(log, proj.resolve())
    # Assert: only the script is a unit, never the command string
    assert set(units) == {str(proj.resolve() / "s.py")}


def test_parse_reports_out_of_project_exclusions_with_the_external_rule(probe_project):
    # Arrange: the interpreter's own startup reads (/usr/lib/python3*) lie
    # outside the root; since clew records external inputs, an outside read
    # is excluded only by a rule of the documented external boundary
    proj, log = probe_project
    # Act
    _, excluded = parse_strace_detailed(log, proj)
    # Assert
    assert any(r.startswith("external-system:/usr") for r in excluded.values())


@pytest.fixture()
def toy_comparison():
    truth = {"s.py": {("a", "input"), ("b", "input"), ("c", "output")}}
    rec = {"s.py": {("a", "input"), ("c", "input"), ("d", "output")}}
    return compare(truth, rec)


def test_compare_counts_tp_fn_fp(toy_comparison):
    # Arrange
    rep = toy_comparison
    # Act
    counts = (rep["tp"], rep["fn"], rep["fp"], rep["recall"], rep["precision"])
    # Assert
    assert counts == (1, 2, 2, pytest.approx(1 / 3), pytest.approx(1 / 3))


@pytest.mark.parametrize(
    "path,role,status,reason_part",
    [
        ("b", "input", "MISSED", "no Clew record"),
        ("c", "output", "MISSED", "role input, not output"),
        ("c", "input", "EXTRA", "as output, not input"),
        ("d", "output", "EXTRA", "no OS access"),
    ],
)
def test_compare_gives_status_and_reason(
    toy_comparison, path, role, status, reason_part
):
    # Arrange
    rows = {(r["path"], r["role"]): r for r in toy_comparison["items"]}
    # Act
    row = rows[(path, role)]
    # Assert
    assert row["status"] == status and reason_part in row["reason"], row


def test_compare_report_is_json_serialisable(toy_comparison):
    # Arrange
    rep = toy_comparison
    # Act
    text = json.dumps(rep)  # stx-allow: STX-IO006
    # Assert
    assert text.startswith("{")


# ---------------------------------------------------------------------------
# End to end: a 2-step SciTeX toy, measured through the CLI
# ---------------------------------------------------------------------------

STEP1 = """
import scitex as stx


@stx.session
def main(CONFIG=stx.session.INJECTED, logger=stx.session.INJECTED):
    df = stx.io.load("./data/raw.csv")
    with open("./data/notes.txt") as fh:  # raw open(): bypasses stx.io
        logger.info(fh.read().strip())
    clean = df[df["score"] >= CONFIG.PARAMS.THRESHOLD]
    stx.io.save(clean, "./data/clean.csv", symlink_from_cwd=True)
    return 0


if __name__ == "__main__":
    main()
"""

STEP2 = """
import scitex as stx


@stx.session
def main(CONFIG=stx.session.INJECTED, logger=stx.session.INJECTED):
    clean = stx.io.load("./data/clean.csv")
    result = {"n": len(clean), "mean_score": round(float(clean["score"].mean()), 3)}
    stx.io.save(result, "./data/result.json", symlink_from_cwd=True)
    return 0


if __name__ == "__main__":
    main()
"""

S1, S2 = "scripts/step1.py", "scripts/step2.py"
CLEAN = "scripts/step1_out/data/clean.csv"  # realpath behind the cwd symlink
RESULT = "scripts/step2_out/data/result.json"


@pytest.fixture(scope="module")
def toy_report(tmp_path_factory):
    assert "55432" not in DSN and "fleet-store-host" not in DSN, "fleet store refused"
    skip_unless_store_reachable()
    base = tmp_path_factory.mktemp("e1toy")
    proj = base / "toy"
    for d in ("config", "data", "scripts"):
        (proj / d).mkdir(parents=True)
    (proj / "config" / "PARAMS.yaml").write_text("THRESHOLD: 0.5\n")
    (proj / "data" / "raw.csv").write_text(
        "id,score\n" + "".join(f"{i},{(i * 37 % 100) / 100}\n" for i in range(20))
    )
    (proj / "data" / "notes.txt").write_text("cleaning notes\n")
    (proj / "scripts" / "step1.py").write_text(textwrap.dedent(STEP1))
    (proj / "scripts" / "step2.py").write_text(textwrap.dedent(STEP2))

    env = child_env("XDG_CACHE_HOME", "MPLCONFIGDIR", extra={"SCITEX_STORE_DSN": DSN})
    out = base / "report.json"
    res = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts._capture_recall",
            "--project",
            str(proj),
            "--cmd",
            f"{TOY_PY} scripts/step1.py",
            "--cmd",
            f"{TOY_PY} scripts/step2.py",
            "--out",
            str(out),
            "--dsn",
            DSN,
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert res.returncode == 0, res.stderr[-4_000:]
    return proj.resolve(), out, _load_json(out), res


def _row(report, unit, path, role):
    for r in report["items"]:
        if (r["unit"], r["path"], r["role"]) == (unit, path, role):
            return r
    return None


def test_cli_prints_exactly_the_markdown_it_writes(toy_report):
    # Arrange
    _, out, _, res = toy_report
    # Act
    md = out.with_suffix(".md").read_text()
    # Assert
    assert md == res.stdout and md.startswith("recall = ")


def test_cli_finds_both_new_clew_sessions(toy_report):
    # Arrange
    _, _, report, _ = toy_report
    # Act
    sessions = report["meta"]["clew_sessions"]
    # Assert
    assert len(sessions) == 2


@pytest.mark.parametrize(
    "unit,path,role",
    [
        (S1, "data/raw.csv", "input"),
        (S1, CLEAN, "output"),
        (S1, S1, "script"),
        (S2, CLEAN, "input"),
        (S2, RESULT, "output"),
        (S2, S2, "script"),
        # session config load: recorded by the audit-hook capture (clew >= 0.23)
        (S1, "config/PARAMS.yaml", "input"),
        (S2, "config/PARAMS.yaml", "input"),
        # raw open() of an in-project file: recorded by the audit-hook capture
        # once the (non-VCS) toy's root is the project, not scripts/
        # (scitex-session >= 0.3.7, session#71); a known miss before
        (S1, "data/notes.txt", "input"),
    ],
)
def test_toy_stx_io_accesses_are_recorded(toy_report, unit, path, role):
    # Arrange
    _, _, report, _ = toy_report
    # Act
    row = _row(report, unit, path, role)
    # Assert
    assert row is not None and row["status"] == "RECORDED", row


def test_toy_truth_has_no_bookkeeping_or_unexplained_items(toy_report):
    # Arrange
    _, _, report, _ = toy_report
    known = {
        (S1, "data/raw.csv"),
        (S1, CLEAN),
        (S1, S1),
        (S1, "config/PARAMS.yaml"),
        (S1, "data/notes.txt"),
        (S2, CLEAN),
        (S2, RESULT),
        (S2, S2),
        (S2, "config/PARAMS.yaml"),
    }
    # Act
    seen = {(r["unit"], r["path"]) for r in report["items"]}
    # Assert
    assert seen == known


def test_toy_own_output_is_not_an_input(toy_report):
    # Arrange
    proj, _, report, _ = toy_report
    s1 = str(proj / S1)
    # Act
    items = set()
    for lp in report["meta"]["strace_logs"]:
        items |= parse_strace(lp, proj).get(s1, set())
    # Assert
    assert (str(proj / CLEAN), "input") not in items
