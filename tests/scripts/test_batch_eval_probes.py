"""scripts._batch_eval probes: specs, staging, plans, judging, link recreation."""

import os
from pathlib import Path

import pytest
from scripts._batch_eval._e1 import pooled
from scripts._batch_eval._e2 import run_argv, run_step
from scripts._batch_eval._inner import recreate_links
from scripts._batch_eval._probes import (
    PROBES_DIR,
    judge,
    load_probe,
    probe_names,
    probe_plan,
    stage_probe,
    table,
)
from scripts._runner._files import write_json

#: The capture paths the probes must cover (one probe each, at least).
_REQUIRED = {"dash_c", "exec_code", "external_input", "external_missing", "rundir_claim", "symlinks", "third_party",
             "nonvcs_layout", "nb_stxio", "nb_run_script", "nb_plain_read", "minimal_decoy", "killed_run"}  # fmt: skip


def test_every_required_capture_path_has_a_probe():
    # Arrange
    required = _REQUIRED
    # Act
    names = set(probe_names())
    # Assert
    assert required <= names


@pytest.mark.parametrize("name", sorted(_REQUIRED))
def test_probe_spec_is_complete_and_its_files_exist(name):
    # Arrange
    spec = load_probe(name)
    # Act
    files = [PROBES_DIR / name / st["command_file"] for st in spec["steps"] if st.get("command_file")]  # fmt: skip
    files += [PROBES_DIR / name / src for src in (spec.get("externals") or {}).values()]
    # Assert
    assert (
        (PROBES_DIR / name / "project").is_dir(),
        [str(f) for f in files if not f.is_file()],
        isinstance(spec["expect"]["verify_strict_rc"], int),
        isinstance(spec["expect"]["sufficient"], bool),
    ) == (True, [], True, True)


def test_stage_probe_creates_links_verbatim_and_places_externals(tmp_path: Path):
    # Arrange
    spec = load_probe("symlinks")
    work, home = tmp_path / "workdir", tmp_path / "home"
    # Act
    stage_probe("symlinks", spec, work, home)
    # Assert
    assert {link: os.readlink(work / link) for link, _ in spec["links"]} == dict(
        spec["links"]
    )


def test_stage_probe_places_an_external_under_home(tmp_path: Path):
    # Arrange
    spec = load_probe("external_input")
    work, home = tmp_path / "workdir", tmp_path / "home"
    # Act
    stage_probe("external_input", spec, work, home)
    # Assert
    assert (home / "shared" / "table.csv").read_text() == (PROBES_DIR / "external_input" / "external" / "table.csv").read_text()  # fmt: skip


def test_stage_probe_refuses_an_external_outside_home(tmp_path: Path):
    # Arrange
    spec = {**load_probe("external_input"), "externals": {"/srv/x.csv": "external/table.csv"}}  # fmt: skip
    # Act
    try:
        stage_probe("external_input", spec, tmp_path / "w", tmp_path / "h")
        error = None
    except ValueError as exc:
        error = str(exc)
    # Assert
    assert error is not None and "must lie under /home/agent" in error


def test_probe_plan_inlines_a_command_file_as_python_c():
    # Arrange
    spec = load_probe("dash_c")
    # Act
    plan = probe_plan("dash_c", spec)
    # Assert
    step = plan["steps"][0]
    assert (step["argv"][0], step["argv"][1], plan["claims"]) == (
        "-c",
        (PROBES_DIR / "dash_c" / "command.txt").read_text(),
        [],
    )


def test_probe_plan_keeps_non_session_steps_marked():
    # Arrange
    spec = load_probe("external_missing")
    # Act
    plan = probe_plan("external_missing", spec)
    # Assert
    assert [s["session"] for s in plan["steps"]] == [True, False]


def _outcome(rc=0, verify=0, sufficient=True, n_sessions=1):
    return {
        "steps": [{"rc": rc, "new_sessions": [f"s{i}" for i in range(n_sessions)]}],
        "verify_strict_rc": verify,
        "e2": {"claims": {"c1": {"sufficiency": {"sufficient": sufficient}}}},
    }


