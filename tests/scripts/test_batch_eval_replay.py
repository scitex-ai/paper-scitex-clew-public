"""scripts._batch_eval replay planning: cleaning, ordering, claim mapping, externals."""

import json
import os
from pathlib import Path

import pytest
from scripts._batch_eval._e2 import externals, place_externals
from scripts._batch_eval._inner import run_dir_twin
from scripts._batch_eval._replay_plan import (
    C_PROJECT,
    agent_project,
    claim_kwargs,
    dash_c_code,
    external_host_path,
    is_agent_script,
    map_session_ids,
    recover_dash_c,
    relocate,
    replay_steps,
    restore_requirements,
    stage_input_tree,
)
from scripts._batch_eval._replay_table import failure_class
from scripts._runner._files import manifest, manifest_diff

SID_A = "2026Y-01M-01D-00h00m10s_AbC1"
SID_B = "2026Y-01M-01D-00h00m20s_XyZ9"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    out = root / "scripts" / "01_x_out"
    for d in (out / "RUNNING" / f"{SID_A}-main", out / "FINISHED_SUCCESS" / f"{SID_B}-main", root / ".scitex" / "clew" / "runtime", root / "data"):  # fmt: skip
        d.mkdir(parents=True)
    (out / "FINISHED_SUCCESS" / f"{SID_B}-main" / "log.txt").write_text("x")
    (out / "result.json").write_text("{}")
    (root / "scripts" / "01_x.py").write_text("print(1)\n")
    (root / "data" / "in.csv").write_text("a\n1\n")
    (root / ".scitex" / "clew" / "runtime" / "claims.json").write_text("{}")
    os.symlink(f"scripts/01_x_out/FINISHED_SUCCESS/{SID_B}-main/log.txt", root / "log.txt")  # fmt: skip
    os.symlink("data", root / "datasets")
    os.symlink("/elsewhere/not/on/this/host", root / "outside")
    return root


def _manifest_of(final: Path, before: dict) -> dict:
    after = manifest(final)
    return {"before": before, "after": after, "diff": manifest_diff(before, after)}


def test_replay_tree_is_the_input_tree_plus_scripts_and_manuscript(
    project: Path, tmp_path: Path
):
    # Arrange: the prepared project held only data/in.csv; the agent added
    # a script, a config, a manuscript, a hand-made result and session output
    before = {"data/in.csv": manifest(project)["data/in.csv"]}
    (project / "config").mkdir()
    (project / "config" / "c.yaml").write_text("A: 1\n")
    (project / "answers.json").write_text("{}")
    (project / "hand_result.csv").write_text("x\n")
    (project / "DONE").write_text("done\n")
    wm = _manifest_of(project, before)
    # Act
    rep = stage_input_tree(project, wm, tmp_path / "tree", keep=["answers.json"])
    # Assert
    got = sorted(p.relative_to(tmp_path / "tree").as_posix() for p in (tmp_path / "tree").rglob("*")
                 if p.is_file() or p.is_symlink())  # fmt: skip
    assert (got, rep["input"], rep["kept"]) == (
        ["answers.json", "config/c.yaml", "data/in.csv", "datasets", "scripts/01_x.py"], ["data/in.csv"], ["answers.json"])  # fmt: skip


def test_replay_tree_holds_no_session_output_run_dir_link_or_clew_state(
    project: Path, tmp_path: Path
):
    # Arrange
    wm = _manifest_of(project, {"data/in.csv": manifest(project)["data/in.csv"]})
    # Act
    rep = stage_input_tree(project, wm, tmp_path / "tree")
    # Assert
    assert sorted(rep["dropped"]) == sorted([
        ".scitex/clew/runtime/claims.json", "log.txt", "outside", "scripts/01_x_out/result.json",
        f"scripts/01_x_out/FINISHED_SUCCESS/{SID_B}-main/log.txt"])  # fmt: skip


def test_replay_tree_keeps_the_agents_directories_but_not_their_outputs(
    project: Path, tmp_path: Path
):
    # Arrange: the agent made results/ and the run wrote a result into it
    (project / "results").mkdir()
    (project / "results" / "out.txt").write_text("1\n")
    wm = _manifest_of(project, {"data/in.csv": manifest(project)["data/in.csv"]})
    # Act
    rep = stage_input_tree(project, wm, tmp_path / "tree")
    # Assert
    tree = tmp_path / "tree"
    assert ((tree / "results").is_dir(), (tree / "results" / "out.txt").exists(),
            (tree / "scripts" / "01_x_out").exists(), "results" in rep["dirs"]) == (True, False, False, True)  # fmt: skip


