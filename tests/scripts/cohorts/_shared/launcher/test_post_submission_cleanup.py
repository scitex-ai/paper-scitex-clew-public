#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/_post_submission_cleanup.sh.

stdlib unittest; subprocess-driven (no mocks per STX-NM001). Each test
class builds a tmp run dir, puts a STUB detector on PATH, sources the
helper in a child bash and invokes ``clew_post_submission_cleanup``
ONCE in ``setUp`` (the Act); each test then asserts one clause of the
contract against the resulting tree / log / exit code.

Why a stub: the oracle is now an EXTERNAL structural detector
(``scitex-storage find-recipe``, ADR-0013 as amended 2026-07-28). That
verb is not installed anywhere yet, so this suite cannot run
end-to-end. The stub is a standalone executable placed on PATH -- the
production script is never edited or monkeypatched for testability.

The stub's binary name AND verb are read out of the script's single
``_CLEW_REGENERABLE_DETECTOR`` constant (see ``_detector_const``), so an
upstream rename costs one line there and zero here; the stub actively
REJECTS a wrong verb the way the real CLI does (``Error: No such
command`` / exit 2) so a drift reports itself.

The instrument-failure classes are the load-bearing ones: a missing verb
must produce a LOUD ORACLE-UNAVAILABLE path and a non-zero return, never
a quiet run that reports ~0 inodes freed.
"""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env

REPO_ROOT = Path(__file__).resolve().parents[5]
CLEANUP = (
    REPO_ROOT
    / "scripts"
    / "cohorts"
    / "_shared"
    / "launcher"
    / "_post_submission_cleanup.sh"
)

BASE_PATH = "/usr/bin:/bin"
ARMED = {"CLEW_POSTRUN_CLEANUP_ARMED": "1"}
HELP_MARK = "<help>"

# ---------------------------------------------------------------------
# The stub detector -- a miniature of scitex_storage._regenerable, kept
# deliberately structural (markers + recipes), never name-based.
#
# Stub controls (test-only env):
#   STUB_EXPECT_VERB     the verb it answers to; anything else -> exit 2
#                        with the real CLI's "No such command" wording
#   STUB_MIDSWEEP_EXIT   exit code for PER-DIRECTORY calls only, so a
#                        healthy --help can be followed by a broken probe
# ---------------------------------------------------------------------
_STUB_SRC = r"""#!/usr/bin/python3
import json, os, sys

ENVIRONMENT_MARKERS = {
    "pyvenv.cfg": "python-venv",
    "conda-meta": "conda",
    "renv/library": "r-renv",
    "node_modules/.package-lock.json": "node",
}
SPEC_FILES = {
    "python-venv": ("requirements.txt", "pyproject.toml", "uv.lock"),
    "python-target": ("requirements.txt", "pyproject.toml", "uv.lock"),
    "conda": ("environment.yml", "environment.yaml", "conda-lock.yml"),
    "r-renv": ("renv.lock", "DESCRIPTION"),
    "node": ("package.json",),
}
HELP_MARK = "<help>"


def log(entry):
    with open(os.environ["STUB_LOG"], "a") as fh:
        fh.write("%s\n" % entry)


def emit(code, **kw):
    out = {
        "path": kw.get("path"),
        "verdict": kw.get("verdict"),
        "ecosystem": kw.get("ecosystem"),
        "marker": kw.get("marker"),
        "spec_path": kw.get("spec_path"),
        "spec_provenance": kw.get("spec_provenance"),
        "reason": kw.get("reason"),
        "evidence": kw.get("evidence", ""),
    }
    sys.stdout.write(json.dumps(out))
    sys.exit(code)


argv = sys.argv[1:]
expect = os.environ["STUB_EXPECT_VERB"]
if not argv or argv[0] != expect:
    # Mirrors the real CLI when the verb is absent. exit 2 is deliberately
    # unused by the contract, so it can never impersonate could-not-look.
    sys.stderr.write("Error: No such command %r.\n" % (argv[0] if argv else ""))
    sys.exit(2)