def _slices(links=(), packages=None, required=0, files=(), source="/work/project/x.json"):  # fmt: skip
    j1 = {"links": [{"link": f"/work/project/{x}"} for x in links],
          "environment": {"packages": packages or {}},
          "required_not_bundled": [{"path": f"/home/agent/{i}"} for i in range(required)],
          "files": [{"path": f"/work/project/{f}"} for f in files]}  # fmt: skip
    return {"slices": {"c1": {"1": {"json": j1}}}, "claims": [{"source_file": source}]}


def test_judge_passes_when_every_expectation_holds():
    # Arrange
    spec = load_probe("symlinks")
    # Act
    got = judge(spec, _outcome(), _slices(links=["a", "alias", "b", "c.yaml", "sub/config"]))  # fmt: skip
    # Assert
    assert got == {"pass": True, "checks": {"steps_ran": True, "verify_strict_rc": True, "claims_registered": True,
                                            "sufficiency": True, "links_include": True}}  # fmt: skip


@pytest.mark.parametrize(
    "outcome, failed",
    [
        (_outcome(verify=11), "verify_strict_rc"),
        (_outcome(sufficient=False), "sufficiency"),
        (_outcome(rc=1), "steps_ran"),
        (_outcome(n_sessions=0), "steps_ran"),
    ],
)  # fmt: skip
def test_judge_fails_on_the_broken_expectation(outcome, failed):
    # Arrange
    spec = load_probe("third_party")
    # Act
    got = judge(spec, outcome, _slices(packages={"numpy": "2", "pyyaml": "6"}))
    # Assert
    assert (got["pass"], [k for k, v in got["checks"].items() if not v]) == (False, [failed])  # fmt: skip


@pytest.mark.parametrize(
    "rc1, status, failed",
    [(-9, "killed", []), (137, "killed", []), (0, "killed", ["steps_ran"]), (-9, "running", ["run_status"])],
)  # fmt: skip
def test_judge_of_the_killed_run_expects_the_kill_and_a_killed_record(
    rc1, status, failed
):
    # Arrange: step 1 is SIGKILLed (its declared expect_rc), step 2 exits 0
    spec = load_probe("killed_run")
    out = {
        **_outcome(verify=18, sufficient=False),
        "steps": [
            {"rc": rc1, "new_sessions": ["s0"]},
            {"rc": 0, "new_sessions": ["s1"]},
        ],
    }
    sl = _slices(files=["data/a.csv", "scripts/01_partial_out/partial.csv"])
    sl["runs"] = [{"script_path": "/work/project/scripts/01_partial.py", "status": status},
                  {"script_path": "/work/project/scripts/02_report.py", "status": "success"}]  # fmt: skip
    # Act
    got = judge(spec, out, sl)
    # Assert
    assert [k for k, v in got["checks"].items() if not v] == failed


def test_judge_expects_insufficiency_and_exit_22_for_the_missing_external():
    # Arrange
    spec = load_probe("external_missing")
    # Act
    got = judge(spec, _outcome(verify=22, sufficient=False), _slices(required=1))
    # Assert
    assert got["pass"] is True


def test_stage_probe_leaves_a_non_vcs_probe_without_a_repository(tmp_path: Path):
    # Arrange
    spec = load_probe("nonvcs_layout")
    work = tmp_path / "workdir"
    # Act
    stage_probe("nonvcs_layout", spec, work, tmp_path / "home")
    # Assert
    assert (spec["vcs"], (work / ".git").exists(), sorted(p.name for p in work.iterdir())) == (
        False, False, ["config", "data", "scripts"])  # fmt: skip


@pytest.mark.parametrize("name", ["nb_stxio", "nb_run_script", "nb_plain_read"])
def test_notebook_probe_executes_its_notebook_headless(name):
    # Arrange
    spec = load_probe(name)
    # Act
    argv = probe_plan(name, spec)["steps"][0]["argv"]
    nb = PROBES_DIR / name / "project" / argv[-1]
    # Assert
    assert (argv[:5], nb.suffix, nb.is_file()) == (
        ["-m", "nbconvert", "--to", "notebook", "--execute"], ".ipynb", True)  # fmt: skip