def test_changed_input_script_is_the_agents_and_changed_data_is_the_original(
    tmp_path: Path,
):
    # Arrange
    orig, final = tmp_path / "orig", tmp_path / "final"
    for root, code, data in ((orig, "a = 1\n", "1\n"), (final, "a = 2\n", "2\n")):
        (root / "scripts").mkdir(parents=True)
        (root / "scripts" / "lib.py").write_text(code)
        (root / "in.csv").write_text(data)
    wm = _manifest_of(final, manifest(orig))
    # Act
    rep = stage_input_tree(final, wm, tmp_path / "tree", original=orig)
    # Assert
    assert ((tmp_path / "tree/scripts/lib.py").read_text(), (tmp_path / "tree/in.csv").read_text(),
            rep["input_changed_agent"], rep["input_original"]) == ("a = 2\n", "1\n", ["scripts/lib.py"], ["in.csv"])  # fmt: skip


@pytest.mark.parametrize("rel, want", [
    ("scripts/01_x.py", True), ("config/a.yaml", True), ("config/p.json", True), ("nb/a.ipynb", True),
    ("results.json", False), ("data/t.csv", False), ("scripts/01_x_out/helper.py", False),
    (".scitex/clew/x.py", False), ("DONE", False),
])  # fmt: skip
def test_agent_script_is_code_or_config_outside_session_output(rel, want):
    # Arrange
    path = rel
    # Act
    got = is_agent_script(path)
    # Assert
    assert got is want


@pytest.mark.parametrize(
    "command, code",
    [
        ("cd /p && python3 -c \"import x\nprint(1)\" 2>&1 | tail -3", "import x\nprint(1)"),
        ("timeout 60 /usr/bin/python -c 'a=1'", "a=1"),
        ("python3 scripts/01.py", None),
    ],
)  # fmt: skip
def test_dash_c_code_extracts_the_code_argument(command, code):
    # Arrange
    cmd = command
    # Act
    got = dash_c_code(cmd)
    # Assert
    assert got == code


def test_recover_dash_c_takes_latest_matching_command_within_window():
    # Arrange
    cmds = [(1_000.0, "python3 -c 'old'"), (5_000.0, "ls"), (9_000.0, "python3 -c 'new'")]  # fmt: skip
    # Act
    hit, miss = recover_dash_c(cmds, 10_000.0), recover_dash_c(cmds, 500_000.0, window_s=60)  # fmt: skip
    # Assert
    assert (hit, miss) == ({"code": "new", "lag_s": 1.0}, None)


def test_replay_steps_orders_records_and_recovers_dash_c_from_transcript(
    tmp_path: Path,
):
    # Arrange
    tr = tmp_path / "transcript.jsonl"
    ev = {"type": "tool_use", "name": "terminal", "timestamp": 1_767_225_605_000,
          "input": {"command": "cd /work/project && python3 -c 'print(2)'"}}  # fmt: skip
    tr.write_text(json.dumps(ev) + "\n")  # stx-allow: STX-IO006
    runs = [
        {"session_id": SID_B, "status": "success", "script_path": "/work/project/s.py", "started_at": "2026-01-01T00:00:20",
         "metadata": {"argv": ["s.py"], "cwd": "/work/project/code", "python": {"executable": "/opt/venv-agent/bin/python3"}}},
        {"session_id": SID_A, "status": "success", "script_path": "/x/_start.py", "started_at": "2026-01-01T00:00:10",
         "metadata": {"argv": ["-c"], "cwd": "/work/project"}},
    ]  # fmt: skip
    # Act
    steps = replay_steps(runs, tr)
    # Assert
    assert [(s["orig_session_id"], s["argv"], s["cwd"], s["source"]) for s in steps] == [
        (SID_A, ["-c", "print(2)"], "/work/project", "transcript"),
        (SID_B, ["s.py"], "/work/project/code", "record"),
    ]  # fmt: skip