argv = argv[1:]

if "--help" in argv:
    # The POSITIVE CONTROL. A live instrument answers this with exit 0.
    log(HELP_MARK)
    sys.stdout.write("Usage: scitex-storage %s [OPTIONS] PATH\n" % expect)
    sys.exit(0)

path, stop_at, specs = None, None, []
i = 0
while i < len(argv):
    a = argv[i]
    if a == "--stop-at":
        stop_at = argv[i + 1]
        i += 2
    elif a == "--spec":
        specs.append(argv[i + 1])
        i += 2
    elif a == "--json":
        i += 1
    elif path is None:
        path = a
        i += 1
    else:
        sys.stderr.write("stub: unexpected arg %r\n" % a)
        sys.exit(2)

log(path)

midsweep = os.environ.get("STUB_MIDSWEEP_EXIT")
if midsweep:
    sys.stderr.write("stub: simulated instrument failure\n")
    sys.exit(int(midsweep))

if not os.path.exists(path):
    emit(11, path=path, verdict="could-not-look", reason="absent",
         evidence="path does not exist")
if not os.path.isdir(path):
    emit(11, path=path, verdict="could-not-look", reason="not-a-directory",
         evidence="path is not a directory")
if not os.access(path, os.R_OK | os.X_OK):
    emit(11, path=path, verdict="could-not-look", reason="unreadable",
         evidence="path is not readable")

# --- cache classes (verdict "cache", also exit 0) --------------------
if os.path.exists(os.path.join(path, "CACHEDIR.TAG")):
    emit(0, path=path, verdict="cache", ecosystem="cachedir-tag",
         marker="CACHEDIR.TAG",
         evidence="the tool that wrote CACHEDIR.TAG declared this disposable")
entries = sorted(os.listdir(path))
if entries == ["pkgs"] and os.path.isdir(os.path.join(path, "pkgs")):
    emit(0, path=path, verdict="cache", ecosystem="conda-pkgs", marker="pkgs",
         evidence="conda package CACHE (only pkgs/), not an environment")

# --- environment detection ------------------------------------------
ecosystem = marker = None
for mk, eco in ENVIRONMENT_MARKERS.items():
    if os.path.exists(os.path.join(path, mk)):
        ecosystem, marker = eco, mk
        break
if ecosystem is None and any(e.endswith(".dist-info") for e in entries):
    ecosystem, marker = "python-target", "*.dist-info"
if ecosystem is None:
    emit(10, path=path, verdict="not-regenerable", reason=None,
         evidence="no environment marker found; nothing here says how to "
                  "rebuild this tree, so it is the only copy")

# --- recipe search: DISCOVERED beats SUPPLIED ------------------------
discovered = None
cur = os.path.abspath(path)
stop = os.path.abspath(stop_at) if stop_at else None
while True:
    for cand in SPEC_FILES.get(ecosystem, ()):
        p = os.path.join(cur, cand)
        if os.path.isfile(p):
            discovered = p
            break
    if discovered or (stop and cur == stop):
        break
    parent = os.path.dirname(cur)
    if parent == cur:
        break
    cur = parent

if discovered:
    emit(0, path=path, verdict="regenerable", ecosystem=ecosystem,
         marker=marker, spec_path=discovered, spec_provenance="discovered",
         evidence="%s environment (marker %s) rebuildable from DISCOVERED "
                  "%s" % (ecosystem, marker, discovered))

usable = [s for s in specs if os.path.isfile(s)]
if usable:
    emit(0, path=path, verdict="regenerable", ecosystem=ecosystem,
         marker=marker, spec_path=usable[0], spec_provenance="supplied",
         evidence="%s environment (marker %s) rebuildable from SUPPLIED %s "
                  "(verified to exist)" % (ecosystem, marker, usable[0]))

if specs:
    emit(10, path=path, verdict="not-regenerable", ecosystem=ecosystem,
         marker=marker, reason=None,
         evidence="SUPPLIED spec(s) %s do NOT exist; naming a recipe does "
                  "not make one; refusing" % ",".join(specs))