def _runs(*roots):
    return [{"metadata": {"capture": {"project_root": r}}} for r in roots]


@pytest.mark.parametrize(
    "runs, required, failed",
    [
        (_runs("/work/project"), 0, []),
        (_runs("/work/project/scripts"), 0, ["project_root"]),
        (_runs("/work/project", "/work/project/scripts"), 0, ["project_root"]),
        ([], 0, ["project_root"]),
        (_runs("/work/project"), 1, ["required_not_bundled_max"]),
    ],
)  # fmt: skip
def test_judge_checks_the_project_root_and_no_externals_of_a_non_vcs_probe(runs, required, failed):  # fmt: skip
    # Arrange
    spec = load_probe("nonvcs_layout")
    sl = {**_slices(required=required, files=["config/PARAMS.yaml", "data/x.csv"]), "runs": runs}  # fmt: skip
    # Act
    got = judge(spec, _outcome(), sl)
    # Assert
    assert [k for k, v in got["checks"].items() if not v] == failed


def test_judge_checks_the_claim_source_followed_the_run_dir():
    # Arrange
    spec = load_probe("rundir_claim")
    stale = _slices(
        source="/work/project/scripts/run_out/RUNNING/sid-main/summary.json"
    )
    # Act
    got = judge(spec, _outcome(), stale)
    # Assert
    assert got["checks"]["claim_source"] is False


def test_recreate_links_makes_in_project_links_and_a_chain_resolves(tmp_path: Path):
    # Arrange
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "x.csv").write_text("1\n")
    links = [{"link": "/work/project/a", "recreate": "b"}, {"link": "/work/project/b", "recreate": "data"},
             {"link": "/elsewhere/c", "recreate": "/x"}]  # fmt: skip
    # Act
    made = recreate_links(links, tmp_path)
    # Assert
    assert (made, (tmp_path / "a" / "x.csv").read_text()) == (["a", "b"], "1\n")


def test_recreate_links_leaves_an_existing_path_alone(tmp_path: Path):
    # Arrange
    (tmp_path / "a").write_text("kept")
    # Act
    made = recreate_links([{"link": "/work/project/a", "recreate": "b"}], tmp_path)
    # Assert
    assert (made, (tmp_path / "a").read_text()) == ([], "kept")


@pytest.mark.parametrize(
    "metadata, argv",
    [
        ({"argv": ["-c"], "entry": {"kind": "command", "command": "print(1)"}}, ["-c", "print(1)"]),
        ({"argv": ["-c"]}, ["-c"]),
        ({"argv": ["s.py", "--n", "3"], "entry": {"kind": "script"}}, ["s.py", "--n", "3"]),
    ],
)  # fmt: skip
def test_run_argv_restores_python_c_code_from_the_entry(metadata, argv):
    # Arrange
    md = metadata
    # Act
    got = run_argv(md)
    # Assert
    assert got == argv


def test_run_step_runs_a_notebook_recipe_not_the_kernel_argv():
    # Arrange
    run = {
        "session_id": "s1",
        "metadata": {
            "argv": ["/v/ipykernel_launcher.py", "-f", "/tmp/k.json"],
            "cwd": "/work/project/nb",
            "python": {"executable": "/v/bin/python"},
        },
    }
    recipe = {
        "kind": "notebook",
        "argv": [
            "-m",
            "scitex_clew",
            "execute-notebook",
            "/work/project/nb/a.ipynb",
            "--cwd",
            "/work/project/nb",
        ],
        "cwd": "/work/project/nb",
        "python": "/v/bin/python",
    }
    # Act
    step = run_step(run, recipe)
    # Assert
    assert (step["argv"][2:4], step["cwd"]) == (["execute-notebook", "/work/project/nb/a.ipynb"], "/work/project/nb")  # fmt: skip


