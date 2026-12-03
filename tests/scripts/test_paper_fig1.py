"""Fig. 1 evidence: the committed slice counts render every slice_example_*
claim at its locator, the producer's measuring helpers count real files, and
the running example's located claim agrees with the E3 summary.

No store is opened and no producer session runs here.
"""

import csv
import json
import os
import sys
from pathlib import Path

import pytest

REPO = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts._register_claims._core import Ctx
from scripts._register_claims._specs_e3 import (
    EXPERIMENTS_E3,
    REACHED_CORRECT_KEYS,
)
from scripts._register_claims._specs_fig1 import EXPERIMENTS_FIG1, L0, L1, RAW
from scripts.paper.summarise_fig1_slice import (
    counts_table,
    file_kind,
    relativize,
    walk_size,
)

CTX = Ctx(str(REPO))
SPEC = EXPERIMENTS_FIG1[0]
STATES_SPEC = next(s for s in EXPERIMENTS_E3 if s.name == "paper_e3_faults_states")


@pytest.fixture(scope="module")
def counts():
    return SPEC.load(SPEC.path_of(CTX))


@pytest.fixture(scope="module")
def e3_summary():
    with open(
        REPO / "data" / "paper_e3_faults" / "summary.json"
    ) as f:  # stx-allow: STX-IO006
        return json.load(f)  # stx-allow: STX-IO006


@pytest.mark.parametrize("claim", SPEC.claims, ids=lambda c: c.claim_id)
def test_every_fig1_claim_equals_the_cell_its_locator_names(claim, counts):
    # Arrange
    loc = claim.source_keys["n"]
    material = loc["row"]["material"]
    # Act
    value = claim.value(counts)
    # Assert
    assert value["template"].format(**value) == counts[material][loc["column"]]


def test_slice_counts_has_the_raw_directory_and_every_level(counts):
    # Arrange
    expected = {RAW, L0, L1, "slice level 2"}
    # Act
    materials = set(counts)
    # Assert
    assert materials == expected


def test_level_one_is_one_run_and_no_larger_than_level_zero(counts):
    # Arrange
    l0, l1 = counts[L0], counts[L1]
    # Act
    files0, files1 = int(l0["files"]), int(l1["files"])
    # Assert
    assert l1["runs"] == "1" and files1 <= files0


def test_level_one_files_by_kind_add_up_to_its_file_count(counts):
    # Arrange
    row = counts[L1]
    # Act
    total = sum(int(row[k]) for k in ("code", "config", "data", "external"))
    # Assert
    assert total == int(row["files"])


def test_the_archived_directory_dwarfs_the_level_one_slice(counts):
    # Arrange
    raw, l1 = counts[RAW], counts[L1]
    # Act
    ratio = int(raw["files"]) / int(l1["files"])
    # Assert
    assert ratio > 10


def test_running_example_value_equals_the_e3_summary(e3_summary):
    # Arrange
    table = STATES_SPEC.load(STATES_SPEC.path_of(CTX))
    (claim,) = STATES_SPEC.claims
    # Act
    value = claim.value(table)
    # Assert
    assert (value["correct"], value["judged"]) == (
        e3_summary["n_correct"],
        e3_summary["n_judged"],
    )


def test_running_example_is_registered_with_the_states_locator():
    # Arrange
    (claim,) = STATES_SPEC.claims
    # Act
    keys = claim.source_keys
    # Assert
    assert keys == REACHED_CORRECT_KEYS


def test_running_example_locator_names_columns_of_the_states_csv():
    # Arrange
    with open(STATES_SPEC.path_of(CTX), newline="") as f:  # stx-allow: STX-IO006
        header = next(csv.reader(f))
    # Act
    columns = {loc["column"] for loc in REACHED_CORRECT_KEYS.values()}
    # Assert
    assert columns <= set(header)


def test_walk_size_counts_regular_files_and_skips_symlinks(tmp_path):
    # Arrange
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_bytes(b"abc")
    (tmp_path / "sub" / "b.bin").write_bytes(b"12345")
    os.symlink(tmp_path / "a.txt", tmp_path / "link.txt")
    # Act
    n_files, n_bytes = walk_size(str(tmp_path))
    # Assert
    assert (n_files, n_bytes) == (2, 8)


def test_walk_size_refuses_an_empty_directory(tmp_path):
    # Arrange
    empty = tmp_path / "empty"
    empty.mkdir()
    # Act
    call = lambda: walk_size(str(empty))
    # Assert
    with pytest.raises(RuntimeError, match="no files"):
        call()