emit(10, path=path, verdict="not-regenerable", ecosystem=ecosystem,
     marker=marker, reason=None,
     evidence="%s environment (marker %s) but NO rebuild spec found"
              % (ecosystem, marker))
"""


def _detector_const() -> list[str]:
    """Read the script's SSoT constant: ``[binary, verb]``."""
    script = (
        f'source "{CLEANUP}"\nprintf "%s\\n" "${{_CLEW_REGENERABLE_DETECTOR[@]}}"\n'
    )
    out = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, check=True, env=child_env()
    )
    return out.stdout.split()


DETECTOR = _detector_const()


class _Stub:
    """A stub detector executable on a private PATH dir."""

    def __init__(self, root: Path):
        self.bin = root / "bin"
        self.bin.mkdir()
        self.log = root / "stub-calls.log"
        self.log.write_text("")
        exe = self.bin / DETECTOR[0]
        exe.write_text(_STUB_SRC)
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    def env(self, *, with_stub: bool, extra: dict) -> dict:
        env = {
            "PATH": f"{self.bin}:{BASE_PATH}" if with_stub else BASE_PATH,
            "STUB_LOG": str(self.log),
            "STUB_EXPECT_VERB": DETECTOR[1],
        }
        env.update(extra)
        return env

    def _calls(self) -> list[str]:
        return [ln for ln in self.log.read_text().splitlines() if ln]

    def probed(self) -> list[str]:
        """Directories the detector was asked about."""
        return [c for c in self._calls() if c != HELP_MARK]

    def help_probes(self) -> int:
        """How many times the positive control ran."""
        return sum(1 for c in self._calls() if c == HELP_MARK)


def _build_rundir(root: Path, *, accepted: bool = True) -> Path:
    """A run dir carrying every class the sweep must reason about."""
    rd = root / "capsule-045"

    # regenerable: python venv, recipe DISCOVERABLE inside the tree
    (rd / "venv" / "lib").mkdir(parents=True)
    (rd / "venv" / "pyvenv.cfg").write_text("home = /usr\n")
    (rd / "venv" / "requirements.txt").write_text("numpy\n")
    (rd / "venv" / "lib" / "x.py").write_text("x\n")

    # regenerable: R renv sandbox (the class the NAME-LIST missed)
    (rd / "rsandbox" / "renv" / "library").mkdir(parents=True)
    (rd / "rsandbox" / "renv.lock").write_text("{}\n")
    (rd / "rsandbox" / "renv" / "library" / "pkg").write_text("r\n")

    # cache: conda pkgs cache (the other class the NAME-LIST missed)
    (rd / "mamba" / "pkgs").mkdir(parents=True)
    (rd / "mamba" / "pkgs" / "blob").write_text("tarball\n")

    # regenerable: pip install --target FLAT tree
    (rd / "pylibs" / "numpy-1.0.dist-info").mkdir(parents=True)
    (rd / "pylibs" / "requirements.txt").write_text("numpy\n")

    # NOT regenerable: solver scratch (no marker, no recipe)
    (rd / "scratch").mkdir(parents=True)
    (rd / "scratch" / "tmp.bin").write_text("scratch\n")

    # keep-me: results, records, ledger
    (rd / "submission").mkdir(parents=True)
    (rd / "submission" / "submission.json").write_text("[]\n")
    if accepted:
        (rd / "submission" / ".accepted").write_text("ok\n")
    (rd / "sessions" / "s1").mkdir(parents=True)
    (rd / "sessions" / "s1" / "transcript.jsonl").write_text("{}\n")
    (rd / ".scitex" / "clew" / "runtime").mkdir(parents=True)
    (rd / ".scitex" / "clew" / "runtime" / "db.sqlite").write_text("db\n")
    (rd / "data" / "results").mkdir(parents=True)
    (rd / "data" / "results" / "metrics.json").write_text("{}\n")
    (rd / "config").mkdir(parents=True)
    (rd / "config" / "run.yaml").write_text("{}\n")
    (rd / "scripts").mkdir(parents=True)
    (rd / "scripts" / "solve.py").write_text("pass\n")
    (rd / "src" / "capsules").mkdir(parents=True)
    (rd / "src" / "capsules" / "capsule-045.tar.gz").write_text("archive\n")
    return rd


