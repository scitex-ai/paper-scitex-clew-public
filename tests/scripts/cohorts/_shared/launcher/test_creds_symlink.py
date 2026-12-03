# tests/scripts/cohorts/_shared/launcher/test_creds_symlink.py
"""
Tests for the per-task creds-copy block in spartan_array.sbatch.

Background (lead infra 2026-06-11, refined later same day):
The .sbatch creates an isolated $HOME at $CLEW_PUNIM_ROOT/home for each
SLURM array task. Within that home, .claude/.credentials.json must be a
REAL file mirroring /home/$USER/.claude/.credentials.json (the cron-
refreshed live host cred). The original (PR #124) used `ln -sfn` so the
cron rotation would appear transparently, but the symlink dangled across
the nested apptainer SIF boundary (host /home/$USER/.claude was not
bound there) — `cred_file.is_file()` returned False inside the SIF, SAC
fell through to the SAC_ANTHROPIC_API_KEY env path, and the SDK got the
oat01 OAuth token sent as X-Api-Key → Anthropic 401. PR #126 (jobid
26001387 root-cause fix) replaced `ln -sfn` with `cp -Lf` so the cred
is a REAL file inside the task home (and apptainer can see it from the
SIF). Cron freshness preserved by re-cp'ing at every array task start
(cron interval << array iteration interval).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
from scripts._shared._subenv import child_env

REPO_ROOT = Path(__file__).resolve().parents[5]
SBATCH = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "launcher" / "spartan_array.sbatch"


# ----------------------------------------------------------------------
# Static-source guards: regression tests that protect the .sbatch text
# from accidental removal of the symlink block.
# ----------------------------------------------------------------------


def test_sbatch_file_present():
    # Arrange
    target = SBATCH
    # Act
    exists = target.is_file()
    # Assert
    assert exists, f"missing: {target}"


def test_sbatch_syntax_clean():
    # Arrange
    cmd = ["bash", "-n", str(SBATCH)]
    # Act
    result = subprocess.run(cmd, capture_output=True, text=True, env=child_env())
    # Assert
    assert result.returncode == 0, (
        f"bash -n on {SBATCH} returned rc={result.returncode}\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )


@pytest.fixture
def sbatch_source() -> str:
    """The raw text of spartan_array.sbatch, read once per test that needs it."""
    return SBATCH.read_text()


def test_sbatch_exports_home_to_per_task_root(sbatch_source):
    # Arrange
    pattern = r'export\s+HOME=\"?\$\{CLEW_PUNIM_ROOT\}/home\"?'
    # Act
    match = re.search(pattern, sbatch_source)
    # Assert
    assert match is not None, "expected `export HOME=${CLEW_PUNIM_ROOT}/home`"


def test_sbatch_makes_claude_dir_in_home(sbatch_source):
    # Arrange
    needle = 'mkdir -p "${HOME}/.claude"'
    # Act
    present = needle in sbatch_source
    # Assert
    assert present, f"expected `{needle}` in the .sbatch"


def test_sbatch_runs_cp_lf_for_credentials(sbatch_source):
    # Arrange
    pattern = (
        r'cp -Lf[^"\n]*"\$\{HOST_CRED_PATH\}"[^"\n]*'
        r'"\$\{HOME\}/\.claude/\.credentials\.json"'
    )
    # Act
    match = re.search(pattern, sbatch_source)
    # Assert
    assert match is not None, (
        "expected `cp -Lf \"${HOST_CRED_PATH}\" \"${HOME}/.claude/.credentials.json\"` "
        "(replaces the PR #124 `ln -sfn` symlink — see module docstring)"
    )


def test_sbatch_chmods_cred_to_600_after_copy(sbatch_source):
    # Arrange — the host file is 0600 and apptainer's nested SDK reads
    # the file via os.open; matching mode keeps the cohort happy and
    # prevents accidental group/other readability on shared homes.
    needle = 'chmod 600 "${HOME}/.claude/.credentials.json"'
    # Act
    present = needle in sbatch_source
    # Assert
    assert present, f"expected `{needle}` in the .sbatch"


def test_sbatch_host_cred_path_uses_user_env(sbatch_source):
    # Arrange
    needle = 'HOST_CRED_PATH="/home/${HOST_CRED_USER}/.claude/.credentials.json"'
    # Act
    present = needle in sbatch_source
    # Assert
    assert present, f"expected `{needle}` in the .sbatch"


# ----------------------------------------------------------------------
# Runtime behaviour: drive the extracted snippet in a bash subshell and
# confirm the symlink lands at the right path with the right target.
# ----------------------------------------------------------------------


def _seed_fake_host_creds(tmp_path: Path) -> tuple[Path, Path, str]:
    """Lay out a fake host home with a cred file, return (host_root, host_creds_real, fake_user)."""
    fake_user = "fakeuser"
    fake_home_root = tmp_path / "fakehomes"
    fake_user_home = fake_home_root / "home" / fake_user
    (fake_user_home / ".claude").mkdir(parents=True, exist_ok=True)
    host_creds_real = tmp_path / "host_creds_realfile.json"
    host_creds_real.write_text('{"accessToken":"sk-ant-test"}')
    # Mirror what Spartan has: the user-home cred file IS the real file.
    fake_user_creds = fake_user_home / ".claude" / ".credentials.json"
    fake_user_creds.symlink_to(host_creds_real)
    return fake_home_root, host_creds_real, fake_user


def _run_cp_snippet(
    tmp: Path, fake_home_root: Path, fake_user: str, task_idx: int = 7
) -> Path:
    """Run the per-task creds-copy snippet from the .sbatch in sandboxed bash."""
    task_root = tmp / "runtime" / f"task-{task_idx}"
    task_root.mkdir(parents=True, exist_ok=True)
    # Mirror the per-task creds block of spartan_array.sbatch, with
    # /home rebased onto the tmp tree so the test does not need a
    # real /home/fakeuser path.
    snippet = f"""
