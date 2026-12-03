"""The build resolves its root from the Makefile, never from the cwd.

* ``make -f <repo>/Makefile`` from an unrelated directory plans every command
  against ``<repo>`` (dry run: nothing is compiled, no store is opened).
* ``scripts/make/checkout-guard.sh`` refuses a build of one worktree started
  from inside a different worktree of the same repository, and allows the
  same checkout, a subdirectory of it, a cwd outside git and an unrelated
  repository. Checked on disposable git repositories under ``tmp_path``.
* ``make compile`` runs that guard before anything else.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from scripts._shared._subenv import child_env

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / "scripts" / "make" / "checkout-guard.sh"
PRIVATE_DSN = "postgresql://ywatanabe__cli@/paper_scitex_clew?host=/run/user/1000/stxpg&port=55999"
GIT_ID = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]


def _run(argv, cwd, extra=None):
    return subprocess.run(
        argv, cwd=cwd, env=child_env(extra=extra or {}),
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip


def _git(*args, cwd):
    proc = _run(["git", *GIT_ID, *args], cwd)
    assert proc.returncode == 0, proc.stderr
    return proc


def _repo_with_worktree(base: Path, files: dict[str, Path] | None = None):
    """A repo ``main`` (holding ``files``) with a linked worktree ``wt``."""
    main = base / "main"
    main.mkdir(parents=True)
    _git("init", "-q", "-b", "trunk", cwd=main)
    for rel, src in (files or {}).items():
        dst = main / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    (main / "README").write_text("x\n")
    _git("add", "-A", cwd=main)
    _git("commit", "-q", "-m", "init", cwd=main)
    wt = base / "wt"
    _git("worktree", "add", "-q", "-b", "topic", str(wt), cwd=main)
    return main, wt


def _guard(root, cwd):
    return _run(["bash", str(GUARD), str(root), str(cwd)], cwd)


# ---- root resolution -----------------------------------------------------


@pytest.mark.parametrize("target", ["compile", "register-claims", "check-pdf"])
def test_make_plans_against_the_makefile_root_from_an_unrelated_cwd(tmp_path, target):
    # Arrange
    cwd = tmp_path
    # Act
    proc = _run(
        ["make", "--no-print-directory", "-n", "-f", str(REPO / "Makefile"), target],
        cwd, extra={"SCITEX_STORE_DSN": PRIVATE_DSN},
    )  # fmt: skip
    # Assert
    assert proc.returncode == 0 and f"cd {REPO} &&" in proc.stdout, (
        proc.stdout,
        proc.stderr,
    )


def test_compile_names_the_writer_project_root_explicitly(tmp_path):
    # Arrange
    paper = REPO / "paper"
    # Act
    proc = _run(
        ["make", "--no-print-directory", "-n", "-f", str(REPO / "Makefile"), "compile"],
        tmp_path, extra={"SCITEX_STORE_DSN": PRIVATE_DSN, "PROJECT_ROOT": "/elsewhere"},
    )  # fmt: skip
    # Assert
    assert (
        f"-p='{paper}'" in proc.stdout and f"PROJECT_ROOT='{paper}'" in proc.stdout
    ), (
        proc.stdout,
        proc.stderr,
    )


def test_make_does_not_pass_bash_env_to_recipes(tmp_path):
    # Arrange
    hook = tmp_path / "bash_env.sh"
    hook.write_text("echo BASH_ENV_SOURCED\n")
    # Act
    proc = _run(
        ["make", "--no-print-directory", "-f", str(REPO / "Makefile"), "extract"],
        tmp_path, extra={"BASH_ENV": str(hook)},
    )  # fmt: skip
    # Assert
    assert proc.returncode == 0 and "BASH_ENV_SOURCED" not in proc.stdout + proc.stderr


def _planned_snapshot(makefile: Path, cwd: Path) -> str:
    """The BUILD_SNAPSHOT path that ``make -n compile`` plans for ``makefile``."""
    proc = _run(
        ["make", "--no-print-directory", "-n", "-f", str(makefile), "compile"],
        cwd, extra={"SCITEX_STORE_DSN": PRIVATE_DSN},
    )  # fmt: skip
    for line in proc.stdout.splitlines():
        if "scripts._enforce build-snapshot" in line:
            return line.rsplit(" ", 1)[-1]
    return f"<no build-snapshot line: {proc.stdout[-500:]} {proc.stderr[-500:]}>"


def test_compile_keeps_its_build_snapshot_inside_the_checkout(tmp_path):
    # Arrange
    expected = f"{REPO}/GITIGNORED/build-snapshot.json"
    # Act
    planned = _planned_snapshot(REPO / "Makefile", tmp_path)
    # Assert
    assert planned == expected, planned


def test_two_checkouts_plan_different_build_snapshots(tmp_path):
    # Arrange: one Makefile copied into two disposable checkouts, which
    # previously shared one /tmp snapshot and could overwrite each other's.
    files = {"Makefile": REPO / "Makefile", "scripts/make/checkout-guard.sh": GUARD}
    main, wt = _repo_with_worktree(tmp_path, files)
    # Act
    paths = {_planned_snapshot(root / "Makefile", root) for root in (main, wt)}
    # Assert
    assert paths == {
        f"{main}/GITIGNORED/build-snapshot.json",
        f"{wt}/GITIGNORED/build-snapshot.json",
    }, paths


# ---- checkout guard ------------------------------------------------------


def test_guard_refuses_a_cwd_in_a_different_worktree_of_the_same_repo(tmp_path):
    # Arrange
    main, wt = _repo_with_worktree(tmp_path)
    # Act
    proc = _guard(main, wt)
    # Assert
    assert proc.returncode == 1 and f"different worktree: {wt}" in proc.stderr, (
        proc.stderr
    )


def test_guard_refuses_the_main_checkout_building_a_linked_worktree(tmp_path):
    # Arrange
    main, wt = _repo_with_worktree(tmp_path)
    # Act
    proc = _guard(wt, main)
    # Assert
    assert proc.returncode == 1 and "REFUSED" in proc.stderr, proc.stderr


def test_guard_refuses_a_worktree_nested_inside_the_main_checkout(tmp_path):
    # Arrange: the fleet layout, <main>/.worktrees/<wt>
    main, _ = _repo_with_worktree(tmp_path)
    nested = main / ".worktrees" / "agent"
    _git("worktree", "add", "-q", "-b", "agent", str(nested), cwd=main)
    # Act
    proc = _guard(nested, main)
    # Assert
    assert proc.returncode == 1 and "REFUSED" in proc.stderr, proc.stderr


@pytest.mark.parametrize("where", ["root", "subdir"])
def test_guard_allows_the_same_checkout(tmp_path, where):
    # Arrange
    main, _ = _repo_with_worktree(tmp_path)
    cwd = main if where == "root" else main / "sub"
    cwd.mkdir(exist_ok=True)
    # Act
    proc = _guard(main, cwd)
    # Assert
    assert proc.returncode == 0, proc.stderr


def test_guard_allows_a_cwd_outside_any_git_checkout(tmp_path):
    # Arrange
    main, _ = _repo_with_worktree(tmp_path / "repos")
    outside = tmp_path / "plain"
    outside.mkdir()
    # Act
    proc = _guard(main, outside)
    # Assert
    assert proc.returncode == 0, proc.stderr


def test_guard_allows_a_cwd_in_an_unrelated_repository(tmp_path):
    # Arrange
    main, _ = _repo_with_worktree(tmp_path / "a")
    other, _ = _repo_with_worktree(tmp_path / "b")
    # Act
    proc = _guard(main, other)
    # Assert
    assert proc.returncode == 0, proc.stderr


def test_guard_refuses_a_root_outside_any_git_checkout(tmp_path):
    # Arrange
    plain = tmp_path / "plain"
    plain.mkdir()
    # Act
    proc = _guard(plain, plain)
    # Assert
    assert proc.returncode == 1 and "REFUSED" in proc.stderr, proc.stderr


def test_make_compile_refuses_before_building_from_another_worktree(tmp_path):
    # Arrange: this repo's Makefile + guard in a disposable repo, invoked
    # with `make -f <main>/Makefile` while standing in its linked worktree.
    files = {"Makefile": REPO / "Makefile", "scripts/make/checkout-guard.sh": GUARD}
    main, wt = _repo_with_worktree(tmp_path, files)
    # Act
    proc = _run(
        ["make", "--no-print-directory", "-f", str(main / "Makefile"), "compile"],
        wt, extra={"SCITEX_STORE_DSN": PRIVATE_DSN},
    )  # fmt: skip
    # Assert
    refused = proc.returncode != 0 and "[checkout-guard] REFUSED" in proc.stderr
    assert refused and "build-snapshot" not in proc.stdout, (
        proc.stdout[-1_500:],
        proc.stderr[-1_500:],
    )
