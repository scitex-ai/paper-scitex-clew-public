"""Tests for the solver-facing leak lint + the launch-time skill stager.

Card exp-p0-strip-task-specific-20261116. Real files only (no mocks): the
repo's own solver-facing materials, the installed packages' skills, and
small fixture trees written to a tmp dir.
"""

from __future__ import annotations

import importlib.util
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from scripts._shared._subenv import child_env

REPO_ROOT = Path(__file__).resolve().parents[5]
LINT_PATH = (
    REPO_ROOT / "scripts" / "cohorts" / "_shared" / "verify" / "lint_solver_leaks.py"
)
STAGE_PATH = REPO_ROOT / "scripts" / "harness" / "stage_skills.py"
SPECS = sorted(
    (REPO_ROOT / ".scitex" / "agent-container" / "agents").glob("clew-a-00*/spec.yaml")
)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


lint_mod = _load("lint_solver_leaks", LINT_PATH)
stage_mod = _load("stage_skills", STAGE_PATH)


def _read_yaml(path: Path) -> dict:
    # Test reader for our own spec artefacts (same rationale as _spec_read.py).
    return yaml.safe_load(path.read_text())  # stx-allow: STX-IO010


def _mission(path: Path) -> str:
    return _read_yaml(path)["spec"]["startup_prompts"][0]


# ---------------------------------------------------------------------------
# The repo's OWN solver-facing materials
# ---------------------------------------------------------------------------


def test_repo_owned_solver_materials_carry_no_task_specific_terms():
    # Arrange
    root = REPO_ROOT
    # Act
    leaks = lint_mod.lint(root, include_staged_skills=False)
    # Assert
    assert leaks == [], "\n".join(map(str, leaks))


def test_six_local_specs_are_present():
    # Arrange
    specs = SPECS
    # Act
    n = len(specs)
    # Assert
    assert n == 6


def test_local_spec_missions_are_capsule_agnostic_hence_identical():
    # Arrange: R1 — a mission with zero capsule-specific content is the same
    # text for every capsule; any per-capsule divergence is a leak.
    specs = SPECS
    # Act
    distinct = {_mission(p) for p in specs}
    # Assert
    assert len(distinct) == 1


@pytest.mark.parametrize("term", ["keras", "tensorflow", "model.h5", "auc"])
def test_local_spec_missions_carry_no_framework_specific_guidance(term):
    # Arrange
    specs = SPECS
    # Act
    offenders = [p.parent.name for p in specs if term in _mission(p).lower()]
    # Assert
    assert offenders == []


# ---------------------------------------------------------------------------
# Detection on fixture trees (real files in tmp)
# ---------------------------------------------------------------------------


def _fixture_repo(root: Path, prompt_text: str) -> Path:
    agent = root / ".scitex" / "agent-container" / "agents" / "x"
    agent.mkdir(parents=True)
    spec = {
        "metadata": {"labels": {"benchmark": "corebench", "capsule": "capsule-001"}},
        "spec": {
            "startup_prompts": [prompt_text],
            "apptainer": {"binds": ["/data/for_solver/capsule-001:/capsule:ro"]},
        },
    }
    (agent / "spec.yaml").write_text(yaml.safe_dump(spec))  # stx-allow: STX-IO010
    (root / "scripts" / "cohorts" / "_shared" / "prompts").mkdir(parents=True)
    (root / "scripts" / "harness" / "to_home" / ".claude").mkdir(parents=True)
    return root


def _stage_dirty_skill(root: Path) -> None:
    skill = root / "scripts" / "harness" / "to_home" / ".claude" / "skills" / "s"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("tuned on corebench\n")


def _run_cli(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(LINT_PATH), "--repo-root", str(root)],
        capture_output=True,
        text=True,
        env=child_env(),
    )


def test_operator_only_spec_fields_are_not_flagged(tmp_path):
    # Arrange: labels + bind sources name the benchmark; the mission doesn't.
    root = _fixture_repo(tmp_path, "Reproduce the project at /capsule.")
    # Act
    leaks = lint_mod.lint(root)
    # Assert
    assert leaks == []


@pytest.mark.parametrize(
    "text,rule",
    [
        ("solve corebench now", "benchmark-name"),
        ("like on BixBench", "benchmark-name"),
        ("a BioMysteryBench task", "benchmark-name"),
        ("see capsule-1108125", "capsule-id"),
        ("see bix-07", "capsule-id"),
        ("read ai-for-science/x", "dataset-path"),
        ("the oracle answers.jsonl", "dataset-path"),
        ("from proj-paper-scitex-clew", "project-name"),
    ],
)
def test_each_rule_fires_in_a_spec_mission(tmp_path, text, rule):
    # Arrange
    root = _fixture_repo(tmp_path, text)
    # Act
    rules = [lk.rule for lk in lint_mod.lint(root)]
    # Assert
    assert rules == [rule]