def _build_specless_conda_rundir(root: Path) -> Path:
    """A landed run whose conda env has a marker but NO in-tree recipe."""
    rd = root / "capsule-046"
    (rd / "submission").mkdir(parents=True)
    (rd / "submission" / ".accepted").write_text("ok\n")
    (rd / "mmroot" / "conda-meta").mkdir(parents=True)
    (rd / "mmroot" / "conda-meta" / "history").write_text("h\n")
    return rd


def _build_nothing_reclaimable_rundir(root: Path) -> Path:
    """A landed run whose only candidate has no recipe at all."""
    rd = root / "capsule-047"
    (rd / "submission").mkdir(parents=True)
    (rd / "submission" / ".accepted").write_text("ok\n")
    (rd / "scratch").mkdir(parents=True)
    (rd / "scratch" / "tmp.bin").write_text("scratch\n")
    return rd


def _run_cleanup(rundir: Path, env: dict, args: str) -> subprocess.CompletedProcess:
    script = (
        "set -euo pipefail\n"
        f'source "{CLEANUP}"\n'
        f'clew_post_submission_cleanup "{rundir}"{args}\n'
    )
    return subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, env=env
    )


class _Scenario(unittest.TestCase):
    """One cleanup invocation per test, configured by class attributes."""

    armed = True
    with_stub = True
    extra_env: dict = {}
    call_args = ""

    def build(self, root: Path) -> Path:
        return _build_rundir(root)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stub = _Stub(self.root)
        self.rd = self.build(self.root)
        env_extra = dict(ARMED) if self.armed else {}
        env_extra.update(self.extra_env)
        env = self.stub.env(with_stub=self.with_stub, extra=env_extra)
        self.res = _run_cleanup(self.rd, env, self.call_args)

    def survived(self, name: str) -> bool:
        return (self.rd / name).exists()

    def logged(self, needle: str) -> bool:
        return needle in self.res.stderr


