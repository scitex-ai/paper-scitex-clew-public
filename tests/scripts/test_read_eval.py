"""scripts._read_eval (E4): question/answer schema, crossover design, item
selection, scoring + analysis, and the reader outcome record.

Nothing is mocked. Packet hygiene: test_read_eval_packets.py; spec
patching, SAC spec emission and the real-stack pipeline: test_read_eval_sac.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts._fault_eval._faults import C_PROJECT, CONTROLS, FAULTS
from scripts._read_eval import _design, _effort, _items, _score
from scripts._read_eval._outcome import FIELDS, from_sac_run, record
from scripts._read_eval._question import ANSWER_FILE, FAULT_CLASSES, QUESTION, READER_CLASS, answer_text, normalise_node, parse_answer
from scripts._runner._files import write_json

GOOD = '{"located_nodes": ["file:data/a.csv"], "fault_class": "input_changed", "explanation": "x", "confidence": 0.7, "abstain": false}'  # fmt: skip




# ------------------------------------------------------------ question/answer
def test_every_e3_class_and_control_has_a_reader_class():
    # Arrange
    classes = set(FAULTS) | set(CONTROLS)
    # Act
    mapped = {READER_CLASS[c] for c in classes}
    # Assert
    assert mapped <= set(FAULT_CLASSES) and set(READER_CLASS) == classes


def test_question_names_every_fault_class_and_the_answer_file():
    # Arrange
    text = QUESTION
    # Act
    named = [c for c in FAULT_CLASSES if f"`{c}`" in text]
    # Assert
    assert (named, ANSWER_FILE in text) == (list(FAULT_CLASSES), True)


def test_a_schema_answer_is_valid():
    # Arrange
    text = GOOD
    # Act
    p = parse_answer(text)
    # Assert
    assert (p["valid"], p["answer"]["fault_class"]) == (True, "input_changed")


@pytest.mark.parametrize(
    "text",
    [
        None,
        "not json",
        '{"located_nodes": [], "fault_class": "none"}',
        '{"located_nodes": ["file:x"], "fault_class": "none", "explanation": "", "confidence": 1, "abstain": true}',
        '{"located_nodes": ["x"], "fault_class": "none", "explanation": "", "confidence": 1, "abstain": false}',
        '{"located_nodes": [], "fault_class": "bogus", "explanation": "", "confidence": 1, "abstain": true}',
        '{"located_nodes": [], "fault_class": "none", "explanation": "", "confidence": 2, "abstain": true}',
    ],
)
def test_an_off_schema_answer_is_invalid_and_never_raises(text):
    # Arrange
    raw = text
    # Act
    p = parse_answer(raw)
    # Assert
    assert (p["valid"], p["answer"]) == (False, None)


@pytest.mark.parametrize(
    "node, roots, raw, want",
    [
        ("file:data/a.csv", (), False, f"file:{C_PROJECT}/data/a.csv"),
        ("file:./data/a.csv", (), False, f"file:{C_PROJECT}/data/a.csv"),
        (f"file:{C_PROJECT}/data/a.csv", (), False, f"file:{C_PROJECT}/data/a.csv"),
        ("file:project/data/a.csv", (), True, f"file:{C_PROJECT}/data/a.csv"),
        ("file:/s/run/project/.worktrees/task/project/data/a.csv", ("/s/run/project/.worktrees/task",), True, f"file:{C_PROJECT}/data/a.csv"),
        (f"file:{C_PROJECT}/project/x.py", (), True, f"file:{C_PROJECT}/project/x.py"),
        ("file:/opt/ext/in.csv", (), False, "file:/opt/ext/in.csv"),
        ("claim:c_1 ", (), False, "claim:c_1"),
    ],
)  # fmt: skip
def test_reader_nodes_are_normalised_to_the_keys_form(node, roots, raw, want):
    # Arrange
    args = (node, roots)
    # Act
    got = normalise_node(*args, raw_packet=raw)
    # Assert
    assert got == want


# -------------------------------------------------------------------- design
def _items_list():
    strata = ["altered_input"] * 3 + ["code_edited"] * 2 + ["capture_loss"] * 3 + ["control"] * 3  # fmt: skip
    return [{"item_id": f"i{k:02d}", "stratum": s} for k, s in enumerate(strata)]


def test_crossover_is_balanced_by_construction():
    # Arrange
    items = _items_list()
    # Act
    bal = _design.balance(_design.assign(items, 4, seed=7))
    # Assert
    assert bal == {"readers": 4, "items": 11, "units": 44, "each_reader_reads_each_item_once": True,
                   "item_condition_counts_equal": True, "max_reader_condition_gap": 1,
                   "max_reader_stratum_condition_gap": 1}  # fmt: skip


def test_crossover_is_reproducible_from_its_seed():
    # Arrange
    items = _items_list()
    # Act
    a, b, c = (_design.assign(items, 2, s) for s in (7, 7, 8))
    # Assert
    assert (a == b, a == c) == (True, False)


def test_crossover_needs_reader_pairs():
    # Arrange
    items = _items_list()
    # Act
    call = lambda: _design.assign(items, 3, 0)
    # Assert
    with pytest.raises(ValueError):
        call()


# ------------------------------------------------------------ item selection
def _fake_e3_root(root: Path) -> Path:
    """A real E3 output root (project.json + plan.json, E3's format)."""
    for p in range(3):
        key = f"probe_p{p}"
        copies, rows = [], []
        for f in ("altered_input", "stale_output", "control_copy", "control_touch"):
            for i in range(2):
                cid = f"{f}-{i}"
                copies.append({"copy_id": cid, "fault": f, "node": None if f.startswith("control") else f"file:{C_PROJECT}/{cid}", "ops": []})  # fmt: skip
                status = (
                    "plant_refused" if (f == "stale_output" and i == 1) else "scored"
                )
                rows.append({"project": key, "copy_id": cid, "fault": f, "status": status, "score": {"rc": 0}})  # fmt: skip
        write_json(root / key / "plan.json", {"copies": copies})
        write_json(root / key / "project.json", {"key": key, "results": rows})
    write_json(root / "probe_x" / "project.json", {"key": "probe_x", "excluded": "baseline rc=11"})  # fmt: skip
    return root


def test_items_are_drawn_per_class_across_projects_from_scored_copies_only(tmp_path):
    # Arrange
    root = _fake_e3_root(tmp_path)
    # Act
    picked, avail = _items.select(root, seed=1, per_class=3, n_controls=4)
    # Assert
    by = {}
    for r in picked:
        by.setdefault(_items._stratum(r["fault"]), set()).add(r["project"]["key"])
    assert (avail["altered_input"], avail["stale_output"]["eligible"], avail["control"]["drawn"],
            by["altered_input"], all(r["row"]["status"] == "scored" for r in picked)) == (
        {"eligible": 6, "drawn": 3, "projects": 3}, 3, 4, {"probe_p0", "probe_p1", "probe_p2"}, True)  # fmt: skip


def test_item_draw_is_reproducible(tmp_path):
    # Arrange
    root = _fake_e3_root(tmp_path)
    # Act
    a, b = (_items.select(root, seed=1, per_class=2, n_controls=2)[0] for _ in range(2))
    # Assert
    assert [(r["project"]["key"], r["copy_id"]) for r in a] == [(r["project"]["key"], r["copy_id"]) for r in b]  # fmt: skip


# ------------------------------------------------------------------- scoring
FILE_META = {"fault": "altered_input", "node": f"file:{C_PROJECT}/data/a.csv",
             "descendants": [f"{C_PROJECT}/out/r.json"], "e3": {"detected": True}}  # fmt: skip
CLAIM_META = {"fault": "value_transcription", "node": "claim:c1", "descendants": [], "e3": {"detected": False}}  # fmt: skip
CTRL_META = {
    "fault": "control_copy",
    "node": None,
    "descendants": [],
    "e3": {"detected": False},
}


def _out(nodes, cls="input_changed", abstain=False, cond="raw"):
    ans = {"located_nodes": nodes, "fault_class": cls, "explanation": "", "confidence": 0.5, "abstain": abstain}  # fmt: skip
    return record({"unit_id": "u", "reader_id": "r00", "item_id": "i", "condition": cond}, answer_text=answer_text(ans))  # fmt: skip


@pytest.mark.parametrize(
    "nodes, want",
    [
        (["file:data/a.csv"], True),
        (["file:data/a.csv", "file:out/r.json"], True),   # downstream is legitimately affected
        (["file:out/r.json"], False),                     # downstream only: not the origin
        (["file:data/a.csv", "file:code.py"], False),     # a wrong blame
        (["file:data/a.csv", "claim:c1"], False),         # a claim named for a file fault
        ([], False),
    ],
)  # fmt: skip
def test_file_fault_localisation_reuses_e3s_exact_node_rule(nodes, want):
    # Arrange
    o = _out(nodes)
    # Act
    row = _score.score_unit(o, FILE_META)
    # Assert
    assert row["localised"] is want


def test_claim_fault_is_localised_only_on_exactly_that_claim():
    # Arrange
    outs = [
        _out(["claim:c1"], "value_mismatch"),
        _out(["claim:c1", "claim:c2"]),
        _out(["claim:c1", "file:x"]),
    ]
    # Act
    got = [_score.score_unit(o, CLAIM_META)["localised"] for o in outs]
    # Assert
    assert got == [True, False, False]


def test_abstaining_on_a_fault_is_a_miss_not_a_false_alarm():
    # Arrange
    o = _out([], "none", abstain=True)
    # Act
    row = _score.score_unit(o, FILE_META)
    # Assert
    assert (row["localised"], row["class_correct"], row["abstained"], row["false_alarm"]) == (False, False, True, None)  # fmt: skip


@pytest.mark.parametrize(
    "nodes, cls, abstain, false_alarm",
    [([], "none", True, False), ([], "none", False, False), (["file:x"], "input_changed", False, True), ([], "code_changed", False, True)],
)  # fmt: skip
def test_control_false_alarms(nodes, cls, abstain, false_alarm):
    # Arrange
    o = _out(nodes, cls, abstain)
    # Act
    row = _score.score_unit(o, CTRL_META)
    # Assert
    assert (row["false_alarm"], row["control_correct"]) == (
        false_alarm,
        not false_alarm,
    )


def test_an_invalid_answer_is_counted_and_never_correct():
    # Arrange
    o = record(
        {"unit_id": "u", "reader_id": "r", "item_id": "i", "condition": "slice"},
        answer_text="{",
    )
    # Act
    rows = [_score.score_unit(o, m) for m in (FILE_META, CTRL_META)]
    # Assert
    assert [(r["valid"], r["localised"], r["false_alarm"], r["control_correct"]) for r in rows] == [
        (False, False, None, None), (False, None, False, False)]  # fmt: skip


def _rows(slice_hits: list[int], raw_hits: list[int]) -> list[dict]:
    rows = []
    for k, (s, r) in enumerate(zip(slice_hits, raw_hits)):
        for cond, hit, rd in (("slice", s, "r00"), ("raw", r, "r01")):
            rows.append({"item_id": f"i{k}", "reader_id": rd, "condition": cond, "control": False, "stratum": "altered_input",
                         "e3_detected": True, "localised": bool(hit), "class_correct": bool(hit), "abstained": False,
                         "valid": True, "false_alarm": None, "t_answer_s": 10.0 if hit else 40.0, "tokens_input": None,
                         "tokens_output": None, "synthetic": False})  # fmt: skip
    return rows


def test_paired_analysis_uses_scitex_stats_with_effect_size_and_ci():
    # Arrange
    rows = _rows([1, 1, 1, 0, 1, 1, 1, 1, 0, 1], [0, 0, 1, 0, 0, 1, 0, 0, 0, 0])
    # Act
    p = _score.analyse(rows)["primary"]
    # Assert
    lo, hi = p["ci95"]
    assert (p["n_pairs"], p["mean_diff"], p["test"]["effect_size_metric"], lo <= p["mean_diff"] <= hi, 0 < lo) == (
        10, 0.6, "rank-biserial correlation", True, True)  # fmt: skip


def test_paired_analysis_without_any_difference_reports_why_no_test():
    # Arrange
    rows = _rows([1, 0, 1], [1, 0, 1])
    # Act
    p = _score.analyse(rows)["primary"]
    # Assert
    assert (p["test"], p["mean_diff"], p["reason"]) == (None, 0.0, "every paired difference is zero (no test defined)")  # fmt: skip


# ------------------------------------------------------------------- outcome
def test_outcome_record_has_every_field_and_names_what_is_unavailable():
    # Arrange
    unit = {"unit_id": "u", "reader_id": "r", "item_id": "i", "condition": "raw"}
    # Act
    rec = record(unit, launcher="sac")
    # Assert
    assert (tuple(rec) == FIELDS, rec["unavailable"]) == (
        True,
        ["bytes_read", "files_opened"],
    )


def test_outcome_record_refuses_unknown_fields():
    # Arrange
    unit = {"unit_id": "u", "reader_id": "r", "item_id": "i", "condition": "raw"}
    # Act
    call = lambda: record(unit, tokens=1)
    # Assert
    with pytest.raises(KeyError):
        call()


def test_outcome_reads_a_sac_run_dir_in_the_pilot_layout(tmp_path):
    # Arrange: the layout _sac_runner._driver.run leaves (result.json, workdir/, manifest diff)
    write_json(tmp_path / "result.json", {"completion": {"reason": "done", "t_done_s": 35.0}, "agent_wall_s": 251.2,
               "hermes_usage": {"token_totals": {"input_tokens": 16644, "output_tokens": 1476,
                                                 "cache_read_tokens": 75317, "reasoning_tokens": 768}}})  # fmt: skip
    (tmp_path / "workdir").mkdir()
    (tmp_path / "workdir" / ANSWER_FILE).write_text(GOOD)
    write_json(tmp_path / "workdir_manifest.json", {"diff": {"added": [ANSWER_FILE, "DONE"], "deleted": [], "modified": ["project/data/a.csv"]}})  # fmt: skip
    unit = {"unit_id": "u", "reader_id": "r", "item_id": "i", "condition": "raw"}
    # Act
    o = from_sac_run(unit, tmp_path)
    # Assert
    assert (o["t_answer_s"], o["wall_s"], o["tokens_input"], o["tokens_cache_read"], o["packet_modified"], parse_answer(o["answer_text"])["valid"]) == (
        35.0, 251.2, 16644, 75317, ["project/data/a.csv"], True)  # fmt: skip


WT = "/scratch/u/runs/r1/project/.worktrees/task"
#: SAC 0.40.0 outcome.json parts (scitex_agent_container._sandbox._outcome)
SAC_OUTCOME = {
    "tool_calls": {"source": "harness transcript (hermes state.db messages)",
                   "tool_call_counts": {"read_file": 3, "terminal": 2},
                   "tool_calls": [
                       {"t": 1.0, "tool": "read_file", "args": {"path": "CLAIMS.json"}, "result_bytes": 100},
                       {"t": 2.0, "tool": "read_file", "args": {"path": f"{WT}/clew/claim_1_slice.txt"}, "result_bytes": 50},
                       {"t": 3.0, "tool": "terminal", "args": {"command": "cat clew/claim_0_verify.txt | head"}, "result_bytes": 9},
                       {"t": 4.0, "tool": "read_file", "args": {"path": "./clew/claim_1_slice.txt"}, "result_bytes": 50},
                       {"t": 5.0, "tool": "terminal", "args": {"command": "ls /etc"}, "result_bytes": 9}]},
    "files": {"read": [{"path": "CLAIMS.json", "result_bytes": 100},
                       {"path": f"{WT}/clew/claim_1_slice.txt", "result_bytes": 50},
                       {"path": "./clew/claim_1_slice.txt", "result_bytes": 50}]},
}  # fmt: skip


def _sac_run(tmp_path: Path) -> Path:
    write_json(tmp_path / "result.json", {"agent_workdir": WT, "completion": {"reason": "done", "t_done_s": 9.0},
                                          "sac_outcome": SAC_OUTCOME})  # fmt: skip
    files = ["QUESTION.md", "CLAIMS.json", "clew/verify.txt", "clew/claim_0_verify.txt", "clew/claim_1_slice.txt"]  # fmt: skip
    write_json(tmp_path / "workdir_manifest.json", {"before": {f: "h" for f in files}, "diff": {}})  # fmt: skip
    return tmp_path


def test_outcome_takes_files_opened_and_bytes_read_from_sacs_transcript_record(
    tmp_path,
):
    # Arrange
    run = _sac_run(tmp_path)
    unit = {"unit_id": "u", "reader_id": "r", "item_id": "i", "condition": "slice"}
    # Act
    o = from_sac_run(unit, run)
    # Assert
    assert (o["files_opened"], o["bytes_read"], o["tool_call_counts"], o["unavailable"]) == (
        ["CLAIMS.json", "clew/claim_1_slice.txt"], 200, {"read_file": 3, "terminal": 2}, [])  # fmt: skip


def test_effort_classes_reads_against_the_key_flagged_claim_first(tmp_path):
    # Arrange: focus claims q1, q2; only q2 fails Clew's verdict
    run = _sac_run(tmp_path)
    key = {"clew": {"focus": ["q1", "q2"], "failing": ["q2"]}}
    # Act
    e = _effort.unit_effort(run, key, "slice")
    # Assert
    assert ({c: v["touches"] for c, v in e["by_category"].items()}, e["flagged_claims_opened"],
            e["unflagged_claims_opened"], e["first_category"]) == (
        {"task": 1, "claim:q2:flagged": 2, "claim:q1:unflagged": 1}, ["q2"], ["q1"], "task")  # fmt: skip


def test_effort_marks_the_planted_file_and_its_descendants_in_a_raw_packet():
    # Arrange
    key = {
        "node": f"file:{C_PROJECT}/data/x.csv",
        "descendants": [f"{C_PROJECT}/out/r.json"],
    }
    # Act
    got = [_effort._category(p, key, "raw") for p in ("project/data/x.csv", "project/out/r.json", "project/a.py", "CLAIMS.json")]  # fmt: skip
    # Assert
    assert got == ["planted", "descendant", "project:other", "task"]


def test_effort_attributes_code_cells_by_named_files_and_directories():
    # Arrange: a code cell that walks clew/ and a command naming one file
    packet = {"CLAIMS.json", "clew/claim_0_slice.txt", "clew/verify.txt"}
    texts = [
        "for r, _, fs in os.walk('clew'): print(fs)",
        f"cat {WT}/clew/verify.txt; ls /etc",
    ]
    # Act
    got = [_effort._shell_paths(t, WT, packet) for t in texts]
    # Assert
    assert got == [["dir:clew"], ["clew/verify.txt"]]


def test_effort_marks_the_source_a_planted_claim_cites_in_a_raw_packet():
    # Arrange
    key = {"node": "claim:q2"}
    # Act
    got = _effort._category("project/out/r.json", key, "raw", cited="out/r.json")
    # Assert
    assert got == "planted_claim_source"


# ------------------------------------------------------- effort per claim
CLAIMS3 = [{"claim_id": "q1", "source_file": "out/a.json"}, {"claim_id": "q2", "source_file": "out/b.json"},
           {"claim_id": "q3", "source_file": "out/b.json"}]  # fmt: skip


def _run_with(tmp_path: Path, calls: list[dict], files: list[str]) -> Path:
    write_json(tmp_path / "result.json", {"agent_workdir": WT, "sac_outcome": {"tool_calls": {"tool_calls": calls}}})  # fmt: skip
    write_json(tmp_path / "workdir_manifest.json", {"before": {f: "h" for f in files}, "diff": {}})  # fmt: skip
    write_json(tmp_path / "workdir" / "CLAIMS.json", CLAIMS3)
    return tmp_path


def test_effort_attributes_review_tool_calls_per_claim(tmp_path):
    # Arrange: one whole review (300 B), q2 twice (100 B each), the note; q2 flagged
    calls = [{"tool": "mcp__live_paper__live_paper_evidence_review", "args": {"evidence_report": "evidence-report.json"}, "result_bytes": 300},
             {"tool": "mcp__live_paper__live_paper_evidence_claim", "args": {"claim_id": "q2"}, "result_bytes": 100},
             {"tool": "mcp__live_paper__live_paper_evidence_claim", "args": {"claim_id": "q2"}, "result_bytes": 100},
             {"tool": "read_file", "args": {"path": "REVIEW.md"}, "result_bytes": 40}]  # fmt: skip
    run = _run_with(tmp_path, calls, ["QUESTION.md", "CLAIMS.json", "REVIEW.md", "evidence-report.json"])
    key = {"clew": {"review": {"needs_inspection": ["q2"]}}}
    # Act
    e = _effort.unit_effort(run, key, "slice")
    # Assert: calls q2 = 1/3 + 2 of 3; bytes q2 = 100 + 200 of 500
    assert (e["review_tool_calls"], e["share_calls_flagged"], e["share_bytes_flagged"], e["base_share_flagged"],
            e["targeted_calls_flagged"], e["targeted_calls_unflagged"], e["by_category"]["task"]["touches"]) == (
        {"live_paper_evidence_review": 1, "live_paper_evidence_claim": 2}, 0.7778, 0.6, 0.3333, 2, 0, 1)  # fmt: skip


def test_effort_attributes_raw_reads_to_the_claims_citing_the_file(tmp_path):
    # Arrange: q1 cites out/a.json; q2 and q3 both cite out/b.json; q1 flagged
    calls = [{"tool": "read_file", "args": {"path": "project/out/a.json"}, "result_bytes": 10},
             {"tool": "terminal", "args": {"command": f"cat {WT}/project/out/b.json"}, "result_bytes": 20},
             {"tool": "terminal", "args": {"command": "ls project"}, "result_bytes": 5}]  # fmt: skip
    run = _run_with(tmp_path, calls, ["CLAIMS.json", "project/out/a.json", "project/out/b.json"])
    key = {"clew": {"review": {"needs_inspection": ["q1"]}}}
    # Act
    e = _effort.unit_effort(run, key, "raw")
    # Assert: calls q1 = 1 of 2; bytes q1 = 10 of 30
    assert ({c: round(r["calls"], 2) for c, r in e["claims"].items()}, e["share_calls_flagged"], e["share_bytes_flagged"],
            e["targeted_calls_flagged"], e["targeted_calls_unflagged"]) == (
        {"q1": 1.0, "q2": 0.5, "q3": 0.5}, 0.5, 0.3333, 1, 2)  # fmt: skip


def test_effort_attributes_a_command_over_the_report_to_the_claim_ids_it_names(tmp_path):
    # Arrange
    calls = [{"tool": "terminal", "args": {"command": "jq '.claims[] | select(.claim_id==\"q3\")' evidence-report.json"}, "result_bytes": 7},
             {"tool": "terminal", "args": {"command": "python -m json.tool evidence-report.json"}, "result_bytes": 9}]  # fmt: skip
    run = _run_with(tmp_path, calls, ["CLAIMS.json", "evidence-report.json"])
    key = {"clew": {"review": {"needs_inspection": ["q3"]}}}
    # Act
    e = _effort.unit_effort(run, key, "slice")
    # Assert: q3 = 1 + 1/3 of 2 calls
    assert (e["share_calls_flagged"], e["targeted_calls_flagged"], e["targeted_calls_unflagged"]) == (0.6667, 1, 0)


@pytest.mark.parametrize("flagged", [[], ["q1", "q2", "q3"]], ids=["none", "all"])
def test_effort_share_is_undefined_without_a_contrast(tmp_path, flagged):
    # Arrange
    calls = [{"tool": "mcp__live_paper__live_paper_evidence_claim", "args": {"claim_id": "q1"}, "result_bytes": 5}]
    run = _run_with(tmp_path, calls, ["CLAIMS.json"])
    # Act
    e = _effort.unit_effort(run, {"clew": {"review": {"needs_inspection": flagged}}}, "slice")
    # Assert
    assert (e["share_calls_flagged"], e["share_bytes_flagged"]) == (None, None)


def test_effort_summary_reports_medians_per_condition():
    # Arrange
    doc = {f"u{i}": {"condition": c, "available": True, "share_calls_flagged": s, "share_bytes_flagged": s,
                     "base_share_flagged": 0.25, "targeted_calls_flagged": i, "targeted_calls_unflagged": 0,
                     "review_tool_calls": {"live_paper_evidence_review": 1, "live_paper_evidence_claim": i}}
           for i, (c, s) in enumerate([("slice", 0.5), ("slice", 0.75), ("raw", None)])}  # fmt: skip
    # Act
    summ = _effort.summary(doc)
    # Assert
    assert (summ["slice"]["units_with_share"], summ["slice"]["share_calls_flagged"], summ["slice"]["share_minus_base"],
            summ["raw"]["units_with_share"], summ["slice"]["review_tool_calls"]["live_paper_evidence_claim"],
            "| slice |" in _effort.table(summ)) == (2, 0.625, 0.375, 0, 1, True)  # fmt: skip
