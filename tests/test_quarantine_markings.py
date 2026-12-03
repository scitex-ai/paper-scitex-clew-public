"""Regression guard for the prod_haiku60 cohort-A quarantine markers.

Background:
    The 2026-06-09 prod_haiku60 cohort-A run leaked the answer files
    (results/log_evaluate.txt etc.) into the agent's read scope because
    pilot_haiku/runner.py was not SAC-isolated. Evidence:
    /tmp/clew-bc-leak-scan/REPORT.md.

    Lead approved (msg a1ee0d61...) NON-DESTRUCTIVE marking: each
    affected claims.json + summary.json carries a top-level
    ``_quarantine`` block flagging the data as DEPRECATED while
    preserving the original payload for audit trail.

    This test prevents accidental regression of those markers, wherever a
    local copy exists. Since 2026-12-03 the runs are untracked (they reproduce
    answer files), so CI checks that they stay out of the index.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CAPSULE_GLOB = "runs/prod_haiku60/A/claude-haiku-4-5/capsule-*"


def _quarantined_capsules() -> list[Path]:
    return sorted(REPO_ROOT.glob(CAPSULE_GLOB))


@pytest.fixture(scope="module")
def capsules() -> list[Path]:
    return _quarantined_capsules()


@pytest.fixture(scope="module")
def capsule_ids(capsules) -> list[str]:
    return [c.name for c in capsules]


def test_quarantined_runs_are_not_tracked():
    """The quarantined runs stay out of the index (and so out of the public mirror).

    Since 2026-12-03 runs/prod_haiku60/ is untracked and gitignored: the
    files remain on disk where they were produced, and the marker tests
    below still check every local copy.
    """
    # Arrange
    cmd = ["git", "-C", str(REPO_ROOT), "ls-files", "--", "runs/prod_haiku60"]
    # Act
    tracked = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.split()
    # Assert
    assert tracked == []


@pytest.mark.parametrize(
    "capsule_dir",
    _quarantined_capsules(),
    ids=lambda p: p.name,
)
def test_claims_json_has_quarantine_status_deprecated(capsule_dir: Path):
    """Each capsule's claims.json carries _quarantine.status == 'DEPRECATED'."""
    # Arrange
    path = capsule_dir / "claims.json"
    # Act
    data = json.loads(path.read_text(encoding="utf-8"))
    # Assert
    assert (
        isinstance(data, dict)
        and "_quarantine" in data
        and data["_quarantine"].get("status") == "DEPRECATED"
    ), f"{path.relative_to(REPO_ROOT)} :: missing _quarantine.status=DEPRECATED"


@pytest.mark.parametrize(
    "capsule_dir",
    _quarantined_capsules(),
    ids=lambda p: p.name,
)
def test_summary_json_has_quarantine_status_deprecated(capsule_dir: Path):
    """Each capsule's summary.json carries _quarantine.status == 'DEPRECATED'."""
    # Arrange
    path = capsule_dir / "summary.json"
    # Act
    data = json.loads(path.read_text(encoding="utf-8"))
    # Assert
    assert (
        isinstance(data, dict)
        and "_quarantine" in data
        and data["_quarantine"].get("status") == "DEPRECATED"
    ), f"{path.relative_to(REPO_ROOT)} :: missing _quarantine.status=DEPRECATED"


@pytest.mark.parametrize(
    "capsule_dir",
    _quarantined_capsules(),
    ids=lambda p: p.name,
)
def test_claims_json_quarantine_block_references_pr_121(capsule_dir: Path):
    """The quarantine block must link to the harness-fix PR for unblock."""
    # Arrange
    path = capsule_dir / "claims.json"
    # Act
    block = json.loads(path.read_text(encoding="utf-8"))["_quarantine"]
    # Assert
    assert block.get("blocked_by_pr") == 121, (
        f"{path.relative_to(REPO_ROOT)} :: blocked_by_pr != 121"
    )


@pytest.mark.parametrize(
    "capsule_dir",
    _quarantined_capsules(),
    ids=lambda p: p.name,
)
def test_claims_json_original_claims_payload_preserved(capsule_dir: Path):
    """The original 'claims' payload must still be present (non-destructive)."""
    # Arrange
    path = capsule_dir / "claims.json"
    # Act
    data = json.loads(path.read_text(encoding="utf-8"))
    # Assert
    assert (
        "claims" in data
        and isinstance(data["claims"], list)
        and len(data["claims"]) > 0
    ), f"{path.relative_to(REPO_ROOT)} :: original 'claims' list missing or empty"