# ---------------------------------------------------------------------
# The oracle change itself: structural detection, armed.
# ---------------------------------------------------------------------
class ArmedRunOnLandedCapsule(_Scenario):
    def test_python_venv_is_purged(self):
        # Arrange: setUp built a landed capsule and armed the sweep
        name = "venv"
        # Act: the sweep already ran; read the tree
        alive = self.survived(name)
        # Assert
        assert not alive

    def test_r_renv_sandbox_is_purged(self):
        # Arrange: the exact class the dir-NAME list could never match
        name = "rsandbox"
        # Act
        alive = self.survived(name)
        # Assert
        assert not alive

    def test_r_renv_ecosystem_is_logged(self):
        # Arrange
        needle = "ecosystem=r-renv"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_conda_pkgs_cache_is_purged(self):
        # Arrange
        name = "mamba"
        # Act
        alive = self.survived(name)
        # Assert
        assert not alive

    def test_conda_pkgs_cache_is_logged_as_a_cache_not_an_environment(self):
        # Arrange
        needle = "ecosystem=conda-pkgs"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_cache_verdict_is_reported(self):
        # Arrange
        needle = "verdict=cache"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_pip_target_flat_tree_is_purged(self):
        # Arrange
        name = "pylibs"
        # Act
        alive = self.survived(name)
        # Assert
        assert not alive

    def test_pip_target_ecosystem_is_logged(self):
        # Arrange
        needle = "ecosystem=python-target"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_submission_is_kept(self):
        # Arrange
        keep = self.rd / "submission" / "submission.json"
        # Act
        alive = keep.exists()
        # Assert
        assert alive

    def test_sessions_are_kept(self):
        # Arrange
        keep = self.rd / "sessions" / "s1" / "transcript.jsonl"
        # Act
        alive = keep.exists()
        # Assert
        assert alive

    def test_clew_ledger_is_kept(self):
        # Arrange
        keep = self.rd / ".scitex" / "clew" / "runtime" / "db.sqlite"
        # Act
        alive = keep.exists()
        # Assert
        assert alive

    def test_data_results_are_kept(self):
        # Arrange
        keep = self.rd / "data" / "results" / "metrics.json"
        # Act
        alive = keep.exists()
        # Assert
        assert alive

    def test_config_is_kept(self):
        # Arrange
        keep = self.rd / "config" / "run.yaml"
        # Act
        alive = keep.exists()
        # Assert
        assert alive

    def test_run_scripts_are_kept(self):
        # Arrange
        keep = self.rd / "scripts" / "solve.py"
        # Act
        alive = keep.exists()
        # Assert
        assert alive

    def test_capsule_tarball_is_kept(self):
        # Arrange: delete env AND tarball and the run stops being reproducible
        keep = self.rd / "src" / "capsules" / "capsule-045.tar.gz"
        # Act
        alive = keep.exists()
        # Assert
        assert alive

    def test_never_touch_dirs_are_not_even_offered_to_the_detector(self):
        # Arrange
        forbidden = {
            "submission",
            "sessions",
            ".scitex",
            "data",
            "config",
            "scripts",
            "src",
        }
        # Act
        probed = {Path(p).name for p in self.stub.probed()}
        # Assert
        assert not (probed & forbidden), sorted(probed & forbidden)

    def test_never_touch_decision_is_logged_as_its_own_class(self):
        # Arrange
        needle = "KEPT-never-touch"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_mode_line_reports_armed(self):
        # Arrange
        needle = "mode: ARMED"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_freed_inode_delta_is_still_logged(self):
        # Arrange
        needle = "freed ~"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_summary_counts_every_outcome_class(self):
        # Arrange
        needle = (
            "DELETED=4 WOULD-DELETE=0 KEPT-not-regenerable=1 "
            "KEPT-could-not-look=0 KEPT-never-touch=7"
        )
        # Act
        found = self.logged(needle)
        # Assert
        assert found, self.res.stderr

    def test_exit_code_is_zero_on_a_healthy_run(self):
        # Arrange
        expected = 0
        # Act
        actual = self.res.returncode
        # Assert
        assert actual == expected, self.res.stderr


# ---------------------------------------------------------------------
# Positive control on the instrument: prove it works before believing it.
# ---------------------------------------------------------------------
class InstrumentPositiveControl(_Scenario):
    def test_oracle_is_probed_before_any_verdict_is_believed(self):
        # Arrange
        expected = 1
        # Act
        actual = self.stub.help_probes()
        # Assert
        assert actual == expected

    def test_live_oracle_is_logged(self):
        # Arrange
        needle = "oracle: OK"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_summary_records_the_oracle_as_available(self):
        # Arrange
        needle = "ORACLE-UNAVAILABLE=no"
        # Act
        found = self.logged(needle)
        # Assert
        assert found


class OracleBinaryAbsent(_Scenario):
    # `which scitex-storage` -> nothing. The launcher must not read the
    # resulting ~0 delta as "clean".
    with_stub = False

    def test_exit_code_is_non_zero(self):
        # Arrange
        forbidden = 0
        # Act
        actual = self.res.returncode
        # Assert
        assert actual != forbidden

    def test_oracle_unavailable_is_logged(self):
        # Arrange
        needle = "ORACLE-UNAVAILABLE"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_zero_reclamation_is_stated_explicitly(self):
        # Arrange
        needle = "ZERO reclamation was attempted"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_summary_records_the_oracle_as_unavailable(self):
        # Arrange
        needle = "ORACLE-UNAVAILABLE=yes"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_no_freed_inode_delta_is_reported(self):
        # Arrange: a cheerful "freed ~0" is exactly the false green
        needle = "freed ~"
        # Act
        found = self.logged(needle)
        # Assert
        assert not found

    def test_python_venv_survives(self):
        # Arrange
        name = "venv"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_r_renv_sandbox_survives(self):
        # Arrange
        name = "rsandbox"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive


