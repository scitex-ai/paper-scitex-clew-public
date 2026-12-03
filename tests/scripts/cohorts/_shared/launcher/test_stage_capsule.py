"""Tests for ``scripts/cohorts/_shared/launcher/stage_capsule.py``.

The staging script produces a leak-stripped copy of a CORE-Bench
capsule that the cohort launcher binds at ``/input``. These tests
exercise the exclude logic on a hand-built fixture capsule mirroring
the real upstream layout (results/ + code/dump/{log_evaluate,
pred_label}.txt) without needing the 1.9 GB tarball.

Real-collaborator policy (STX-NM002): no ``monkeypatch``. The
production code exposes ``use_rsync=False`` for the Python fallback
path so tests can drive it without rewriting internals.

Lead-learnings/14, 2026-06-11.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_LAUNCHER_DIR = (
    Path(__file__).resolve().parents[5] / "scripts" / "cohorts" / "_shared" / "launcher"
)
if str(_LAUNCHER_DIR) not in sys.path:
    sys.path.insert(0, str(_LAUNCHER_DIR))

import stage_capsule as SC

# ---------------------------------------------------------------------
# Shared fixture
# ---------------------------------------------------------------------


def _make_repo_root(tmp_path: Path) -> Path:
    """Build a fake repo_root with one leaky capsule for cohort A.

    Mirrors the real CORE-Bench upstream layout closely enough that
    the validator's leak-pattern set (results/ + code/{dump,cache,
    _internal}/{log_evaluate.txt, log_predict.txt, pred_label.txt,
    _evaluate*, _predict*}) hits every branch.
    """
    repo = tmp_path / "repo"
    # The canonical capsule root comes from spec/_config (the SSoT the
    # staging script reads); since f814491 that is the modern for_solver
    # layout, no longer data/cohort_a_corebench/src/capsules_extracted.
    cap = repo / SC._get_cohort("A").capsule_root_rel / "capsule-0000001"
    (cap / "code" / "dump").mkdir(parents=True)
    (cap / "code" / "cache").mkdir()
    (cap / "code" / "_internal").mkdir()
    (cap / "data").mkdir()
    (cap / "results" / "classification").mkdir(parents=True)

    (cap / "REPRODUCING.md").write_text("# repro\n")
    (cap / "code" / "evaluate.py").write_text("# code\n")
    (cap / "code" / "dump" / "shape_names.txt").write_text("airplane\n")
    (cap / "data" / "ply_data.h5").write_bytes(b"\x00" * 16)

    (cap / "code" / "dump" / "log_evaluate.txt").write_text("eval mean loss\n")
    (cap / "code" / "dump" / "log_predict.txt").write_text("pred log\n")
    (cap / "code" / "dump" / "pred_label.txt").write_text("4, 4\n0, 0\n")
    (cap / "code" / "dump" / "_evaluate_extra.json").write_text("{}\n")
    (cap / "code" / "dump" / "_predict_v2.npz").write_bytes(b"\x00" * 4)
    (cap / "code" / "cache" / "log_evaluate.txt").write_text("cache\n")
    (cap / "code" / "_internal" / "_predict_internal.bin").write_bytes(b"\x00")
    (cap / "results" / "classification" / "log_evaluate.txt").write_text("leak\n")
    (cap / "results" / "classification" / "pred_label.txt").write_text("leak\n")
    return repo


def _stage_default(tmp_path: Path) -> Path:
    """Run staging in Python-fallback mode and return the staged dir."""
    return SC.stage(
        repo_root=_make_repo_root(tmp_path),
        cohort="A",
        capsule_id="capsule-0000001",
        stage_root=tmp_path / "stage",
        use_rsync=False,
    )


def _validator_module():
    spec_dir = (
        Path(__file__).resolve().parents[5] / "scripts" / "cohorts" / "_shared" / "spec"
    )
    if str(spec_dir) not in sys.path:
        sys.path.insert(0, str(spec_dir))
    import _capsule_structure as CS  # noqa: WPS433

    return CS


# ---------------------------------------------------------------------
# stage() — staged-path shape
# ---------------------------------------------------------------------


def test_stage_returns_path_under_per_cohort_subdir(tmp_path):
    # Arrange
    stage_root = tmp_path / "stage"
    repo = _make_repo_root(tmp_path)
    # Act
    got = SC.stage(
        repo_root=repo,
        cohort="A",
        capsule_id="capsule-0000001",
        stage_root=stage_root,
        use_rsync=False,
    )
    # Assert
    assert got == stage_root / "A" / "capsule-0000001"


def test_stage_returns_existing_directory(tmp_path):
    # Arrange
    # (no extra arrangement beyond the shared helper.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert staged.is_dir()


# ---------------------------------------------------------------------
# stage() — results/ subtree stripped
# ---------------------------------------------------------------------


def test_stage_drops_top_level_results_subtree(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert not (staged / "results").exists()


# ---------------------------------------------------------------------
# stage() — code/dump/ leak files stripped (one assert each)
# ---------------------------------------------------------------------


def test_stage_drops_code_dump_log_evaluate(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert not (staged / "code" / "dump" / "log_evaluate.txt").exists()


def test_stage_drops_code_dump_log_predict(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert not (staged / "code" / "dump" / "log_predict.txt").exists()


def test_stage_drops_code_dump_pred_label(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert not (staged / "code" / "dump" / "pred_label.txt").exists()


def test_stage_drops_code_dump_underscore_evaluate_prefix(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert not (staged / "code" / "dump" / "_evaluate_extra.json").exists()


def test_stage_drops_code_dump_underscore_predict_prefix(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert not (staged / "code" / "dump" / "_predict_v2.npz").exists()


# ---------------------------------------------------------------------
# stage() — code/cache/ + code/_internal/ leak files stripped
# ---------------------------------------------------------------------


def test_stage_drops_code_cache_log_evaluate(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert not (staged / "code" / "cache" / "log_evaluate.txt").exists()


def test_stage_drops_code_internal_underscore_predict(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert not (staged / "code" / "_internal" / "_predict_internal.bin").exists()


# ---------------------------------------------------------------------
# stage() — legit input files preserved (one assert each)
# ---------------------------------------------------------------------


def test_stage_preserves_reproducing_md(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert (staged / "REPRODUCING.md").exists()


def test_stage_preserves_code_evaluate_py(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert (staged / "code" / "evaluate.py").exists()


def test_stage_preserves_data_h5(tmp_path):
    # Arrange
    # (shared helper builds the leaky fixture.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert (staged / "data" / "ply_data.h5").exists()


def test_stage_preserves_shape_names_under_dump(tmp_path):
    # Arrange
    # (shape_names.txt is class metadata, not an answer file.)
    # Act
    staged = _stage_default(tmp_path)
    # Assert
    assert (staged / "code" / "dump" / "shape_names.txt").exists()


# ---------------------------------------------------------------------
# Idempotency on re-stage
# ---------------------------------------------------------------------


def test_stage_wipes_stale_files_on_rerun(tmp_path):
    # Arrange — stage once, plant stray junk, re-stage.
    repo = _make_repo_root(tmp_path)
    stage_root = tmp_path / "stage"
    SC.stage(
        repo_root=repo,
        cohort="A",
        capsule_id="capsule-0000001",
        stage_root=stage_root,
        use_rsync=False,
    )
    stale = stage_root / "A" / "capsule-0000001" / "stale-junk.txt"
    stale.write_text("leftover")
    # Act
    SC.stage(
        repo_root=repo,
        cohort="A",
        capsule_id="capsule-0000001",
        stage_root=stage_root,
        use_rsync=False,
    )
    # Assert
    assert not stale.exists()


# ---------------------------------------------------------------------
# Failure modes
# ---------------------------------------------------------------------


def test_unknown_cohort_raises_systemexit(tmp_path):
    # Arrange
    repo = _make_repo_root(tmp_path)
    # Act
    invoke = lambda: SC.stage(
        repo_root=repo,
        cohort="Z",
        capsule_id="capsule-0000001",
        stage_root=tmp_path / "stage",
        use_rsync=False,
    )
    # Assert
    with pytest.raises(SystemExit, match=r"unknown cohort"):
        invoke()


def test_missing_canonical_capsule_raises_systemexit(tmp_path):
    # Arrange
    repo = tmp_path / "repo"
    (repo / "data" / "cohort_a_corebench" / "src" / "capsules_extracted").mkdir(
        parents=True,
    )
    # Act
    invoke = lambda: SC.stage(
        repo_root=repo,
        cohort="A",
        capsule_id="capsule-9999999",
        stage_root=tmp_path / "stage",
        use_rsync=False,
    )
    # Assert
    with pytest.raises(SystemExit, match=r"canonical capsule not found"):
        invoke()


@pytest.mark.skipif(
    SC.shutil.which("rsync") is not None,
    reason="rsync is installed; cannot exercise the missing-rsync failure branch.",
)
def test_rsync_unavailable_when_forced_raises_systemexit(tmp_path):
    # Arrange — container under test does not ship rsync; forcing
    # use_rsync=True exercises the explicit-failure path.
    repo = _make_repo_root(tmp_path)
    # Act
    invoke = lambda: SC.stage(
        repo_root=repo,
        cohort="A",
        capsule_id="capsule-0000001",
        stage_root=tmp_path / "stage",
        use_rsync=True,
    )
    # Assert
    with pytest.raises(SystemExit):
        invoke()


# ---------------------------------------------------------------------
# Exclude list mirrors the validator's SSoT
# ---------------------------------------------------------------------


def test_excludes_mention_results_top_level():
    # Arrange
    # (no per-test arrangement.)
    # Act
    excludes = SC._build_rsync_excludes()
    # Assert
    assert "--exclude=/results/" in excludes


def test_excludes_mention_each_validator_leak_name():
    # Arrange
    CS = _validator_module()
    expected = {
        f"--exclude=/code/{sub}/{name}"
        for sub in CS._CODE_COPY_DIRS
        for name in CS._CODE_COPY_NAMES
    }
    # Act
    missing = expected - set(SC._build_rsync_excludes())
    # Assert
    assert missing == set(), f"exclude list missing: {sorted(missing)}"


def test_excludes_mention_each_validator_leak_prefix():
    # Arrange
    CS = _validator_module()
    expected = {
        f"--exclude=/code/{sub}/{pref}*"
        for sub in CS._CODE_COPY_DIRS
        for pref in CS._CODE_COPY_PREFIXES
    }
    # Act
    missing = expected - set(SC._build_rsync_excludes())
    # Assert
    assert missing == set(), f"prefix-exclude list missing: {sorted(missing)}"
