"""The project ``.envrc`` gives every process launched here a Cards identity.

Lesson 2026-11-27: ``.envrc`` exported only the retired names
``SCITEX_TODO_AGENT_ID`` / ``SCITEX_TODO_TASKS``. scitex-cards reads only
``SCITEX_CARDS_AGENT_ID`` (the retired name is not a fallback), so every
session started from a direnv shell here -- and every subagent or child
session that inherits its environment -- ran with no board identity and
could not attribute card work. ``SCITEX_TODO_TASKS`` named the retired YAML
store, which nothing reads any more; leaving it in invites a reader to think
the store is pinned by it.

The test sources the real ``.envrc`` in a clean shell (direnv's ``source_up``
stubbed out, explicit minimal environment -- never the caller's) and checks
the exported identity, so it tests what direnv actually applies rather than
the file's text.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENVRC = ROOT / ".envrc"

CANONICAL_ID = "SCITEX_CARDS_AGENT_ID"
RETIRED = ("SCITEX_TODO_AGENT_ID", "SCITEX_TODO_TASKS")


def _sourced(tmp_path: Path, name: str) -> str:
    """The value ``name`` has after sourcing ``.envrc`` in a clean bash."""
    script = (
        f'source_up() {{ :; }}\nsource "{ENVRC}"\nprintf %s "${{{name}-__UNSET__}}"\n'
    )
    result = subprocess.run(
        ["/bin/bash", "--noprofile", "--norc", "-c", script],
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return result.stdout


def test_envrc_exports_the_canonical_cards_identity(tmp_path):
    # Arrange
    expected = "paper-scitex-clew"
    # Act
    value = _sourced(tmp_path, CANONICAL_ID)
    # Assert
    assert value == expected


def test_envrc_exports_no_retired_store_or_identity_name(tmp_path):
    # Arrange
    names = RETIRED
    # Act
    values = {name: _sourced(tmp_path, name) for name in names}
    # Assert
    assert values == {name: "__UNSET__" for name in names}