class OracleVerbAbsent(_Scenario):
    # `scitex-storage find-recipe --help` -> "Error: No such command", exit 2.
    # exit 2 is NOT a verdict; it must not be lumped in with could-not-look.
    extra_env = {"STUB_EXPECT_VERB": "some-other-verb"}

    def test_exit_code_is_non_zero(self):
        # Arrange
        forbidden = 0
        # Act
        actual = self.res.returncode
        # Assert
        assert actual != forbidden

    def test_oracle_unavailable_is_logged(self):
        # Arrange
        needle = "ORACLE-UNAVAILABLE"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_observed_exit_code_two_is_named(self):
        # Arrange
        needle = "--help' exited 2"
        # Act
        found = self.logged(needle)
        # Assert
        assert found, self.res.stderr

    def test_could_not_look_is_not_claimed(self):
        # Arrange: exit 2 must never impersonate the exit-11 verdict.
        # The arrow makes this a DECISION line, not the summary counter.
        needle = "→ KEPT-could-not-look"
        # Act
        found = self.logged(needle)
        # Assert
        assert not found

    def test_no_directory_is_examined(self):
        # Arrange
        expected: list[str] = []
        # Act
        probed = self.stub.probed()
        # Assert
        assert probed == expected

    def test_python_venv_survives(self):
        # Arrange
        name = "venv"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive


class OracleBreaksMidSweep(_Scenario):
    # --help succeeds, then a per-directory probe returns a code the
    # contract never assigns. That is the instrument, not the workload.
    extra_env = {"STUB_MIDSWEEP_EXIT": "3"}

    def test_exit_code_is_non_zero(self):
        # Arrange
        forbidden = 0
        # Act
        actual = self.res.returncode
        # Assert
        assert actual != forbidden

    def test_oracle_unavailable_is_logged(self):
        # Arrange
        needle = "ORACLE-UNAVAILABLE"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_the_offending_exit_code_is_named(self):
        # Arrange
        needle = "rc=3 → not a verdict"
        # Act
        found = self.logged(needle)
        # Assert
        assert found, self.res.stderr

    def test_python_venv_survives(self):
        # Arrange
        name = "venv"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive


# ---------------------------------------------------------------------
# The success gate: unchanged, first, and the sole LICENCE to delete.
# ---------------------------------------------------------------------
class GateEvidenceOnLandedCapsule(_Scenario):
    def test_gate_pass_is_logged(self):
        # Arrange
        needle = "gate: PASSED"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_gate_is_named_as_the_licence_to_act(self):
        # Arrange
        needle = "LICENSED by this gate alone"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_detector_verdict_is_logged_separately_from_the_gate(self):
        # Arrange
        needle = "verdict=regenerable"
        # Act
        found = self.logged(needle)
        # Assert
        assert found


class NoSubmissionMarker(_Scenario):
    def build(self, root: Path) -> Path:
        rd = _build_rundir(root, accepted=False)
        (rd / "submission" / "submission.json").unlink()
        return rd

    def test_gate_failure_is_logged(self):
        # Arrange
        needle = "gate: FAILED"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_python_venv_survives(self):
        # Arrange
        name = "venv"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_r_renv_sandbox_survives(self):
        # Arrange
        name = "rsandbox"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_detector_is_never_consulted(self):
        # Arrange: the gate runs first, so nothing reaches the detector
        expected: list[str] = []
        # Act
        probed = self.stub.probed()
        # Assert
        assert probed == expected

    def test_oracle_is_not_even_probed(self):
        # Arrange: the gate legitimately means "nothing to do here"
        expected = 0
        # Act
        actual = self.stub.help_probes()
        # Assert
        assert actual == expected