def test_staged_home_skill_is_scanned(tmp_path):
    # Arrange
    root = _fixture_repo(tmp_path, "clean")
    _stage_dirty_skill(root)
    # Act
    leaks = lint_mod.lint(root)
    # Assert
    assert len(leaks) == 1


def test_staged_home_skill_can_be_excluded(tmp_path):
    # Arrange
    root = _fixture_repo(tmp_path, "clean")
    _stage_dirty_skill(root)
    # Act
    leaks = lint_mod.lint(root, include_staged_skills=False)
    # Assert
    assert leaks == []


def test_cli_exits_zero_on_clean_tree(tmp_path):
    # Arrange
    root = _fixture_repo(tmp_path, "clean")
    # Act
    proc = _run_cli(root)
    # Assert
    assert proc.returncode == 0


def test_cli_exits_one_and_names_the_leak_on_dirty_tree(tmp_path):
    # Arrange
    root = _fixture_repo(tmp_path, "capsule-42")
    # Act
    proc = _run_cli(root)
    # Assert
    assert (proc.returncode, "capsule-42" in proc.stdout) == (1, True)


# ---------------------------------------------------------------------------
# `make check-leaks LEAK_PATHS=...` — staged solver projects are scanned too
# ---------------------------------------------------------------------------


def _check_leaks_lint_argv(leak_paths: str) -> list[str]:
    """The lint argv `make check-leaks` runs (dry run, so stage-skills is not executed)."""
    out = subprocess.run(
        ["make", "-n", "-C", str(REPO_ROOT), "check-leaks", f"LEAK_PATHS={leak_paths}"],
        capture_output=True,
        text=True,
        check=True,
        env=child_env(extra={"PAPER_PYTHON": sys.executable}),
    ).stdout
    (line,) = [ln for ln in out.splitlines() if "lint_solver_leaks.py" in ln]
    return shlex.split(line)


def test_make_check_leaks_forwards_every_leak_path(tmp_path):
    # Arrange
    a, b = tmp_path / "p1", tmp_path / "p2"
    # Act
    argv = _check_leaks_lint_argv(f"{a} {b}")
    # Assert
    assert [argv[argv.index(str(p)) - 1] for p in (a, b)] == ["--path", "--path"]


@pytest.mark.parametrize(
    "readme,expected_rc", [("Run the pipeline.\n", 0), ("See capsule-1234567.\n", 1)]
)
def test_make_check_leaks_scans_a_staged_project(tmp_path, readme, expected_rc):
    # Arrange: a neutral project dir as the runner would mount it
    project = tmp_path / "p1"
    project.mkdir()
    (project / "questions.json").write_text(
        '[{"id": "q1", "question": "Report the value."}]'
    )
    (project / "README.md").write_text(readme)
    # staged skills need the runner image; the repo's own files are still scanned
    argv = [*_check_leaks_lint_argv(str(project)), "--no-staged-skills"]
    # Act
    proc = subprocess.run(argv, capture_output=True, text=True, env=child_env())
    # Assert
    assert proc.returncode == expected_rc, proc.stdout


@pytest.mark.parametrize("name", ["analysis.ipynb", "run.R", "table.tsv", "run"])
def test_staged_project_files_are_scanned_whatever_their_suffix(tmp_path, name):
    # Arrange: the solver sees every file of a staged project, notebooks included
    project = tmp_path / "p1"
    (project / "code").mkdir(parents=True)
    (project / "code" / name).write_text('{"source": ["# from capsule-1234567"]}\n')
    # Act
    leaks = lint_mod.lint(tmp_path, include_staged_skills=False, extra_paths=[project])
    # Assert
    assert [(Path(lk.path).name, lk.rule) for lk in leaks] == [(name, "capsule-id")]


@pytest.mark.parametrize(
    "rel",
    [
        "CapsuleData-0a1b2c3d-1111-2222-3333-444455556666/table.csv",
        "notebooks/CapsuleNotebook-fbe0e950-aaaa-bbbb-cccc-ddddeeeeffff.ipynb",
        "capsule-1234567/run.sh",
    ],
)
def test_staged_project_path_names_are_scanned(tmp_path, rel):
    # Arrange: an archive id survives only in a directory or file NAME
    project = tmp_path / "p1"
    (project / rel).parent.mkdir(parents=True)
    (project / rel).write_text("x = 1\n")
    # Act
    leaks = lint_mod.lint(tmp_path, include_staged_skills=False, extra_paths=[project])
    # Assert
    assert {(lk.rule, lk.where.split(":")[0]) for lk in leaks} == {
        ("capsule-id", "name")
    }