@pytest.mark.parametrize(
    "rel, external, kind",
    [
        ("scripts/_shared/_paths.py", False, "code"),
        ("config/DEV_RUNS.yaml", False, "config"),
        ("data/paper_e3_faults/e3_claim_states.csv", False, "data"),
        ("/elsewhere/claims_summary.json", True, "external"),
    ],
)
def test_file_kind_classifies_by_path(rel, external, kind, tmp_path):
    # Arrange
    path = rel if external else str(tmp_path / rel)
    # Act
    got = file_kind(path, external, root=str(tmp_path))
    # Assert
    assert got == kind


@pytest.fixture
def small_table(tmp_path):
    f = tmp_path / "x.csv"
    f.write_bytes(b"x" * 2_000_000)
    sl = {"files": [{"path": str(f), "external": False}]}
    levels = {1: {"runs": 1, "files": 1, "nodes": 2, "edges": 1}}
    return counts_table(levels, {1: sl}, raw_files=3, raw_bytes=5_000_000)


def test_counts_table_reports_megabytes_from_bytes(small_table):
    # Arrange
    expected = [5.0, 2.0]
    # Act
    mb = small_table["megabytes"].tolist()
    # Assert
    assert mb == expected


def test_counts_table_counts_slice_files_by_kind(small_table):
    # Arrange
    row = small_table.loc[1]
    # Act
    kinds = (row["code"], row["config"], row["data"], row["external"])
    # Assert
    assert kinds == (0, 0, 1, 0)


FIG1_CFG = REPO / "config" / "FIG1.yaml"
FIG1_JPG = REPO / "scripts/paper/plot_fig1_running_example_out/01_running_example.jpg"
#: scitex-writer's figure include (vendored engine) and the elsarticle preprint
#: \textwidth (390 pt, reported by geometry in the manuscript log).
WRITER_FIGURE_SRC = (
    REPO
    / ".scitex/writer/scripts/shell/modules/process_figures_modules/04_compilation.src"
)
TEXTWIDTH_PT = 390.0


@pytest.fixture(scope="module")
def fig1_cfg():
    import scitex as stx

    return stx.io.load(str(FIG1_CFG))["FIG1"]


def test_writer_still_includes_figures_at_nine_tenths_of_the_text_width():
    # Arrange
    include = 'local width="0.9\\\\textwidth"'
    # Act
    src = WRITER_FIGURE_SRC.read_text()
    # Assert
    assert include in src


def test_fig1_width_is_the_template_include_width(fig1_cfg):
    # Arrange: 0.9 x 390 pt in mm (1 in = 72.27 pt = 25.4 mm)
    include_mm = 0.9 * TEXTWIDTH_PT / 72.27 * 25.4
    # Act
    width_mm = fig1_cfg["FIGURE_WIDTH_MM"]
    # Assert
    assert width_mm == pytest.approx(include_mm, abs=0.01)


def test_committed_fig1_is_as_wide_as_the_template_includes_it(fig1_cfg):
    # Arrange: never wider (LaTeX would shrink every font), at most 1 px narrower
    want_px = round(fig1_cfg["FIGURE_WIDTH_MM"] / 25.4 * fig1_cfg["DPI"])
    # Act
    import numpy as np
    import scitex as stx

    width_px = np.asarray(stx.io.load(str(FIG1_JPG))).shape[1]
    # Assert
    assert want_px - 1 <= width_px <= want_px


def test_relativize_strips_the_project_root_only(tmp_path):
    # Arrange
    root = str(tmp_path)
    obj = {"files": [f"{root}/data/a.csv", "/scratch/ext.json"]}
    # Act
    out = relativize(obj, root=root)
    # Assert
    assert out == {"files": ["data/a.csv", "/scratch/ext.json"]}


def test_relativize_maps_the_project_root_itself_to_dot(tmp_path):
    # Arrange: clew >= 0.37 records each kept run's project root in the slice
    root = str(tmp_path)
    obj = {"scripts": {"run": {"path": "scripts/a.py", "project_root": root}}}
    # Act
    out = relativize(obj, root=root)
    # Assert
    assert out == {"scripts": {"run": {"path": "scripts/a.py", "project_root": "."}}}


def test_relativize_keeps_a_sibling_that_only_shares_the_root_prefix(tmp_path):
    # Arrange
    root = str(tmp_path / "repo")
    obj = [f"{root}-other/x.csv", f"{root}x"]
    # Act
    out = relativize(obj, root=root)
    # Assert
    assert out == obj