set -euo pipefail
CLEW_PUNIM_ROOT="{task_root}"
mkdir -p "${{CLEW_PUNIM_ROOT}}/home"
export HOME="${{CLEW_PUNIM_ROOT}}/home"
HOST_CRED_USER="{fake_user}"
HOST_CRED_PATH="{fake_home_root}/home/${{HOST_CRED_USER}}/.claude/.credentials.json"
mkdir -p "${{HOME}}/.claude"
if [ -f "${{HOST_CRED_PATH}}" ]; then
    rm -f "${{HOME}}/.claude/.credentials.json"
    cp -Lf "${{HOST_CRED_PATH}}" "${{HOME}}/.claude/.credentials.json"
    chmod 600 "${{HOME}}/.claude/.credentials.json"
fi
"""
    result = subprocess.run(["bash", "-c", snippet], capture_output=True, text=True, env=child_env())
    assert result.returncode == 0, (
        f"snippet failed: rc={result.returncode}\nstderr: {result.stderr}"
    )
    return task_root / "home" / ".claude" / ".credentials.json"


def test_cp_creates_a_regular_file(tmp_path):
    # Arrange
    fake_home_root, _host_creds, fake_user = _seed_fake_host_creds(tmp_path)
    # Act
    per_task = _run_cp_snippet(tmp_path, fake_home_root, fake_user)
    # Assert — cp -Lf with no source symlink yields a real file.
    assert per_task.is_file() and not per_task.is_symlink(), (
        f"{per_task} should be a real file, not a symlink"
    )


def test_cp_copies_live_host_cred_content(tmp_path):
    # Arrange
    fake_home_root, host_creds, fake_user = _seed_fake_host_creds(tmp_path)
    # Act
    per_task = _run_cp_snippet(tmp_path, fake_home_root, fake_user)
    # Assert — the cp -Lf deref'd the host-side symlink to the real
    # content, so the bytes should match the host's real file.
    assert per_task.read_text() == host_creds.read_text()


def test_cp_sets_mode_to_600(tmp_path):
    # Arrange
    fake_home_root, _host_creds, fake_user = _seed_fake_host_creds(tmp_path)
    # Act
    per_task = _run_cp_snippet(tmp_path, fake_home_root, fake_user)
    # Assert
    mode = per_task.stat().st_mode & 0o777
    assert mode == 0o600, f"expected mode 0600, got {oct(mode)}"


def test_cp_rerun_does_not_error(tmp_path):
    # Arrange
    fake_home_root, _host_creds, fake_user = _seed_fake_host_creds(tmp_path)
    _run_cp_snippet(tmp_path, fake_home_root, fake_user)
    # Act
    per_task_2 = _run_cp_snippet(tmp_path, fake_home_root, fake_user)
    # Assert
    assert per_task_2.is_file()


def test_cp_rerun_keeps_correct_content(tmp_path):
    # Arrange
    fake_home_root, host_creds, fake_user = _seed_fake_host_creds(tmp_path)
    _run_cp_snippet(tmp_path, fake_home_root, fake_user)
    # Act
    per_task_2 = _run_cp_snippet(tmp_path, fake_home_root, fake_user)
    # Assert
    assert per_task_2.read_text() == host_creds.read_text()