class SubmissionJsonAloneGatesCleanup(_Scenario):
    def build(self, root: Path) -> Path:
        return _build_rundir(root, accepted=False)

    def test_python_venv_is_purged(self):
        # Arrange: .accepted absent but submission.json present
        name = "venv"
        # Act
        alive = self.survived(name)
        # Assert
        assert not alive


class SkipEnvOptOut(_Scenario):
    extra_env = {"CLEW_SKIP_POSTRUN_CLEANUP": "1"}

    def test_python_venv_survives(self):
        # Arrange
        name = "venv"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_r_renv_sandbox_survives(self):
        # Arrange
        name = "rsandbox"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive


# ---------------------------------------------------------------------
# Dry-run is the DEFAULT: nothing is deleted until explicitly armed.
# ---------------------------------------------------------------------
class DryRunIsTheDefault(_Scenario):
    armed = False

    def test_python_venv_survives(self):
        # Arrange
        name = "venv"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_r_renv_sandbox_survives(self):
        # Arrange
        name = "rsandbox"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_conda_pkgs_cache_survives(self):
        # Arrange
        name = "mamba"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_mode_line_reports_dry_run(self):
        # Arrange
        needle = "mode: DRY-RUN"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_summary_counts_the_would_delete_class(self):
        # Arrange
        needle = "DELETED=0 WOULD-DELETE=4"
        # Act
        found = self.logged(needle)
        # Assert
        assert found, self.res.stderr

    def test_zero_delta_is_attributed_to_the_dry_run(self):
        # Arrange: a ~0 delta must never be ambiguous
        needle = "freed ~0 because mode=DRY-RUN"
        # Act
        found = self.logged(needle)
        # Assert
        assert found, self.res.stderr


class NothingWasReclaimable(_Scenario):
    # The other ~0 cause: a LIVE oracle that examined dirs and found
    # none reclaimable. A reader must be able to tell this apart from
    # "nothing was examined".
    def build(self, root: Path) -> Path:
        return _build_nothing_reclaimable_rundir(root)

    def test_zero_delta_is_attributed_to_a_live_oracle(self):
        # Arrange
        needle = "the oracle was LIVE, this is a real 'nothing to clean'"
        # Act
        found = self.logged(needle)
        # Assert
        assert found, self.res.stderr

    def test_examined_count_is_reported(self):
        # Arrange
        needle = "examined=1"
        # Act
        found = self.logged(needle)
        # Assert
        assert found, self.res.stderr


# ---------------------------------------------------------------------
# A refusal is never a licence. "unknown" collapses to neither pole.
# ---------------------------------------------------------------------
class SolverScratchHasNoRecipe(_Scenario):
    # Item 9 prediction: solver scratch has no recipe, so the detector
    # refuses. Hard constraint 6 then forbids deleting it. See the
    # report -- the brief's item-9 wording ("it is deleted only because
    # the success gate says the run landed") contradicts constraint 6,
    # and constraint 6 wins here.

    def test_scratch_verdict_is_not_regenerable(self):
        # Arrange
        needle = "verdict=not-regenerable"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_scratch_survives_even_when_armed(self):
        # Arrange
        name = "scratch"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_scratch_refusal_has_its_own_decision_class(self):
        # Arrange
        needle = "→ KEPT-not-regenerable"
        # Act
        found = self.logged(needle)
        # Assert
        assert found


class UnreadableDirectory(_Scenario):
    def build(self, root: Path) -> Path:
        rd = _build_rundir(root)
        opaque = rd / "opaque"
        opaque.mkdir()
        (opaque / "f").write_text("x\n")
        os.chmod(opaque, 0o000)
        self.addCleanup(os.chmod, opaque, 0o755)
        return rd

    def test_verdict_is_could_not_look(self):
        # Arrange
        needle = "verdict=could-not-look"
        # Act
        found = self.logged(needle)
        # Assert
        assert found, self.res.stderr

    def test_could_not_look_has_its_own_decision_class(self):
        # Arrange: never collapsed into not-regenerable
        needle = "→ KEPT-could-not-look"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_unreadable_dir_survives(self):
        # Arrange: an unreadable dir is not a disposable one
        name = "opaque"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_an_unreadable_subdir_does_not_abort_the_sweep(self):
        # Arrange: `du | cut` under pipefail used to kill the run here
        name = "venv"
        # Act
        alive = self.survived(name)
        # Assert
        assert not alive


