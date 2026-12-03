#!/usr/bin/env python3
"""Test that the pilot_haiku host-process escape hatch is permanently gone.

The runner.py + agent_loop.py in scripts/pilot_haiku/ ran the Claude
Agent SDK directly in the host process — bypassing apptainer and
exposing the entire capsule (including results/ ground truth) to the
agent. Removed 2026-06-10 (fix/capsule-isolation-harness).

This test pins that removal: a regression that re-adds either file
under any guise (e.g. ``runner.py.bak``, ``pilot_haiku_v2/runner.py``)
must fail loud so a reviewer notices.
"""

from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
PILOT_DIR = REPO_ROOT / "scripts" / "pilot_haiku"


def test_pilot_haiku_runner_py_removed():
    # Arrange
    runner = PILOT_DIR / "runner.py"
    # Act
    exists = runner.exists()
    # Assert
    assert not exists, (
        f"{runner!s} is back; the host-process escape hatch must "
        "stay deleted. See fix/capsule-isolation-harness PR."
    )


def test_pilot_haiku_agent_loop_py_removed():
    # Arrange
    agent_loop = PILOT_DIR / "agent_loop.py"
    # Act
    exists = agent_loop.exists()
    # Assert
    assert not exists, (
        f"{agent_loop!s} is back; the host-process escape hatch must "
        "stay deleted. See fix/capsule-isolation-harness PR."
    )


def test_pilot_haiku_dir_removed():
    # Arrange
    pilot_dir = PILOT_DIR
    # Act
    exists = pilot_dir.exists()
    # Assert
    assert not exists, (
        f"{pilot_dir!s} is back; the whole module was deleted. "
        "See fix/capsule-isolation-harness PR."
    )


# EOF