def test_run_step_without_recipe_replays_the_recorded_argv():
    # Arrange
    run = {
        "session_id": "s1",
        "metadata": {
            "argv": ["s.py", "--n", "3"],
            "cwd": "/w",
            "python": {"executable": "/v/bin/python"},
        },
    }
    # Act
    step = run_step(run, None)
    # Assert
    assert step == {"session_id": "s1", "argv": ["s.py", "--n", "3"], "cwd": "/w", "python": "/v/bin/python"}  # fmt: skip


def test_table_lists_each_probe_with_its_verdict(tmp_path: Path):
    # Arrange
    summary = {"probe": "symlinks", "steps": [{"rc": 0}], "verify_strict_rc": 0,
               "e1": {"session_scripts": {"n_units": 1, "recall": 1.0, "precision": 0.5}},
               "e2": {"claims": {"c1": {"sufficiency": {"sufficient": True}}}},
               "judge": {"pass": True, "checks": {"steps_ran": True}}}  # fmt: skip
    write_json(tmp_path / "probe-symlinks" / "evaluation" / "summary.json", summary)
    # Act
    got = table(tmp_path)
    # Assert
    assert (
        "| symlinks | 1/1 | 0 | 1.00 | 0.50 | n/a | n/a | n/a / n/a | 1/1 | all hold | PASS |"
        in got
    )


def test_table_reports_external_items_in_their_own_columns(tmp_path: Path):
    # Arrange
    ext = {"tp": 1, "fn": 0, "fp": 1, "recall": 1.0, "precision": 0.5}
    summary = {"probe": "external_input", "steps": [{"rc": 0}], "verify_strict_rc": 0,
               "e1": {"session_scripts": {"n_units": 1, "recall": 1.0, "precision": 0.75,
                                          "by_scope": {"external": ext}}},
               "e2": {"claims": {"c1": {"sufficiency": {"sufficient": True}}}},
               "judge": {"pass": True, "checks": {"steps_ran": True}}}  # fmt: skip
    write_json(
        tmp_path / "probe-external_input" / "evaluation" / "summary.json", summary
    )
    # Act
    got = table(tmp_path)
    # Assert
    assert (
        "| external_input | 1/1 | 0 | 1.00 | 0.75 | 1.00 | 0.50 | n/a / n/a | 1/1 |"
        in got
    )


def test_table_scores_a_scriptless_session_by_the_overall_e1(tmp_path: Path):
    # Arrange
    summary = {"probe": "dash_c", "steps": [{"rc": 0}], "verify_strict_rc": 0,
               "e1": {"session_scripts": {"n_units": 0, "recall": None, "precision": None},
                      "overall": {"recall": 1.0, "precision": 1.0}},
               "e2": {"claims": {}}, "judge": {"pass": False, "checks": {"sufficiency": False}}}  # fmt: skip
    write_json(tmp_path / "probe-dash_c" / "evaluation" / "summary.json", summary)
    # Act
    got = table(tmp_path)
    # Assert
    assert (
        "| dash_c | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | n/a / n/a | 0/0 | FAILED: sufficiency | FAIL |"
        in got
    )


def test_pooled_e1_scores_a_kernel_run_the_trace_files_under_no_script():
    # Arrange: the trace files a kernel's accesses under the no-script unit,
    # Clew files them under the %run script (its own record of it: `script`)
    items = [
        {"unit": "scripts/c.py", "path": "data/x.csv", "role": "input", "status": "EXTRA"},
        {"unit": "scripts/c.py", "path": "scripts/c.py", "role": "script", "status": "EXTRA"},
        {"unit": "<no-project-script>", "path": "data/x.csv", "role": "input", "status": "MISSED"},
        {"unit": "<no-project-script>", "path": "scripts/c.py", "role": "input", "status": "MISSED"},
        {"unit": "<no-project-script>", "path": "nb/d.ipynb", "role": "input", "status": "MISSED"},
    ]  # fmt: skip
    # Act
    got = pooled(items)
    # Assert
    assert (got["recall"], got["precision"], got["missed"]) == (2 / 3, 1.0, [["nb/d.ipynb", "input"]])  # fmt: skip