def test_replay_steps_marks_dash_c_without_transcript_unrecoverable():
    # Arrange
    runs = [{"session_id": SID_A, "status": "success", "started_at": "2026-01-01T00:00:10", "metadata": {"argv": ["-c"]}}]  # fmt: skip
    # Act
    steps = replay_steps(runs, None)
    # Assert
    assert steps[0]["source"] == "unrecoverable" and steps[0]["argv"] is None


def test_restore_requirements_excludes_the_stack_under_test():
    # Arrange
    drift = {"added": {"wfdb": "4.3.1", "scitex-clew": "9.9"}, "changed": {"numpy": {"from": "1", "to": "2.0"}}}  # fmt: skip
    # Act
    got = restore_requirements(drift)
    # Assert
    assert got == ["numpy==2.0", "wfdb==4.3.1"]


def test_claim_kwargs_maps_session_ids_and_restores_registered_key_form():
    # Arrange
    claim = {"claim_id": "q1", "file_path": "/work/project/a.json", "claim_type": "value", "claim_value": "3",
             "source_session": SID_A, "source_file": f"/work/project/s_out/RUNNING/{SID_A}-main/o.json",
             "source_keys": {".": {"pointer": "/q1"}}, "tolerance": None, "line_number": None, "value": 3}  # fmt: skip
    # Act
    kw = claim_kwargs(claim, {SID_A: SID_B})
    # Assert
    assert kw == {
        "file_path": "/work/project/a.json", "claim_type": "value", "claim_value": "3",
        "source_file": f"/work/project/s_out/RUNNING/{SID_B}-main/o.json", "source_session": SID_B,
        "claim_id": "q1", "value": 3, "source_keys": {".": "/q1"},
    }  # fmt: skip


def test_map_session_ids_leaves_unknown_ids():
    # Arrange
    text = f"a/{SID_A}/b/{SID_B}"
    # Act
    got = map_session_ids(text, {SID_A: "NEW"})
    # Assert
    assert got == f"a/NEW/b/{SID_B}"


def test_external_host_path_uses_longest_prefix(tmp_path: Path):
    # Arrange
    roots = {"/tmp": tmp_path / "t", "/tmp/deep": tmp_path / "d"}
    # Act
    got = [external_host_path(p, roots) for p in ("/tmp/a/x", "/tmp/deep/y", "/opt/z")]
    # Assert
    assert got == [tmp_path / "t/a/x", tmp_path / "d/y", None]


def test_externals_lists_required_not_bundled_and_out_of_project_files():
    # Arrange
    sl = {"required_not_bundled": [{"path": "/tmp/e/a.csv", "hash": "h1"}],
          "files": [{"path": "/work/project/in.csv", "hash": "h2", "external": False},
                    {"path": "/home/agent/x.txt", "hash": "h3"}]}  # fmt: skip
    # Act
    got = externals(sl)
    # Assert
    assert got == [{"path": "/home/agent/x.txt", "hash": "h3"}, {"path": "/tmp/e/a.csv", "hash": "h1"}]  # fmt: skip


def test_place_externals_copies_tmp_and_home_and_binds_the_rest(tmp_path: Path):
    # Arrange
    host = tmp_path / "replay"
    for rel in ("work/tmp/e/a.csv", "home/x.txt", "data/z.bin"):
        (host / rel).parent.mkdir(parents=True, exist_ok=True)
        (host / rel).write_text(rel)
    roots = {"/tmp": host / "work/tmp", "/home/agent": host / "home", "/srv": host / "data"}  # fmt: skip
    exts = [{"path": p} for p in ("/tmp/e/a.csv", "/home/agent/x.txt", "/srv/z.bin", "/tmp/gone")]  # fmt: skip
    stage = tmp_path / "stage"
    # Act
    res = place_externals(exts, roots, stage)
    # Assert
    assert {
        "tmp copy": (stage / "extwork/tmp/e/a.csv").read_text(),
        "home copy": (stage / "home/x.txt").read_text(),
        "binds": res["binds"],
        "unavailable": res["unavailable"],
    } == {
        "tmp copy": "work/tmp/e/a.csv",
        "home copy": "home/x.txt",
        "binds": [(host / "data/z.bin", "/srv/z.bin:ro")],
        "unavailable": ["/tmp/gone"],
    }


