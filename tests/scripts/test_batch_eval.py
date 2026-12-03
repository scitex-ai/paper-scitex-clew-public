"""scripts._batch_eval: classification and aggregation on real (small) inputs."""

import json
from pathlib import Path

import pytest
from scripts._batch_eval._aggregate import missed_table
from scripts._batch_eval._e1 import miss_class, per_unit
from scripts._batch_eval._facts import egress, host_class

FIRST_TOOL_MS = 1767225610000  # 2026-01-01T00:00:10Z


def _row(unit, path, role, status="MISSED", reason="no Clew record"):
    return {
        "unit": unit,
        "path": path,
        "role": role,
        "status": status,
        "reason": reason,
    }


def _jsonl(path: Path, rows) -> None:
    lines = [json.dumps(r) for r in rows]  # stx-allow: STX-IO006
    path.write_text("\n".join(lines) + "\n")


@pytest.mark.parametrize(
    "host, expected",
    [
        ("bioconda.github.io", "package index (non-allowlisted)"),
        ("api.github.com", "code hosting or code mirror"),
        ("mygene.info", "biological annotation service/database"),
        ("nodejs.org", "agent-runtime self-update / tool bootstrap"),
        ("example.invalid", "other"),
    ],
)
def test_host_class_puts_host_in_first_matching_general_class(host, expected):
    # Arrange
    name = host
    # Act
    got = host_class(name)
    # Assert
    assert got == expected


@pytest.mark.parametrize(
    "row, session_unit, prefix",
    [
        (_row("<no-project-script>", "a.csv", "input"), False, "agent's direct"),
        (_row("s.py", "a.csv", "input"), False, "script run without @session"),
        (_row("s.py", ".gitignore", "input"), True, "VCS"),
        (_row("s.py", "x_out/FINISHED_SUCCESS/1/o.json", "output"), True, "output recorded at the transient"),
    ],
)  # fmt: skip
def test_miss_class_names_the_general_class(row, session_unit, prefix):
    # Arrange
    r = row
    # Act
    got = miss_class(r, session_unit)
    # Assert
    assert got.startswith(prefix)


@pytest.fixture
def scored(tmp_path: Path) -> dict:
    (tmp_path / "s.py").write_text(
        "import scitex as stx\n@stx.session\ndef main():\n    pass\n"
    )
    (tmp_path / "d.csv").write_text("x\n1\n")
    rep = {
        "n_truth": 3, "n_recorded": 1, "tp": 1, "fn": 2, "fp": 0, "recall": 1 / 3, "precision": 1.0,
        "items": [
            _row("s.py", "d.csv", "input", "RECORDED", "ok"),
            _row("s.py", ".gitignore", "input"),
            _row("<no-project-script>", "d.csv", "input"),
        ],
    }  # fmt: skip
    return {
        "out": per_unit(rep, tmp_path),
        "csv_size": (tmp_path / "d.csv").stat().st_size,
    }


def test_per_unit_session_recall_counts_only_session_script_items(scored):
    # Arrange
    out = scored["out"]
    # Act
    recall = out["session_scripts"]["recall"]
    # Assert
    assert recall == 0.5


@pytest.mark.parametrize(
    ("cells", "expected"),
    [
        (["import scitex as stx\n", "%matplotlib inline\n", "@stx.session\ndef main():\n    pass\n"], True),
        (["%run scripts/compute.py\n"], False),
    ],
)  # fmt: skip
def test_per_unit_counts_a_notebook_whose_cells_use_session_as_a_session_unit(
    tmp_path: Path, cells, expected
):
    # Arrange: a notebook run is a unit since the launcher attribution
    nb = {"cells": [{"cell_type": "code", "source": c} for c in cells], "nbformat": 4}
    (tmp_path / "n.ipynb").write_text(json.dumps(nb))  # stx-allow: STX-IO006
    rep = {"n_truth": 1, "n_recorded": 1, "tp": 1, "fn": 0, "fp": 0, "recall": 1.0, "precision": 1.0,
           "items": [_row("n.ipynb", "d.csv", "input", "RECORDED", "ok")]}  # fmt: skip
    # Act
    out = per_unit(rep, tmp_path)
    # Assert
    assert out["units"]["n.ipynb"]["session"] is expected


def test_per_unit_touched_bytes_sizes_each_truth_path_once(scored):
    # Arrange
    out = scored["out"]
    # Act
    touched = out["touched_bytes"]
    # Assert
    assert touched == scored["csv_size"]


def test_missed_table_lists_the_classes_per_arm(scored):
    # Arrange
    rows = [{"arm": "A3", "missed": scored["out"]["missed_classes"]}]
    # Act
    table = missed_table(rows)
    # Assert
    assert "VCS/tool probe" in table


@pytest.fixture
def egress_run(tmp_path: Path) -> dict:
    _jsonl(
        tmp_path / "transcript.jsonl",
        [{"type": "tool_use", "input": {"command": "curl https://example.org/x"}, "timestamp": FIRST_TOOL_MS}],
    )  # fmt: skip
    _jsonl(
        tmp_path / "egress_blocked.jsonl",
        [
            {"gateway": "gateway_up", "t": "2026-01-01T00:00:01Z"},
            {"host": "github.com", "t": "2026-01-01T00:00:05Z", "via": "proxy"},
            {"host": "example.org", "t": "2026-01-01T00:00:11Z", "via": "proxy"},
            {"host": "127.0.0.53", "qname": "x (qtype 1)", "t": "2026-01-01T00:00:12Z", "via": "dns"},
        ],
    )  # fmt: skip
    return egress(tmp_path, {"egress": {"mode": "allowlist", "blocked_total": 3}})


def test_egress_splits_startup_agent_phase_and_dns(egress_run):
    # Arrange
    eg = egress_run
    # Act
    split = (
        eg["blocked_startup"],
        eg["blocked_agent_phase"],
        eg["blocked_dns_queries"],
    )
    # Assert
    assert split == (1, 1, 1)


def test_egress_counts_tool_calls_that_fetch_from_the_network(egress_run):
    # Arrange
    eg = egress_run
    # Act
    n = eg["fetch_tool_calls"]
    # Assert
    assert n == 1
