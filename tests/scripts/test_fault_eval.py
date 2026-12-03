"""scripts._fault_eval (E3): plant primitives, candidates, scoring, and one
real project through the real stack (solver image + private PostgreSQL).

Nothing is mocked. The pure tests act on real bytes / real source text; the
twin test executes a real twin under the test venv's scitex-io; the stack
test builds a real probe project in the solver image, plants every
applicable fault class in isolated copies and checks Clew's verdict against
what was planted. It is skipped only when the image or the private
PostgreSQL socket is absent on this host.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from scripts._fault_eval._faults import (
    EXPECTED,
    FAULTS,
    Graph,
    candidates,
    plan_project,
)
from scripts._fault_eval._plantlib import (
    EDIT_MARK,
    mutate_code,
    mutate_data,
    out_tail,
    perturb_value,
    raw_bytes,
    twin_output,
    twin_path,
    twin_source,
)
from scripts._fault_eval._score import localised, outcome, reported, table


# ---------------------------------------------------------------- primitives
def test_mutate_data_changes_the_last_digit_and_keeps_the_format():
    # Arrange
    data = b"id,n\na,12\nb,30\n"
    # Act
    out = mutate_data(data)
    # Assert
    assert out == b"id,n\na,12\nb,31\n"


@pytest.mark.parametrize("data", [b"\x00\x01\xff", b"no digits here\n", b""])
def test_mutate_data_always_changes_bytes(data):
    # Arrange
    before = bytes(data)
    # Act
    out = mutate_data(data)
    # Assert
    assert out != before


def _loads(b: bytes):
    return json.loads(b)  # stx-allow: STX-IO006


def _dumps(obj) -> bytes:
    return json.dumps(obj).encode()  # stx-allow: STX-IO006


def test_mutate_code_edits_the_first_code_cell_of_a_notebook():
    # Arrange
    nb = {"cells": [{"cell_type": "markdown", "source": ["# t"]},
                    {"cell_type": "code", "source": ["x = 1\n", "y = 2"]},
                    {"cell_type": "code", "source": "z = 3"}], "nbformat": 4}  # fmt: skip
    # Act
    out = _loads(mutate_code(_dumps(nb), ".ipynb"))
    # Assert
    assert [c["source"] for c in out["cells"]] == [["# t"], f"x = 1\ny = 2\n{EDIT_MARK}\n", "z = 3"]  # fmt: skip


def test_mutate_code_appends_a_line_to_a_script():
    # Arrange
    src = b"print(1)"
    # Act
    out = mutate_code(src, ".py")
    # Assert
    assert out == f"print(1)\n{EDIT_MARK}\n".encode()


@pytest.mark.parametrize(("value", "want"), [("36", "55"), ("0.250", "1.375"), ("p = 0.5 (n=3)", "p = 1.8 (n=3)"), ("-2", "-1")])  # fmt: skip
def test_perturb_value_is_a_transcription_with_the_same_precision(value, want):
    # Arrange
    claimed = value
    # Act
    out = perturb_value(claimed)
    # Assert
    assert out == want


def test_perturb_value_without_a_number_is_not_applicable():
    # Arrange
    claimed = "significant"
    # Act
    out = perturb_value(claimed)
    # Assert
    assert out is None


@pytest.mark.parametrize(("text", "value", "want"), [
    ("exp1: mean = 0.250", 0.25, "exp1: mean = 1.375"),      # a label digit is not the value
    ("q3 accuracy 45.3%", 0.453, "q3 accuracy 68.9%"),       # proportion written as a percent
    ("r = 0.71 (n = 30)", {"r": 0.71, "n": 30}, None),       # two numbers state values: ambiguous
    ("run 2 of 3", None, None),                              # no structured value, two numbers
    ("p = 0.003", None, "p = 1.004"),                        # no structured value, one number
    ("model exp2", 0.25, None),                              # the value is not written at all
])  # fmt: skip
def test_transcription_changes_the_number_that_states_the_value(text, value, want):
    # Arrange
    from scripts._fault_eval._plantlib import stated_number

    # Act
    m = stated_number(text, value)
    out = perturb_value(text, m) if m else None
    # Assert
    assert out == want


def test_transcription_plant_is_refused_and_counted_when_the_value_is_not_in_the_text():
    # Arrange: claim text "exp2" (a label) with a registered value 0.25
    inv = _inventory()
    inv["claims"][0].update(claim_value="model exp2", value=0.25)
    g = Graph(inv)
    # Act
    copies, avail = plan_project(g, "k", seed=1, per_class=1)
    tt = [c for c in copies if c["fault"] == "transcription_text"]
    # Assert
    assert (avail["transcription_text"], [c["ops"] for c in tt], bool(tt and tt[0].get("refused"))) == (1, [[]], True)  # fmt: skip


def test_projects_failing_only_strict_are_scored_on_default_verify_and_reported():
    # Arrange
    from scripts._fault_eval._run import verify_mode
    from scripts._fault_eval._score import baseline_table

    b = lambda s, d, se=None: {"baseline_verify_strict_rc": s, "baseline_verify_default_rc": d,
                               "baseline_verify_strict_exit": se}  # fmt: skip
    projects = [{"key": "a", "build": b(0, 0), "verify_mode": "strict"},
                {"key": "b", "build": b(24, 0, "VALUE_UNCHECKED"), "verify_mode": "default"},
                {"key": "c", "build": b(11, 11, "SOURCE_MISSING"), "verify_mode": None}]  # fmt: skip
    # Act
    modes = [verify_mode(p["build"]) for p in projects]
    md = baseline_table(projects)
    # Assert
    assert (modes, "| 1/3 = 0.33 | 11 SOURCE_MISSING: c; 24 VALUE_UNCHECKED: b |" in md,
            "scored on **default** verify: 1 (b)" in md) == (["strict", "default", None], True, True)  # fmt: skip


def test_score_reads_the_requested_verdict():
    # Arrange: strict fails on a warning-class code, default passes
    from scripts._fault_eval._score import score

    ver = _ver(24, {"c1": "VALUE_UNCHECKED"})
    ver["verify_default"] = {
        "rc": 0,
        "json": {"claims": [{"claim_id": "c1", "outcome": "OK"}]},
    }
    plant = {"fault": "control_copy", "node": None}
    # Act
    got = [score(plant, ver, m)["detected"] for m in ("strict", "default")]
    # Assert
    assert got == [True, False]


def test_a_warning_outcome_is_not_a_blamed_claim():
    # Arrange: default verify; the planted claim fails, a pre-existing claim only warns
    ver = _ver(21, {"c1": "VALUE_MISMATCH", "c2": "VALUE_UNCHECKED"})
    ver["verify_strict"]["json"]["claims"][1]["severity"] = "warning"
    plant = {"fault": "transcription_text", "node": "claim:c1"}
    # Act
    rep = reported(ver)
    # Assert
    assert (rep["failing"], localised(plant, rep)) == ({"c1": "VALUE_MISMATCH"}, True)


def test_raw_bytes_keeps_the_value_but_not_the_hash():
    # Arrange
    text, binary = b'{"v": 1}', b"\xff\x00"
    # Act
    got = (raw_bytes(text), raw_bytes(binary))
    # Assert
    assert got == (b'{"v": 1}\n', b"\xff\x00")


def test_out_tail_strips_session_run_dirs_and_maps_to_the_twin():
    # Arrange
    script = "/work/project/scripts/a.py"
    src = "/work/project/scripts/a_out/FINISHED_SUCCESS/2026Y-11M-18D-03h04m51s_gVbN-main/t/x.csv"  # fmt: skip
    twin_outs = ["/work/project/scripts/a_twin_out/t/x.csv", "/work/project/scripts/a_twin_out/y.csv"]  # fmt: skip
    # Act
    got = (
        out_tail(src, script),
        twin_output(src, script, twin_outs),
        twin_path(script),
    )
    # Assert
    assert got == ("t/x.csv", twin_outs[0], "/work/project/scripts/a_twin.py")


def test_twin_source_inserts_the_prelude_after_docstring_and_future_imports():
    # Arrange
    src = '"""doc"""\nfrom __future__ import annotations\nimport os\nX = 1\n'
    # Act
    tw = twin_source(src)
    # Assert
    head = tw.split("# --- E3 plant")[0]
    assert (head, tw.endswith("import os\nX = 1\n"), compile(tw, "t", "exec") is not None) == (
        '"""doc"""\nfrom __future__ import annotations\n\n', True, True)  # fmt: skip


def test_twin_really_perturbs_what_it_saves_through_scitex_io(tmp_path: Path):
    # Arrange: a real script saving through scitex-io, and its broken twin
    pytest.importorskip("scitex_io")
    absolute = tmp_path / "shared" / "r.json"
    body = ("import sys\nimport scitex_io\nimport scitex_clew\nobj = {'n': 4, 'x': 0.5, 's': 'k'}\n"
            "scitex_io.save(obj, 'r.json')\nscitex_io.save(obj, sys.argv[1])\n")  # fmt: skip
    (tmp_path / "a_twin.py").write_text(twin_source(body))
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "SCITEX_DIR": str(tmp_path / ".scitex")}  # fmt: skip
    # Act
    subprocess.run([sys.executable, str(tmp_path / "a_twin.py"), str(absolute)], env=env, cwd=tmp_path, check=True, capture_output=True)  # fmt: skip
    # Assert: perturbed numbers; the absolute target moved under the twin's own output dir
    moved = tmp_path / "a_twin_out" / "abs" / str(absolute).lstrip("/")
    assert (_loads((tmp_path / "a_twin_out" / "r.json").read_bytes()), _loads(moved.read_bytes()), absolute.exists()) == (
        {"n": 7, "x": 1.75, "s": "k"}, {"n": 7, "x": 1.75, "s": "k"}, False)  # fmt: skip


# ---------------------------------------------------------------- candidates
def _inventory() -> dict:
    """A recorded two-run project: data -> run A -> mid.csv -> run B -> out.json,
    B also reads an imported module and an external file."""
    P = "/work/project"
    sl = {"runs": ["A", "B"], "files": [
        {"path": f"{P}/data/in.csv"}, {"path": f"{P}/a_out/mid.csv"}, {"path": f"{P}/lib/m.py"},
        {"path": "/home/agent/shared/t.csv", "external": True}, {"path": f"{P}/b_out/out.json"}],
        "edges": [{"source": f"file:{P}/data/in.csv", "target": "run:A", "kind": "input"},
                  {"source": "run:A", "target": f"file:{P}/a_out/mid.csv", "kind": "output"},
                  {"source": f"file:{P}/a_out/mid.csv", "target": "run:B", "kind": "input"},
                  {"source": f"file:{P}/lib/m.py", "target": "run:B", "kind": "input"},
                  {"source": "file:/home/agent/shared/t.csv", "target": "run:B", "kind": "input"},
                  {"source": "run:B", "target": f"file:{P}/b_out/out.json", "kind": "output"}]}  # fmt: skip
    runs = [{"session_id": "A", "script_path": f"{P}/a.py", "metadata": {"argv": ["a.py"], "cwd": P}},
            {"session_id": "B", "script_path": f"{P}/b.py", "metadata": {"argv": ["b.py", "--k", "1"], "cwd": P}}]  # fmt: skip
    claims = [{"claim_id": "c1", "claim_value": "0.42", "source_file": f"{P}/b_out/out.json",
               "source_keys": {".": {"pointer": "/v"}}, "status": "verified"}]  # fmt: skip
    return {"claims": claims, "runs": runs, "slices": {"c1": {"json": sl}}}


def test_candidates_follow_the_recorded_graph():
    # Arrange
    g = Graph(_inventory())
    # Act
    got = {f: candidates(g, f) for f in FAULTS}
    # Assert
    P = "/work/project"
    assert got == {"altered_input": [f"{P}/data/in.csv"], "stale_output": [f"{P}/b_out/out.json"],
                   "wrong_binding": ["c1"], "value_transcription": ["c1"], "transcription_text": [], "capture_loss": ["c1"],
                   "external_changed": ["/home/agent/shared/t.csv"], "external_missing": ["/home/agent/shared/t.csv"],
                   "code_edited": [f"{P}/a.py", f"{P}/b.py", f"{P}/lib/m.py"]}  # fmt: skip


def test_plan_is_reproducible_from_the_seed_and_has_controls():
    # Arrange
    g = Graph(_inventory())
    # Act
    a, avail = plan_project(g, "k", seed=7, per_class=2)
    b, _ = plan_project(g, "k", seed=7, per_class=2)
    # Assert
    twin = next(c for c in a if c["fault"] == "wrong_binding")["ops"][0]
    assert (a == b, avail["code_edited"], sum(c["fault"].startswith("control") for c in a),
            twin["argv"], twin["twin"]) == (True, 3, 2, ["b_twin.py", "--k", "1"], "/work/project/b_twin.py")  # fmt: skip


def test_descendants_of_an_input_are_its_downstream_outputs():
    # Arrange
    g = Graph(_inventory())
    # Act
    down = g.descendants("/work/project/data/in.csv")
    # Assert
    assert down == {"/work/project/a_out/mid.csv", "/work/project/b_out/out.json"}


# ---------------------------------------------------------------- scoring
def _ver(rc, outcomes: dict, blamed: dict | None = None) -> dict:
    rows = [{"claim_id": c, "outcome": o} for c, o in outcomes.items()]
    per = {c: {"source_file": f"/work/project/{c}.json",
               "chain": {"json": {"runs": [{"mismatched_files": (blamed or {}).get(c, [])}]}},
               "chain_slice": {"json": {"runs": [{"mismatched_files": (blamed or {}).get(c, [])}]}}}
           for c in outcomes}  # fmt: skip
    return {"verify_strict": {"rc": rc, "json": {"claims": rows}}, "claims": per}


def test_file_fault_is_localised_only_when_blame_is_the_planted_node_or_downstream():
    # Arrange
    plant = {
        "fault": "altered_input",
        "node": "file:/p/in.csv",
        "descendants": ["/p/mid.csv"],
    }
    right = _ver(18, {"c1": "STALE_LINEAGE"}, {"c1": ["/p/in.csv", "/p/mid.csv"]})
    wrong = _ver(18, {"c1": "STALE_LINEAGE"}, {"c1": ["/p/in.csv", "/p/other.csv"]})
    silent = _ver(0, {"c1": "OK"})
    # Act
    got = [localised(plant, reported(v)) for v in (right, wrong, silent)]
    # Assert
    assert got == [True, False, False]


def test_hash_mismatch_blames_the_claims_source():
    # Arrange
    plant = {
        "fault": "stale_output",
        "node": "file:/work/project/c1.json",
        "descendants": [],
    }
    # Act
    rep = reported(_ver(12, {"c1": "HASH_MISMATCH", "c2": "OK"}))
    # Assert
    assert (rep["files"], localised(plant, rep)) == (["/work/project/c1.json"], True)


def test_claim_fault_is_localised_only_on_exactly_that_claim():
    # Arrange
    plant = {"fault": "value_transcription", "node": "claim:c1"}
    # Act
    got = [localised(plant, reported(_ver(21, o))) for o in ({"c1": "VALUE_MISMATCH", "c2": "OK"},
                                                           {"c1": "VALUE_MISMATCH", "c2": "STALE_LINEAGE"})]  # fmt: skip
    # Assert
    assert got == [True, False]


def test_table_counts_plant_failures_and_false_alarms():
    # Arrange
    s = lambda rc, loc: {"rc": rc, "detected": rc != 0, "expected_code": rc in EXPECTED["stale_output"] or rc == 0,
                         "localised_chain": loc, "localised_slice": loc}  # fmt: skip
    rows = [{"fault": "stale_output", "status": "scored", "score": s(12, True)},
            {"fault": "stale_output", "status": "plant_failed"},
            {"fault": "control_copy", "status": "scored", "score": s(0, None)},
            {"fault": "control_touch", "status": "scored", "score": s(18, None)}]  # fmt: skip
    # Act
    md = table(rows, {"p": {"stale_output": 1}})
    # Assert
    line = next(r for r in md.splitlines() if r.startswith("| stale_output"))
    ctl = next(r for r in md.splitlines() if r.startswith("| **controls**"))
    assert ("| 1 | 1 / 0 | 1/1 = 1.00 |" in line, "false alarms 1/2 = 0.50" in ctl) == (
        True,
        True,
    )


@pytest.mark.parametrize(
    "fault, rc, want",
    [("value_transcription", 21, "contract"), ("value_transcription", 24, "unverifiable"),
     ("value_transcription", 0, "missed"), ("value_transcription", 18, "other"),
     ("wrong_binding", 24, "unverifiable"), ("capture_loss", 13, "contract"), ("altered_input", None, "missed")],
)  # fmt: skip
def test_outcome_puts_each_copy_in_exactly_one_category(fault, rc, want):
    # Act
    got = outcome(fault, rc)
    # Assert
    assert got == want


def test_table_reports_mismatch_unverifiable_and_missed_as_separate_columns():
    # Arrange
    s = lambda rc: {"rc": rc, "detected": rc != 0, "expected_code": rc == 21, "outcome": outcome("wrong_binding", rc),
                    "localised_chain": rc != 0, "localised_slice": rc != 0}  # fmt: skip
    rows = [{"fault": "wrong_binding", "status": "scored", "score": s(rc)} for rc in (21, 21, 24, 0)]
    # Act
    md = table(rows, {"p": {"wrong_binding": 1}})
    # Assert
    head = md.splitlines()[0].split(" | ")
    line = next(r for r in md.splitlines() if r.startswith("| wrong_binding")).split(" | ")
    col = {h.strip("| "): v.strip("| ") for h, v in zip(head, line)}
    assert (col["detected (non-zero, any code)"], col["detected, contract code (= expected exit code)"],
            col["flagged as unverifiable (24)"], col["detected, other code"], col["missed (0)"]) == (
        "3/4 = 0.75", "2/4 = 0.50", "1/4 = 0.25", "0/4 = 0.00", "1/4 = 0.25")  # fmt: skip


def test_table_derives_the_outcome_of_rows_scored_before_it_existed():
    # Arrange
    rows = [{"fault": "value_transcription", "status": "scored",
             "score": {"rc": 24, "detected": True, "expected_code": False, "localised_chain": True, "localised_slice": True}}]  # fmt: skip
    # Act
    md = table(rows, {"p": {"value_transcription": 1}})
    # Assert
    line = next(r for r in md.splitlines() if r.startswith("| value_transcription"))
    assert "| 1/1 = 1.00 | 0/1 = 0.00 | 1/1 = 1.00 | 0/1 = 0.00 | 0/1 = 0.00 |" in line


# ---------------------------------------------------------------- real stack
def _image() -> Path | None:
    try:
        from scripts._runner._files import read_json
        from scripts._runner._layout import IMAGE_MANIFEST, PG_SOCKET_DIR

        img = Path(read_json(IMAGE_MANIFEST)["image_path"])
    except (OSError, KeyError, ValueError):
        return None
    ok = img.is_file() and Path(PG_SOCKET_DIR).is_dir() and shutil.which("apptainer")
    return img if ok else None


@pytest.mark.skipif(
    _image() is None, reason="solver image or private PostgreSQL absent on this host"
)
def test_real_probe_every_applicable_fault_against_its_contract(tmp_path: Path):
    """probe ``external_input`` (a @session script reading a file outside the
    project, claim with a JSON-pointer locator): one copy per applicable
    class plus both controls, all through the real image and store."""
    # Arrange
    from scripts._fault_eval._build import drop_base
    from scripts._fault_eval._run import run_project

    # Act
    try:
        out = run_project("probe:external_input", _image(), tmp_path, seed=0, per_class=1, n_controls=1, jobs=4)  # fmt: skip
    finally:
        drop_base(tmp_path, "probe_external_input")
    # Assert
    res = {r["fault"]: (r["status"], (r.get("score") or {}).get("rc"), (r.get("score") or {}).get("localised_chain"))
           for r in out["results"]}  # fmt: skip
    assert res == {"stale_output": ("scored", 12, True), "wrong_binding": ("scored", 21, True),
                   "value_transcription": ("scored", 21, True), "capture_loss": ("scored", 13, True),
                   "external_changed": ("scored", 18, True), "external_missing": ("scored", 22, True),
                   "code_edited": ("scored", 18, True),
                   "control_copy": ("scored", 0, None), "control_touch": ("scored", 0, None)}  # fmt: skip