def test_run_dir_twin_finds_the_output_under_the_reexecuted_session_dir(tmp_path: Path):
    # Arrange
    new = tmp_path / "s_out" / "FINISHED_SUCCESS" / f"{SID_B}-main" / "o.json"
    new.parent.mkdir(parents=True)
    new.write_text("{}")
    old = str(tmp_path / "s_out" / "RUNNING" / f"{SID_A}-main" / "o.json")
    # Act
    got = run_dir_twin(old, {SID_A: SID_B})
    # Assert
    assert got == new


def test_run_dir_twin_is_none_for_a_path_outside_any_run_dir(tmp_path: Path):
    # Arrange
    path = str(tmp_path / f"{SID_A}.json")
    # Act
    got = run_dir_twin(path, {SID_A: SID_B})
    # Assert
    assert got is None


@pytest.mark.parametrize(
    "suff, rerun, prefix",
    [
        ({"externals_unavailable": ["/tmp/x"]}, {}, "external input"),
        ({}, {"runs": [{"rc": 1, "tail": "ModuleNotFoundError: No module named 'q'"}]}, "imported package absent"),
        ({}, {"runs": [{"rc": 1, "tail": "ModuleNotFoundError"}], "pip_result": {"rc": 1}}, "recorded package not installable"),
        ({}, {"runs": [{"rc": 2, "tail": "Argument expected for the -c option"}]}, "session started from"),
        ({}, {"runs": [{"rc": 1, "tail": "FileNotFoundError: x"}]}, "file the code reads"),
        ({}, {"runs": [{"rc": 0}], "target_hash_after": None}, "re-execution does not produce"),
        ({}, {"runs": [{"rc": 0}], "target_hash_after": "h"}, "re-produced file differs"),
    ],
)  # fmt: skip
def test_failure_class_is_general(suff, rerun, prefix):
    # Arrange
    s, r = suff, rerun
    # Act
    got = failure_class(s, r)
    # Assert
    assert got.startswith(prefix)


# --------------------------------------------- runs recorded at another path
SAC_WT = "/scratch/u/runs/r1/project/.worktrees/task"


def test_externals_judges_inside_against_the_agents_own_project_path():
    # Arrange: a SAC run's records name its worktree path, not /work/project
    sl = {"files": [{"path": f"{SAC_WT}/in.csv", "hash": "h1"}, {"path": "/home/agent/x.txt", "hash": "h2"}]}  # fmt: skip
    # Act
    got = externals(sl, SAC_WT)
    # Assert
    assert got == [{"path": "/home/agent/x.txt", "hash": "h2"}]


@pytest.mark.parametrize(
    "res, want",
    [({"container_project": C_PROJECT}, C_PROJECT),
     ({"launcher": "sac", "container_project": SAC_WT}, SAC_WT),
     ({"launcher": "sac", "agent_workdir": SAC_WT}, SAC_WT),
     ({}, C_PROJECT)],
)  # fmt: skip
def test_agent_project_is_where_the_agent_worked(res, want):
    # Arrange
    r = res
    # Act
    got = agent_project(r)
    # Assert
    assert got == want


def test_relocate_moves_step_and_claim_paths_under_the_replay_project():
    # Arrange
    plan = {"steps": [{"argv": [f"{SAC_WT}/scripts/a.py", "--x", f"--cfg={SAC_WT}/c.yaml"], "cwd": SAC_WT,
                       "script_path": f"{SAC_WT}/scripts/a.py", "python": "/opt/venv-agent/bin/python"}],
            "claims": [{"file_path": f"{SAC_WT}/paper.md", "source_file": f"{SAC_WT}/out/r.json", "claim_id": "q1"}],
            "restore": []}  # fmt: skip
    # Act
    got = relocate(plan, SAC_WT)
    # Assert
    assert (got["steps"][0]["argv"], got["steps"][0]["cwd"], got["steps"][0]["python"], got["claims"][0]["source_file"],
            got["relocated_from"]) == (
        [f"{C_PROJECT}/scripts/a.py", "--x", f"--cfg={C_PROJECT}/c.yaml"], C_PROJECT, "/opt/venv-agent/bin/python",
        f"{C_PROJECT}/out/r.json", SAC_WT)  # fmt: skip


def test_relocate_leaves_a_plan_recorded_at_the_replay_project_unchanged():
    # Arrange
    plan = {"steps": [{"argv": ["a.py"], "cwd": C_PROJECT}], "claims": []}
    # Act
    got = relocate(plan, C_PROJECT)
    # Assert
    assert got is plan
