"""scripts._sac_runner._driver.stage_project: the agent's worktree holds the
WHOLE project, also files the project's own .gitignore names.

Real git, real files; nothing is mocked.
"""

from __future__ import annotations

from pathlib import Path

from scripts._runner._files import manifest
from scripts._sac_runner._driver import stage_project


def _project(root: Path) -> Path:
    (root / "data").mkdir(parents=True)
    (root / "data" / "input.bin").write_bytes(b"\x00\x01")
    (root / "code").mkdir()
    (root / "code" / "run.py").write_text("print(1)\n")
    (root / ".gitignore").write_text("/data/\n")
    return root


def test_worktree_holds_inputs_the_projects_gitignore_names(tmp_path):
    # Arrange
    project = _project(tmp_path / "p")
    # Act
    wt, before = stage_project(project, None, tmp_path / "repo", tmp_path / "log.txt")
    # Assert
    assert ((wt / "data" / "input.bin").read_bytes(), "data/input.bin" in before) == (
        b"\x00\x01",
        True,
    )


def test_worktree_equals_the_project_plus_the_arm_file(tmp_path):
    # Arrange
    project = _project(tmp_path / "p")
    arm = tmp_path / "AGENTS.arm.md"
    arm.write_text("# rules\n")
    # Act
    _, before = stage_project(project, arm, tmp_path / "repo", tmp_path / "log.txt")
    # Assert
    got = {k: v for k, v in before.items() if k != ".git"}
    assert sorted(set(got) - set(manifest(project))) == ["AGENTS.md"]