@pytest.mark.parametrize(
    "text", ["image: capsule-environment:local\n", "see capsules/README.md\n"]
)
def test_capsule_id_rule_ignores_generic_capsule_words(text):
    # Arrange
    path = "x.md"
    # Act
    leaks = list(lint_mod.scan_text(text, path))
    # Assert
    assert leaks == []


def test_staged_project_binary_files_are_skipped(tmp_path):
    # Arrange: a binary payload that does not decode as text
    project = tmp_path / "p1"
    project.mkdir()
    (project / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe capsule-1234567")
    # Act
    leaks = lint_mod.lint(tmp_path, include_staged_skills=False, extra_paths=[project])
    # Assert
    assert leaks == []


# ---------------------------------------------------------------------------
# Skill staging from INSTALLED packages
# ---------------------------------------------------------------------------


def _require_installed():
    try:
        for name in stage_mod.SKILL_SOURCES:
            stage_mod.resolve_skill_source(name)
    except stage_mod.SkillSourceMissing as exc:
        pytest.skip(f"skill source package not installed here: {exc}")


def test_stage_copies_each_installed_skill_byte_for_byte(tmp_path):
    # Arrange
    _require_installed()
    # Act
    stage_mod.stage(tmp_path)
    # Assert
    mismatched = [
        name
        for name in stage_mod.SKILL_SOURCES
        if (tmp_path / name / "SKILL.md").read_bytes()
        != (stage_mod.resolve_skill_source(name)[0] / "SKILL.md").read_bytes()
    ]
    assert mismatched == []


def test_stage_removes_stale_files_from_a_previous_copy(tmp_path):
    # Arrange
    _require_installed()
    stale = tmp_path / "scitexification" / "STALE.md"
    stale.parent.mkdir()
    stale.write_text("old copy\n")
    # Act
    stage_mod.stage(tmp_path)
    # Assert
    assert not stale.exists()


_GHOST_SOURCES = {"ghost": ("no_such_pkg_xyz", "no-such-pkg", "_skills/ghost")}


def test_stage_fails_loud_when_a_source_package_is_missing(tmp_path):
    # Arrange: a real, unresolvable import name passed in (no stubbing).
    dest = tmp_path / "dest"
    # Act
    call = lambda: stage_mod.stage(dest, _GHOST_SOURCES)
    # Assert
    with pytest.raises(stage_mod.SkillSourceMissing):
        call()


def test_stage_leaves_dest_untouched_when_a_source_package_is_missing(tmp_path):
    # Arrange
    dest = tmp_path / "dest"
    # Act
    try:
        stage_mod.stage(dest, _GHOST_SOURCES)
    except stage_mod.SkillSourceMissing:
        pass
    # Assert
    assert not dest.exists()


# KNOWN UPSTREAM LEAKS — not fixable in this repo (scitex-dev and
# scitex-clew are edited in their own repos). The installed scitex-dev
# 06_scitexification SKILL.md names this project; the installed scitex-clew
# skill names a benchmark. The launcher's leak lint therefore REFUSES local
# launches until those packages are fixed (or CLEW_SKIP_LEAK_LINT=1 is set
# deliberately). This test pins the exact known set: when upstream is
# cleaned (or a new leak appears) it fails, and this constant must be
# updated consciously.
#
# 2026-11-18: EMPTY. Upstream is clean at the pinned solver-image stack
# (requirements-dev.lock: scitex-clew 0.24.3, scitex-dev 0.63.0): neither
# 21_agentic-reasoning.md nor the scitexification SKILL.md names a benchmark
# or this project any more. The two entries pinned here were measured on the
# stale host stack (clew 0.17 / dev 0.62.x).
KNOWN_UPSTREAM_LEAKS: set[tuple[str, str]] = set()


def test_installed_package_skills_leak_only_the_known_upstream_terms(tmp_path):
    # Arrange
    _require_installed()
    stage_mod.stage(tmp_path)
    # Act
    found = {
        (leak.path, leak.rule)
        for p in sorted(tmp_path.rglob("*.md"))
        for leak in lint_mod.scan_text(p.read_text(), str(p.relative_to(tmp_path)))
    }
    # Assert
    assert found == KNOWN_UPSTREAM_LEAKS
