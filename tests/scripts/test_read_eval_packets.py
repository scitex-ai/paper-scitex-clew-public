"""scripts._read_eval._packets (E4): reader packet hygiene -- manuscript and
harness files out of the raw packet, operator material refused, the
Clew-condition packet = Clew's evidence report + the note on its review tools. Real files, nothing mocked.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts._fault_eval._faults import C_PROJECT
from scripts._fault_eval._plantlib import EDIT_MARK, mutate_code, twin_source
from scripts._read_eval import _packets
from scripts._read_eval._question import EVIDENCE_REPORT, REVIEW_FILE, REVIEW_MD, REVIEW_TOOLS

# ------------------------------------------------------------- packet hygiene
SCRIPT = '"""Analysis."""\nfrom __future__ import annotations\nimport scitex as stx\n\nx = 1\n'


def test_neutralised_twin_has_no_harness_marks_and_still_perturbs():
    # Arrange
    twin = twin_source(SCRIPT)
    # Act
    clean, done = _packets.neutralise(twin)
    ns: dict = {}
    exec(clean.split("def _setup_io")[0], ns)  # the perturbation function only
    # Assert
    assert (_packets.LEAK.search(twin) is not None, _packets.LEAK.search(clean), len(done), ns["_adjust"](2.0), ns["_adjust"]({"a": 2})) == (
        True, None, 1, 4.0, {"a": 4})  # fmt: skip


def test_neutralised_twin_still_compiles():
    # Arrange
    clean, _ = _packets.neutralise(twin_source(SCRIPT))
    # Act
    code = compile(clean, "twin.py", "exec")
    # Assert
    assert code is not None


def test_the_code_edit_mark_is_neutralised():
    # Arrange
    edited = mutate_code(SCRIPT.encode(), ".py").decode()
    # Act
    clean, done = _packets.neutralise(edited)
    # Assert
    assert (EDIT_MARK in edited, EDIT_MARK in clean, clean.rstrip().endswith("# revised"), bool(done)) == (True, False, True, True)  # fmt: skip


def test_leak_scan_reports_harness_tokens_in_names_and_text(tmp_path):
    # Arrange
    (tmp_path / "a.py").write_text("print('E3 plant')\n")
    (tmp_path / "ok.py").write_text("print('fine')\n")
    (tmp_path / "x_e3_y.txt").write_text("")
    # Act
    hits = _packets.leak_scan(tmp_path)
    # Assert
    assert hits == ["a.py", "x_e3_y.txt"]


def test_manuscript_claims_show_project_relative_sources_and_no_hashes():
    # Arrange
    claims = [{"claim_id": "c1", "file_path": "paper.tex", "line_number": 3, "claim_type": "value",
               "claim_value": "0.5", "value": 0.5, "source_file": f"{C_PROJECT}/out/r.json",
               "source_keys": {".": "/v"}, "source_hash": "abc", "source_session": "s1"}]  # fmt: skip
    # Act
    rows = _packets.manuscript_claims(claims)
    # Assert
    assert rows == [{"claim_id": "c1", "file_path": "paper.tex", "line_number": 3, "claim_type": "value",
                     "claim_value": "0.5", "value": 0.5, "source_file": "out/r.json", "source_keys": {".": "/v"}}]  # fmt: skip


MS_CLAIMS = [
    # answers.json: the manuscript only (a location, never a source)
    {"claim_id": "q1", "file_path": f"{C_PROJECT}/answers.json", "claim_value": "0.5",
     "source_file": f"{C_PROJECT}/out/r.json"},
    # report.json: a manuscript location that is ALSO another claim's source
    {"claim_id": "q2", "file_path": f"{C_PROJECT}/report.json", "claim_value": "2",
     "source_file": f"{C_PROJECT}/out/r.json"},
    {"claim_id": "q3", "file_path": f"{C_PROJECT}/answers.json", "claim_value": "2",
     "source_file": f"{C_PROJECT}/report.json"},
]  # fmt: skip


def _packet_inputs(
    tmp_path: Path, extra: dict[str, str] | None = None
) -> tuple[Path, Path]:
    work = tmp_path / "workdir"
    for rel, text in {"answers.json": '{"q1": 0.5}', "report.json": "{}", "out/r.json": '{"v": 0.5}',
                      "scripts/run.py": "print(1)\n", **(extra or {})}.items():  # fmt: skip
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text(text)
    (tmp_path / "slice").mkdir()
    (tmp_path / "slice" / EVIDENCE_REPORT).write_text("{}\n")
    return work, tmp_path / "slice"


ARM_MD = "# Project rules\nUse sessions.\n"


def _arm_file(tmp_path: Path) -> Path:
    p = tmp_path / "arms" / "AGENTS.arm.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(ARM_MD)
    return p


def test_raw_packet_omits_the_arm_agents_md_and_the_finish_marker(tmp_path):
    # Arrange
    work, slice_src = _packet_inputs(tmp_path, {"AGENTS.md": ARM_MD, "DONE": "done\n"})
    # Act
    meta = _packets.write_packets(tmp_path / "item", work, {"claims": MS_CLAIMS}, slice_src,
                                  arm_files=[_arm_file(tmp_path)])  # fmt: skip
    # Assert
    raw = tmp_path / "item/raw/project"
    assert ((raw / "AGENTS.md").exists(), (raw / "DONE").exists(), meta["raw"]["harness_excluded"]) == (
        False, False, ["AGENTS.md", "DONE"])  # fmt: skip


def test_a_top_level_agents_md_that_is_no_arm_file_is_refused(tmp_path):
    # Arrange
    work, slice_src = _packet_inputs(
        tmp_path, {"AGENTS.md": "# the project's own notes\n"}
    )
    # Act
    call = lambda: _packets.write_packets(tmp_path / "item", work, {"claims": MS_CLAIMS}, slice_src,
                                          arm_files=[_arm_file(tmp_path)])  # fmt: skip
    # Assert
    with pytest.raises(_packets.HarnessFileError):
        call()


def test_the_repos_arm_files_are_the_default_harness_reference(tmp_path):
    # Arrange: the A3 arm's own AGENTS.md, as the solver driver stages it
    from scripts._runner._arms import load_arms

    md = load_arms()["A3"].agents_md.read_text()
    work, _ = _packet_inputs(tmp_path, {"AGENTS.md": md})
    # Act
    got = _packets.harness_files(work)
    # Assert
    assert got == ["AGENTS.md"]


def test_clew_packet_is_the_evidence_report_and_the_note_on_its_review_tools(tmp_path):
    # Arrange
    work, slice_src = _packet_inputs(tmp_path)
    # Act
    _packets.write_packets(tmp_path / "item", work, {"claims": MS_CLAIMS}, slice_src)
    # Assert
    d = tmp_path / "item/slice"
    got = sorted(p.name for p in d.iterdir())
    assert (got, (d / REVIEW_FILE).read_text() == REVIEW_MD) == (
        ["CLAIMS.json", "QUESTION.md", REVIEW_FILE, EVIDENCE_REPORT], True)  # fmt: skip


def test_review_note_names_both_review_tools_and_the_report_and_leaks_nothing():
    # Arrange
    text = REVIEW_MD
    # Act
    named = [t for t in (*REVIEW_TOOLS, f'evidence_report="{EVIDENCE_REPORT}"') if t in text]
    # Assert
    assert (len(named), _packets.LEAK.search(text)) == (3, None)


def test_in_container_export_writes_the_report_name_the_reader_is_told():
    # Arrange: _inner.py runs in the image (its imports need /e3bin), so read its source
    src = (Path(_packets.__file__).parent / "_inner.py").read_text()
    # Act
    line = f'EVIDENCE_REPORT = "{EVIDENCE_REPORT}"'
    # Assert
    assert line in src


def test_manuscript_only_files_are_claim_locations_that_are_no_source():
    # Arrange
    claims = MS_CLAIMS
    # Act
    files = _packets.manuscript_only(claims)
    # Assert
    assert files == ["answers.json"]


def test_raw_packet_omits_the_manuscript_file_and_keeps_the_pipeline(tmp_path):
    # Arrange
    work, slice_src = _packet_inputs(tmp_path)
    # Act
    _packets.write_packets(tmp_path / "item", work, {"claims": MS_CLAIMS}, slice_src)
    # Assert
    files = sorted(p.relative_to(tmp_path / "item/raw/project").as_posix()
                   for p in (tmp_path / "item/raw/project").rglob("*") if p.is_file())  # fmt: skip
    assert files == ["out/r.json", "report.json", "scripts/run.py"]


def test_raw_packet_records_which_manuscript_files_it_omitted(tmp_path):
    # Arrange
    work, slice_src = _packet_inputs(tmp_path)
    # Act
    meta = _packets.write_packets(
        tmp_path / "item", work, {"claims": MS_CLAIMS}, slice_src
    )
    # Assert
    assert meta["raw"]["manuscript_excluded"] == ["answers.json"]


@pytest.mark.parametrize("name", ["answers.jsonl", "evaluate.py", "path_renames.json", "BixBench.jsonl",
                                  "core_test.json", "index.jsonl"])  # fmt: skip
def test_packet_with_a_dataset_operator_file_is_refused(tmp_path, name):
    # Arrange
    work, slice_src = _packet_inputs(tmp_path, {f"data/{name}": "x\n"})
    # Act
    call = lambda: _packets.write_packets(
        tmp_path / "item", work, {"claims": MS_CLAIMS}, slice_src
    )
    # Assert
    with pytest.raises(_packets.OperatorMaterialError):
        call()


def test_packet_with_a_renamed_copy_of_an_eval_file_is_refused(tmp_path):
    # Arrange
    ev = tmp_path / "bench" / "eval"
    ev.mkdir(parents=True)
    (ev / "answers.jsonl").write_text(
        '{"task_id": "b/t1", "answer": {"value": 0.73519}}\n'
    )
    work, slice_src = _packet_inputs(
        tmp_path, {"data/table.txt": (ev / "answers.jsonl").read_text()}
    )
    # Act
    call = lambda: _packets.write_packets(tmp_path / "item", work, {"claims": MS_CLAIMS}, slice_src,
                                          eval_dirs=[ev])  # fmt: skip
    # Assert
    with pytest.raises(_packets.OperatorMaterialError):
        call()


PILOT_ITEMS = Path(
    "/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-19-live-pilot/e4/materials/items"
)
BATCH2_DATA = Path("/scratch/ywatanabe/paper-scitex-clew-data/batch2v4/ai-for-science")


@pytest.mark.skipif(not (PILOT_ITEMS.is_dir() and BATCH2_DATA.is_dir()),
                    reason="live-pilot materials or the batch-2 dataset are not on this host")  # fmt: skip
def test_live_pilot_packets_hold_no_dataset_eval_material():
    # Arrange: the real pilot materials and the batch-2 dataset eval/ dirs
    items = PILOT_ITEMS
    evals = sorted(BATCH2_DATA.glob("*/eval"))
    # Act
    hits = {str(d.relative_to(items)): _packets.operator_material(d, evals)
            for d in sorted(items.glob("*/*")) if d.is_dir()}  # fmt: skip
    # Assert
    assert len(evals) == 2 and len(hits) == 76 and not any(hits.values())
