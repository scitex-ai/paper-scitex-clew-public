#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/launcher/local_one_capsule_tui.sh —
the LOCAL fleet solver path's submit-gate seeding (parity with the Spartan
launcher's _prepare_workdir.sh flow) and its run-START provenance manifest
emission (parity with the Spartan launcher's emit_run_manifest.py block,
PR #196 / card clew-harness-run-versioning).

stdlib unittest harness; subprocess-driven hand-rolled bash stubs on PATH
(no mocks per STX-NM001), matching test_poll_guard.py. Each SCENARIO class
runs the REAL launcher ONCE (setUpClass) against a tmp $HOME (workspace +
capsule staged under it) with a stub ``sac`` (records its argv; never
starts anything) and, where the gate verify is exercised, a stub
``scitex-dev`` whose ``gate --list --json`` output the scenario controls.
The REAL shared helpers (_submit_gate.sh, verify_gate_available.sh,
gate_config/*.yaml) run unstubbed. Test methods are one-assert facets of
their scenario (STX-TQ007).

The in-container source-anchor seeding (_seed_sources.py) is exercised via
its ``--dry-run`` argv in the SeedSources* scenarios — the launcher
scenarios set CLEW_SKIP_SOURCE_SEED=1 (the helper's documented escape
hatch) so no apptainer is needed.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env

REPO_ROOT = Path(__file__).resolve().parents[5]
LAUNCHER = (
    REPO_ROOT
    / "scripts"
    / "cohorts"
    / "_shared"
    / "launcher"
    / "local_one_capsule_tui.sh"
)
SEED_SOURCES = (
    REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher" / "_seed_sources.py"
)
SUBMIT_SRC = (
    REPO_ROOT / "scripts" / "cohorts" / "_shared" / "prompts" / "clew_submit.py"
)
GATE_CFG_SCITEX = (
    REPO_ROOT / "scripts" / "cohorts" / "_shared" / "gate_config" / "scitex.yaml"
)

# Literal --list JSON payloads for the scitex-dev stub (what a fully / half
# provisioned gate env registers).
_BOTH_CHECKS = (
    '[{"id": "clew-source-reachability"}, {"id": "dataset-submission-format"}]'
)
_ONE_CHECK = '[{"id": "clew-source-reachability"}]'


def _write_exe(path: Path, body: str) -> Path:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _load_manifest(workspace: Path) -> dict:
    """The run-START provenance manifest the launcher stamps pre-start."""
    path = workspace / "submission" / "run_manifest.json"
    return json.loads(path.read_text())  # stx-allow: STX-IO006 (test artefact reader)


def _run_start_manifest_stamped(workspace: Path) -> bool:
    """True when a run-START provenance manifest was stamped.

    Since 8c2a9c4 ``assert_run_conditions.py`` MERGES its verdicts (incl. the
    ``assertions.<stage>.skipped`` record of CLEW_SKIP_RUN_ASSERT) into
    ``submission/run_manifest.json`` and creates the file when absent, so
    the file's existence alone no longer means "emit_run_manifest.py ran".
    A run-start manifest is one carrying anything beyond ``assertions``.
    """
    path = workspace / "submission" / "run_manifest.json"
    if not path.is_file():
        return False
    data = json.loads(path.read_text())  # stx-allow: STX-IO006 (test artefact reader)
    return bool(set(data) - {"assertions"})


class _LauncherScenario(unittest.TestCase):
    """One launcher execution per subclass; tests assert single facets."""

    AGENT = "clew-a-001-scitex-haiku-tui"
    CAPSULE_IDS: tuple = ("capsule-001",)
    ARGS: tuple = ()
    ENV_EXTRA: dict = {}
    LIST_JSON: str | None = _BOTH_CHECKS  # None => no scitex-dev stub

    @classmethod
    def _pre(cls):
        """Scenario fixture hook (stale files etc.); default none."""

    @classmethod
    def _workspace(cls, agent: str | None = None) -> Path:
        return (
            cls.home
            / ".scitex"
            / "agent-container"
            / "runtime"
            / "agents"
            / (agent or cls.AGENT)
        )

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.home = root / "home"
        cls.bindir = root / "bin"
        cls.bindir.mkdir(parents=True)
        cls.sac_log = root / "sac.log"
        for cid in cls.CAPSULE_IDS:
            (
                cls.home
                / ".scitex"
                / "dataset"
                / "ai-for-science"
                / "corebench"
                / "for_solver"
                / cid
            ).mkdir(parents=True, exist_ok=True)
        # sac stub: records every invocation + surfaces the
        # APPTAINERENV_CLEW_GATE_REQUIRED forward for the degrade scenario.
        _write_exe(
            cls.bindir / "sac",
            "#!/bin/bash\n"
            f'echo "$@" >> "{cls.sac_log}"\n'
            f'echo "APPTAINERENV_CLEW_GATE_REQUIRED='
            f'${{APPTAINERENV_CLEW_GATE_REQUIRED:-unset}}" >> "{cls.sac_log}"\n'
            'echo "sac-stub 0.0.0"\n'
            "exit 0\n",
        )
        if cls.LIST_JSON is not None:
            _write_exe(
                cls.bindir / "scitex-dev",
                f"#!/bin/bash\ncat <<'JSON'\n{cls.LIST_JSON}\nJSON\nexit 0\n",
            )
        cls._pre()
        env = {
            "PATH": f"{cls.bindir}:{os.environ.get('PATH', '')}",
            "HOME": str(cls.home),
            # Source-anchor seeding needs apptainer + a safe-sources
            # manifest; these scenarios use the helper's documented escape
            # hatch (its argv contract is covered separately below).
            "CLEW_SKIP_SOURCE_SEED": "1",
            # The leak lint is gated on the INSTALLED skills, which carry
            # known upstream leaks today (see test_lint_solver_leaks.py
            # KNOWN_UPSTREAM_LEAKS); these scenarios cover gate seeding, so
            # they use the lint's documented opt-out. The lint itself is
            # tested directly in test_lint_solver_leaks.py.
            "CLEW_SKIP_LEAK_LINT": "1",
            # The launcher's helpers (stage_skills, emit_run_manifest,
            # assert_run_conditions) run under $PYTHON, falling back to the
            # HOST python3 (stale SciTeX stack). Pin them to the test
            # interpreter (the project's pinned test env).
            "PYTHON": sys.executable,
            # The run-conditions PREFLIGHT (8c2a9c4) gates on the tracked
            # agent spec; these scenarios cover gate seeding + the run
            # manifest, so they use its documented opt-out like the leak lint
            # above. The assertion itself is tested in test_run_conditions.py.
            # The tracked local specs (.scitex/agent-container/agents/
            # clew-a-00N-scitex-haiku-tui) predate the arm policy and FAIL
            # that preflight (no spec.claude.skills, no method_scitex marker):
            # tracked as GitHub issue https://github.com/ywatanabe1989/paper-scitex-clew/issues/245.
            "CLEW_SKIP_RUN_ASSERT": "1",
        }
        env.update(cls.ENV_EXTRA)
        cls.proc = subprocess.run(
            ["bash", str(LAUNCHER), *cls.ARGS],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def _sac_calls(cls) -> str:
        return cls.sac_log.read_text() if cls.sac_log.exists() else ""


class TestHappyPathSeeding(_LauncherScenario):
    """Gate fully registered; stale prior-run artefacts on disk."""

    @classmethod
    def _pre(cls):
        ws = cls._workspace()
        (ws / "submission").mkdir(parents=True)
        (ws / "submission" / "submission.json").write_text("[]")
        (ws / "submission" / ".accepted").write_text("{}")

    def test_launcher_exits_zero(self):
        # Arrange: scenario ran in setUpClass (gate fully registered).
        # Act: (launcher already executed)
        # Assert
        assert self.proc.returncode == 0, self.proc.stderr + self.proc.stdout

    def test_clears_stale_submission_draft(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert: wrong-green prevention — stale draft gone.
        assert not (ws / "submission" / "submission.json").exists()

    def test_clears_stale_accepted_marker(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert: a prior run's gate-PASS can never green this run.
        assert not (ws / "submission" / ".accepted").exists()

    def test_seeds_submit_command_byte_identical(self):
        # Arrange
        seeded = self._workspace() / ".scitex" / "clew_submit.py"
        # Act: (launcher already executed)
        # Assert: the SAME file the Spartan helper seeds.
        assert seeded.read_text() == SUBMIT_SRC.read_text()

    def test_seeds_scitex_arm_gate_config(self):
        # Arrange
        seeded = self._workspace() / ".scitex" / "dev" / "config.yaml"
        # Act: (launcher already executed)
        # Assert: per-arm enforce list for the scitex arm.
        assert seeded.read_text() == GATE_CFG_SCITEX.read_text()

    def test_precreates_opt_tmp_bind_source(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert: apptainer would FATAL on a missing bind source.
        assert (ws / ".opt-tmp").is_dir()

    def test_precreates_sessions_bind_source(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert
        assert (ws / "sessions").is_dir()

    def test_starts_the_tracked_agent_spec(self):
        # Arrange
        expected = f".scitex/agent-container/agents/{self.AGENT}/spec.yaml"
        # Act: (launcher already executed)
        # Assert: the run was started against the tracked spec.
        assert expected in self._sac_calls()

    def test_emits_run_start_manifest(self):
        # Arrange
        manifest = self._workspace() / "submission" / "run_manifest.json"
        # Act: (launcher already executed)
        # Assert: run-START provenance parity with spartan_one_capsule.sh.
        assert manifest.is_file()

    def test_manifest_status_says_written(self):
        # Arrange
        status = self._workspace() / "submission" / "run_manifest_status.txt"
        # Act: (launcher already executed)
        # Assert
        assert "manifest_written" in status.read_text()

    def test_manifest_records_agent_name(self):
        # Arrange
        manifest = _load_manifest(self._workspace())
        # Act: (launcher already executed)
        # Assert: NAME is the local agent, not a clew-cohort-* Spartan name.
        assert manifest["name"] == self.AGENT

    def test_manifest_records_capsule_from_spec(self):
        # Arrange
        manifest = _load_manifest(self._workspace())
        # Act: (launcher already executed)
        # Assert: capsule identity flows from the spec's labels (SSoT).
        assert manifest["capsule"] == "capsule-001"

    def test_manifest_records_scitex_arm(self):
        # Arrange
        manifest = _load_manifest(self._workspace())
        # Act: (launcher already executed)
        # Assert
        assert manifest["arm"] == "scitex"

    def test_manifest_records_cohort_from_spec(self):
        # Arrange: the spec's labels say `cohort: A`; the emitter lowercases.
        manifest = _load_manifest(self._workspace())
        # Act: (launcher already executed)
        # Assert
        assert manifest["cohort"] == "a"

    def test_manifest_records_spec_pinned_sif(self):
        # Arrange: the spec's apptainer.image pins the local solver SIF.
        manifest = _load_manifest(self._workspace())
        # Act: (launcher already executed)
        # Assert
        assert manifest["sif"]["basename"] == "sac-scitex.sif"

    def test_manifest_records_spec_pinned_model(self):
        # Arrange: the spec's claude.model pins the solver model. Manifest
        # schema 2 (2026-07-28) records the pin as engine.model_pinned;
        # engine.model is the SERVED model, filled only at run end.
        manifest = _load_manifest(self._workspace())
        # Act: (launcher already executed)
        # Assert
        assert manifest["engine"]["model_pinned"] == "haiku"

    def test_manifest_slurm_fields_degrade_to_null(self):
        # Arrange: SLURM facts exist only on Spartan; the emitter must
        # record explicit nulls locally, never fabricated values.
        manifest = _load_manifest(self._workspace())
        # Act: (launcher already executed)
        # Assert
        assert manifest["slurm"]["job_id"] is None


class TestVerifyFailureAborts(_LauncherScenario):
    """dataset-submission-format missing from --list => half-enforced."""

    LIST_JSON = _ONE_CHECK

    def test_exits_with_verify_rc_5(self):
        # Arrange: scenario ran with a half-provisioned gate env.
        # Act: (launcher already executed)
        # Assert: fail-loud abort (verify_gate_available.sh exit 5).
        assert self.proc.returncode == 5, self.proc.stderr + self.proc.stdout

    def test_never_starts_the_solver(self):
        # Arrange: scenario ran with a half-provisioned gate env.
        # Act: (launcher already executed)
        # Assert
        assert "agents start" not in self._sac_calls()

    def test_names_the_documented_opt_out(self):
        # Arrange: scenario ran with a half-provisioned gate env.
        # Act: (launcher already executed)
        # Assert
        assert "CLEW_GATE_REQUIRED=0" in self.proc.stderr


class TestGateRequiredZeroDegrade(_LauncherScenario):
    """Documented opt-out: no gate CLI anywhere, CLEW_GATE_REQUIRED=0."""

    LIST_JSON = None  # no scitex-dev on PATH at all
    ENV_EXTRA = {"CLEW_GATE_REQUIRED": "0"}

    def test_launcher_exits_zero(self):
        # Arrange: scenario ran with the explicit degrade opt-out.
        # Act: (launcher already executed)
        # Assert
        assert self.proc.returncode == 0, self.proc.stderr + self.proc.stdout

    def test_still_seeds_submit_command(self):
        # Arrange: the autonomous loop only ends on the sentinel the
        # seeded command prints, so the degrade run still needs it.
        seeded = self._workspace() / ".scitex" / "clew_submit.py"
        # Act: (launcher already executed)
        # Assert
        assert seeded.read_text() == SUBMIT_SRC.read_text()

    def test_starts_the_solver(self):
        # Arrange: scenario ran with the explicit degrade opt-out.
        # Act: (launcher already executed)
        # Assert
        assert "agents start" in self._sac_calls()

    def test_forwards_opt_out_into_container_env(self):
        # Arrange: spec env is static; the launcher must forward the
        # opt-out via apptainer's APPTAINERENV_* passthrough.
        # Act: (launcher already executed)
        # Assert
        assert "APPTAINERENV_CLEW_GATE_REQUIRED=0" in self._sac_calls()


class TestAgentFlagSelectsSpec(_LauncherScenario):
    """--agent selects another tracked local spec (003) end-to-end."""

    CAPSULE_IDS = ("capsule-001", "capsule-003")
    ARGS = ("--agent", "clew-a-003-scitex-haiku-tui")

    def test_launcher_exits_zero(self):
        # Arrange: scenario ran against the 003 spec.
        # Act: (launcher already executed)
        # Assert
        assert self.proc.returncode == 0, self.proc.stderr + self.proc.stdout

    def test_starts_the_003_spec(self):
        # Arrange
        expected = (
            ".scitex/agent-container/agents/clew-a-003-scitex-haiku-tui/spec.yaml"
        )
        # Act: (launcher already executed)
        # Assert
        assert expected in self._sac_calls()

    def test_derives_capsule_id_from_spec_labels(self):
        # Arrange: capsule id must come from the spec's labels (SSoT),
        # not stay hardcoded to 001.
        # Act: (launcher already executed)
        # Assert
        assert "capsule-003" in self.proc.stdout

    def test_seeds_the_003_workspace(self):
        # Arrange
        seeded = (
            self._workspace("clew-a-003-scitex-haiku-tui")
            / ".scitex"
            / "clew_submit.py"
        )
        # Act: (launcher already executed)
        # Assert
        assert seeded.is_file()

    def test_manifest_records_the_003_capsule(self):
        # Arrange: the manifest identity must track the SELECTED spec.
        manifest = _load_manifest(self._workspace("clew-a-003-scitex-haiku-tui"))
        # Act: (launcher already executed)
        # Assert
        assert manifest["capsule"] == "capsule-003"


class TestFinalizeOnly(_LauncherScenario):
    """--finalize-only: emit artefacts only; no re-seed, no clear, no start."""

    ARGS = ("--finalize-only",)

    @classmethod
    def _pre(cls):
        ws = cls._workspace()
        (ws / "submission").mkdir(parents=True)
        (ws / "submission" / "submission.json").write_text("[]")
        (ws / "submission" / ".accepted").write_text("{}")

    def test_launcher_exits_zero(self):
        # Arrange: a completed run's artefacts were on disk.
        # Act: (launcher already executed)
        # Assert
        assert self.proc.returncode == 0, self.proc.stderr + self.proc.stdout

    def test_keeps_the_submission(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert
        assert (ws / "submission" / "submission.json").exists()

    def test_keeps_the_accepted_marker(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert
        assert (ws / "submission" / ".accepted").exists()

    def test_does_not_reseed_the_submit_command(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert
        assert not (ws / ".scitex" / "clew_submit.py").exists()

    def test_never_starts_a_new_run(self):
        # Arrange: finalize-only must not launch a solver.
        # Act: (launcher already executed)
        # Assert
        assert "agents start" not in self._sac_calls()

    def test_does_not_stamp_a_run_start_manifest(self):
        # Arrange: the manifest is a run-START artefact; finalize-only
        # must never stamp one after the fact.
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert
        assert not _run_start_manifest_stamped(ws)


class TestSkipRunManifestOptOut(_LauncherScenario):
    """CLEW_SKIP_RUN_MANIFEST=1 — the documented opt-out (Spartan parity)."""

    ENV_EXTRA = {"CLEW_SKIP_RUN_MANIFEST": "1"}

    def test_launcher_exits_zero(self):
        # Arrange: scenario ran with the manifest opt-out.
        # Act: (launcher already executed)
        # Assert
        assert self.proc.returncode == 0, self.proc.stderr + self.proc.stdout

    def test_does_not_emit_a_manifest(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert
        assert not _run_start_manifest_stamped(ws)

    def test_still_starts_the_solver(self):
        # Arrange: opting out of provenance must not affect the launch.
        # Act: (launcher already executed)
        # Assert
        assert "agents start" in self._sac_calls()


class TestManifestFailureNonBlocking(_LauncherScenario):
    """A failing manifest emission must never abort the launch (`|| true`).

    $PYTHON is a shim that exits 1 for emit_run_manifest.py and runs the
    test interpreter for everything else. (Until 2026-11-18 this was
    PYTHON=/bin/false, back when the manifest emission was the only pre-start
    $PYTHON step; since 8c2a9c4 the GATING run-conditions preflight runs under
    $PYTHON too, and a broken interpreter there must abort the launch.)
    """

    @classmethod
    def _pre(cls):
        shim = _write_exe(
            cls.bindir / "python-failing-manifest",
            "#!/bin/bash\n"
            'case "$1" in *emit_run_manifest.py) exit 1 ;; esac\n'
            f'exec "{sys.executable}" "$@"\n',
        )
        cls.ENV_EXTRA = {"PYTHON": str(shim)}

    def test_launcher_exits_zero(self):
        # Arrange: scenario ran with a broken manifest interpreter.
        # Act: (launcher already executed)
        # Assert: WARN-and-continue — never abort the run.
        assert self.proc.returncode == 0, self.proc.stderr + self.proc.stdout

    def test_no_manifest_was_written(self):
        # Arrange
        ws = self._workspace()
        # Act: (launcher already executed)
        # Assert
        assert not _run_start_manifest_stamped(ws)

    def test_solver_still_starts(self):
        # Arrange: provenance is best-effort; the solve is load-bearing.
        # Act: (launcher already executed)
        # Assert
        assert "agents start" in self._sac_calls()


class _SeedSourcesScenario(unittest.TestCase):
    """--pwd / --input-prefix knobs of _seed_sources.py (local bind names).

    The local specs mount the capsule at /capsule (Spartan: /input) and the
    workspace at /work (Spartan: /workdir); sources.json lands under the
    in-container CWD, so the launcher must be able to repoint both. Driven
    via --dry-run (prints the apptainer argv; nothing executes).
    """

    ENV_EXTRA: dict = {}

    _MANIFEST = (
        '{"safe_sources": {"capsule-001": ["data/x.csv"]},'
        ' "capsules_still_zero_source": [],'
        ' "hand_added_outside_data": {}}'
    )
    _SPEC = (
        "spec:\n"
        "  apptainer:\n"
        "    image: /x/solver.sif\n"
        "    binds:\n"
        "      - /h/ws:/work:rw\n"
        "      - /h/cap:/capsule:ro\n"
        "    env:\n"
        "      TMPDIR: /opt/tmp\n"
    )

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        manifest = root / "safe_sources.json"
        manifest.write_text(cls._MANIFEST)
        spec = root / "spec.yaml"
        spec.write_text(cls._SPEC)
        workdir = root / "ws"
        workdir.mkdir()
        env = child_env(extra=cls.ENV_EXTRA)
        cls.proc = subprocess.run(
            [
                "python3",
                str(SEED_SOURCES),
                "--safe-sources",
                str(manifest),
                "--capsule",
                "capsule-001",
                "--spec",
                str(spec),
                "--workdir",
                str(workdir),
                "--dry-run",
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class TestSeedSourcesSpartanDefault(_SeedSourcesScenario):
    def test_dry_run_exits_zero(self):
        # Arrange: no env knobs (Spartan defaults).
        # Act: (dry-run already executed)
        # Assert
        assert self.proc.returncode == 0, self.proc.stderr + self.proc.stdout

    def test_pwd_defaults_to_workdir(self):
        # Arrange: no env knobs (Spartan defaults).
        # Act: (dry-run already executed)
        # Assert
        assert "--pwd /workdir" in self.proc.stdout

    def test_anchor_prefix_defaults_to_input_input(self):
        # Arrange: no env knobs (Spartan defaults).
        # Act: (dry-run already executed)
        # Assert
        assert "/input/input/data/x.csv" in self.proc.stdout


class TestSeedSourcesLocalNamespace(_SeedSourcesScenario):
    ENV_EXTRA = {
        "CLEW_SOURCE_PWD": "/work",
        "CLEW_SOURCE_INPUT_PREFIX": "/capsule/input",
    }

    def test_dry_run_exits_zero(self):
        # Arrange: the local launcher's namespace exports.
        # Act: (dry-run already executed)
        # Assert
        assert self.proc.returncode == 0, self.proc.stderr + self.proc.stdout

    def test_pwd_repoints_to_work(self):
        # Arrange: the local launcher's namespace exports.
        # Act: (dry-run already executed)
        # Assert
        assert "--pwd /work" in self.proc.stdout

    def test_anchor_prefix_repoints_to_capsule_input(self):
        # Arrange: the local launcher's namespace exports.
        # Act: (dry-run already executed)
        # Assert
        assert "/capsule/input/data/x.csv" in self.proc.stdout


if __name__ == "__main__":
    unittest.main()
