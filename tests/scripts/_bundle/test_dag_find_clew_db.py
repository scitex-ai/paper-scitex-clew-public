#!/usr/bin/env python3
"""Tests for scripts/_bundle/_dag.py::find_clew_db.

The bundle-side resolver must accept the canonical
``.scitex/clew/runtime/clew.db`` (scitex-clew >=0.10, fleet
``.scitex/<pkg>/runtime/<pkg>.db`` convention) in addition to the
legacy ``db.sqlite`` / flat layouts. Job 27068827 evidence: the solver
wrote ``runtime/clew.db``; a resolver that only knows ``db.sqlite``
reports a false ``no_clew_db`` for a capsule whose DAG store exists.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DAG_PATH = REPO_ROOT / "scripts" / "_bundle" / "_dag.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("_bundle_dag", str(DAG_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DAG = _load_module()


def _write(capsule: Path, rel: str, size: int = 512) -> Path:
    p = capsule / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    return p


def test_canonical_runtime_clew_db_resolved(tmp_path):
    # Arrange
    db = _write(tmp_path, ".scitex/clew/runtime/clew.db")
    # Act
    found = DAG.find_clew_db(tmp_path)
    # Assert
    assert found == db


def test_canonical_preferred_over_all_legacy_names(tmp_path):
    # Arrange
    canonical = _write(tmp_path, ".scitex/clew/runtime/clew.db")
    _write(tmp_path, ".scitex/clew/runtime/db.sqlite")
    _write(tmp_path, ".scitex/clew/clew.db")
    _write(tmp_path, ".scitex/clew/db.sqlite")
    # Act
    found = DAG.find_clew_db(tmp_path)
    # Assert
    assert found == canonical


def test_legacy_flat_db_sqlite_still_resolved(tmp_path):
    # Arrange
    legacy = _write(tmp_path, ".scitex/clew/db.sqlite")
    # Act
    found = DAG.find_clew_db(tmp_path)
    # Assert
    assert found == legacy


def test_empty_file_treated_as_missing(tmp_path):
    # Arrange
    _write(tmp_path, ".scitex/clew/runtime/clew.db", size=0)
    # Act
    found = DAG.find_clew_db(tmp_path)
    # Assert
    assert found is None


def test_absent_returns_none(tmp_path):
    # Arrange: nothing written under the capsule dir
    capsule = tmp_path
    # Act
    found = DAG.find_clew_db(capsule)
    # Assert
    assert found is None


# EOF