class DetectorInvocationIsASingleConstant(unittest.TestCase):
    def test_constant_carries_the_agreed_binary_and_verb(self):
        # Arrange
        expected = ["scitex-storage", "find-recipe"]
        # Act
        actual = _detector_const()
        # Assert
        assert actual == expected, actual


# ---------------------------------------------------------------------
# --spec pass-through: supplied recipes, and who wins.
# ---------------------------------------------------------------------
class SuppliedSpecThatExists(_Scenario):
    def build(self, root: Path) -> Path:
        rd = _build_specless_conda_rundir(root)
        recipe = root / "environment.yml"
        recipe.write_text("name: x\n")
        self.call_args = f' "{recipe}"'
        return rd

    def test_conda_env_is_purged(self):
        # Arrange
        name = "mmroot"
        # Act
        alive = self.survived(name)
        # Assert
        assert not alive

    def test_provenance_is_reported_as_supplied(self):
        # Arrange
        needle = "spec_provenance=supplied"
        # Act
        found = self.logged(needle)
        # Assert
        assert found


class SuppliedSpecThatDoesNotExist(_Scenario):
    # Item 9: naming a --spec path that does not exist must NOT make a
    # tree count as regenerable, and the refusal must say so.

    def build(self, root: Path) -> Path:
        rd = _build_specless_conda_rundir(root)
        ghost = root / "does-not-exist.yml"
        self.call_args = f' "{ghost}"'
        return rd

    def test_conda_env_survives(self):
        # Arrange
        name = "mmroot"
        # Act
        alive = self.survived(name)
        # Assert
        assert alive

    def test_verdict_is_not_regenerable(self):
        # Arrange
        needle = "verdict=not-regenerable"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_refusal_has_its_own_decision_class(self):
        # Arrange
        needle = "→ KEPT-not-regenerable"
        # Act
        found = self.logged(needle)
        # Assert
        assert found


class DiscoveredRecipeBeatsSuppliedOne(_Scenario):
    # Item 9: a DISCOVERED recipe beats a SUPPLIED one, and
    # spec_provenance reports which one did the work.

    def build(self, root: Path) -> Path:
        rd = _build_specless_conda_rundir(root)
        (rd / "mmroot" / "environment.yml").write_text("name: in-tree\n")
        supplied = root / "environment.yml"
        supplied.write_text("name: supplied\n")
        self.call_args = f' "{supplied}"'
        return rd

    def test_conda_env_is_purged(self):
        # Arrange
        name = "mmroot"
        # Act
        alive = self.survived(name)
        # Assert
        assert not alive

    def test_provenance_is_reported_as_discovered(self):
        # Arrange
        needle = "spec_provenance=discovered"
        # Act
        found = self.logged(needle)
        # Assert
        assert found

    def test_supplied_provenance_is_not_reported(self):
        # Arrange
        needle = "spec_provenance=supplied"
        # Act
        found = self.logged(needle)
        # Assert
        assert not found


class SpecHintsFromEnvironment(_Scenario):
    def build(self, root: Path) -> Path:
        rd = _build_specless_conda_rundir(root)
        recipe = root / "environment.yml"
        recipe.write_text("name: x\n")
        self.extra_env = {"CLEW_CLEANUP_SPEC_HINTS": str(recipe)}
        return rd

    def test_conda_env_is_purged(self):
        # Arrange
        name = "mmroot"
        # Act
        alive = self.survived(name)
        # Assert
        assert not alive

    def test_provenance_is_reported_as_supplied(self):
        # Arrange
        needle = "spec_provenance=supplied"
        # Act
        found = self.logged(needle)
        # Assert
        assert found


if __name__ == "__main__":
    unittest.main()
