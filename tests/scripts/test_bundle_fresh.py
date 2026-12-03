"""The evidence-bundle freshness check (docs/ENFORCEMENT.md, incident 10).

Each test builds a real checkout in ``tmp_path`` (a git repository with real
files, a real bundle and a real claim registry export) and runs the check
against it. No database, no clew CLI.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

import scitex_io

from scripts._enforce import _bundle_fresh
from scripts._enforce.__main__ import _hard
from scripts._enforce._common import read_source

SCRIPT = "scripts/paper/summarise_x.py"
INPUT = "config/X.yaml"
OUTPUT = "data/paper_x/summary.json"
RUN_ID = "2026Y-11M-28D-10h00m00s_AbCd"
NEWER_RUN = "2026Y-11M-28D-11h00m00s_EfGh"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _save(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scitex_io.save(obj, str(path), verbose=False)


def _checkout(root: Path) -> Path:
    """A fresh checkout: one run (script, input, output), one claim, both manifests agree."""
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    files = {SCRIPT: "print('x')\n", INPUT: "n: 3\n", OUTPUT: '{"n": 3}\n'}
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    h = {rel: _sha(root / rel) for rel in files}
    bundle = {
        "schema": _bundle_fresh.SCHEMA,
        "schema_version": "1.0.0",
        "runs": [{
            "run_id": RUN_ID, "script": SCRIPT, "script_sha256": h[SCRIPT],
            "inputs": {INPUT: h[INPUT], "<external>/a.json": "0" * 64},
            "outputs": {OUTPUT: h[OUTPUT]},
        }],
        "claims": [{
            "claim_id": "x_n", "source": {"file": OUTPUT}, "producing_runs": [RUN_ID],
            "graph": {"nodes": [
                {"id": "p1", "kind": "process", "script": {"file": SCRIPT, "hash": h[SCRIPT]}},
                {"id": "f1", "kind": "input", "label": INPUT, "hash": h[INPUT]},
                {"id": "f2", "kind": "output", "label": OUTPUT, "hash": h[OUTPUT]},
            ]},
        }],
    }  # fmt: skip
    registry = {"claims": {"x_n": {"output_file": OUTPUT, "output_hash": h[OUTPUT],
                                   "session_id": RUN_ID}}}  # fmt: skip
    _save(bundle, root / _bundle_fresh.BUNDLE_REL)
    _save(registry, root / _bundle_fresh.CLAIMS_REL)
    return root


def _register(root: Path, cid: str, entry: dict) -> None:
    """Rewrite one claim of the registry export, as a later registration would."""
    path = root / _bundle_fresh.CLAIMS_REL
    registry = scitex_io.load(str(path), verbose=False)
    registry["claims"][cid] = entry
    _save(registry, path)


def _found(root: Path) -> list[tuple[str, str]]:
    return [(f.path, f.message) for f in _bundle_fresh.check(root)]


def test_fresh_bundle_passes(tmp_path):
    # Arrange
    root = _checkout(tmp_path)
    # Act
    findings = _bundle_fresh.check(root)
    # Assert
    assert findings == []


def test_regenerated_output_fails_with_the_file_the_run_and_the_fix(tmp_path):
    # Arrange
    root = _checkout(tmp_path)
    old = _sha(root / OUTPUT)
    (root / OUTPUT).write_text('{"n": 4}\n')
    new = _sha(root / OUTPUT)
    # Act
    found = _found(root)
    # Assert
    assert found == [(OUTPUT, f"output of run {RUN_ID}: stale pin, bundle {old[:12]} "
                              f"!= file {new[:12]}; {_bundle_fresh.FIX}")]  # fmt: skip


def test_edited_script_fails(tmp_path):
    # Arrange
    root = _checkout(tmp_path)
    (root / SCRIPT).write_text("print('y')\n")
    # Act
    paths = [p for p, _ in _found(root)]
    # Assert
    assert paths == [SCRIPT]


def test_missing_pinned_file_fails(tmp_path):
    # Arrange
    root = _checkout(tmp_path)
    (root / INPUT).unlink()
    # Act
    found = _found(root)
    # Assert
    assert found == [(INPUT, f"input of run {RUN_ID}: pinned file is missing from the "
                             f"checkout; {_bundle_fresh.FIX}")]  # fmt: skip


def test_unpinned_file_in_a_bundled_output_directory_fails(tmp_path):
    # Arrange
    root = _checkout(tmp_path)
    (root / "data/paper_x/new_table.csv").write_text("a,b\n1,2\n")
    # Act
    found = _found(root)
    # Assert
    assert found == [("data/paper_x/new_table.csv", "in a bundled run's output directory but "
                      f"not pinned by the bundle; {_bundle_fresh.FIX}")]  # fmt: skip


def test_ignored_file_in_an_output_directory_is_not_reported(tmp_path):
    # Arrange
    root = _checkout(tmp_path)
    (root / ".gitignore").write_text("*.log\n")
    (root / "data/paper_x/run.log").write_text("noise\n")
    # Act
    findings = _bundle_fresh.check(root)
    # Assert
    assert findings == []


def test_claim_registered_after_the_export_fails(tmp_path):
    # Arrange
    root = _checkout(tmp_path)
    _register(root, "x_new", {"output_file": OUTPUT, "session_id": RUN_ID})
    # Act
    found = _found(root)
    # Assert
    assert found == [(_bundle_fresh.CLAIMS_REL,
                      f"registered but not in the bundle: 1 claim(s) x_new; {_bundle_fresh.FIX}")]  # fmt: skip


def test_registry_from_a_newer_run_than_the_bundle_fails(tmp_path):
    # Arrange: the producer re-ran with byte-identical output and the claim was
    # re-registered, but the bundle still names the old run.
    root = _checkout(tmp_path)
    _register(root, "x_n", {"output_file": OUTPUT, "output_hash": _sha(root / OUTPUT),
                            "session_id": NEWER_RUN})  # fmt: skip
    # Act
    found = _found(root)
    # Assert
    assert found == [(_bundle_fresh.CLAIMS_REL,
                      f"registry session {NEWER_RUN} is not a bundled run: 1 claim(s) x_n; "
                      f"{_bundle_fresh.FIX}")]  # fmt: skip


def test_missing_bundle_fails(tmp_path):
    # Arrange
    root = _checkout(tmp_path)
    (root / _bundle_fresh.BUNDLE_REL).unlink()
    # Act
    paths = [p for p, _ in _found(root)]
    # Assert
    assert paths == [_bundle_fresh.BUNDLE_REL]


def test_check_reports_runs_the_bundle_check():
    # Arrange: CI repo-checks runs `make check-reports`.
    makefile = read_source(_bundle_fresh.REPO / "Makefile")
    # Act
    deps = re.search(r"^check-reports:([^#\n]*)", makefile, re.MULTILINE).group(1).split()
    # Assert
    assert "check-bundle" in deps


def test_paper_evidence_re_exports_the_bundle_as_its_last_step():
    # Arrange
    makefile = read_source(_bundle_fresh.REPO / "Makefile")
    # Act
    recipe = re.search(r"^paper-evidence:.*\n((?:\t.*\n)+)", makefile, re.MULTILINE).group(1)
    # Assert
    assert recipe.strip().splitlines()[-1].strip() == "$(EXPORT_EVIDENCE_BUNDLE)"


def test_stale_bundle_fails_at_error_level(tmp_path, capsys):
    # Arrange
    root = _checkout(tmp_path)
    (root / OUTPUT).write_text('{"n": 4}\n')
    # Act
    rc = _hard(_bundle_fresh.check(root), _bundle_fresh.RULE)
    # Assert
    assert (rc, capsys.readouterr().out.startswith(f"{OUTPUT}:0: [ERROR evidence_bundle_fresh]")) == (1, True)


def test_committed_bundle_matches_this_checkout():
    # Arrange
    root = _bundle_fresh.REPO
    # Act
    findings = _bundle_fresh.check(root)
    # Assert
    assert [f"{f.path}: {f.message}" for f in findings] == []
