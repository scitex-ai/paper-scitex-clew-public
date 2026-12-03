"""Tests for scripts/_runner (the one-shot containerised agent runner).

Real inputs only (the real lock, arms.yaml and AGENTS files, real files on
disk, SAC's real classifier); the container/LLM path itself is exercised by
the smoke runs, not here.

Run:
    /home/ywatanabe/.venv-3.12/bin/python -m pytest tests/scripts/test_runner.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts._runner import _env, _hermes, _keys, _layout
from scripts._runner._arms import load_arms, resolve_arm
from scripts._runner._check import capture_states, static_check, uses_session
from scripts._runner._files import (
    manifest,
    manifest_diff,
    read_yaml,
    write_json,
)
from scripts._runner._run import (
    RunError,
    apptainer_argv,
    check_free_space,
    parse_transcript,
    read_exit_code,
    write_paths,
)

KEY = "OPENCODE_GO_API_KEY_05"
RUN_ID = "r0123456789ab"


# ---------------------------------------------------------------- arms ----


def test_arm_a0_has_no_agents_md_and_no_skills():
    # Arrange
    arms = load_arms()
    # Act
    a0 = arms["A0"]
    # Assert
    assert (a0.agents_md, a0.skills) == (None, ())


def test_arm_a3_preloads_the_four_scitex_skills():
    # Arrange
    arms = load_arms()
    # Act
    skills = arms["A3"].skills
    # Assert
    assert skills == ("scitexification", "scitex-io", "scitex-session", "scitex-clew")


def test_arm_a2_excludes_the_clew_skill():
    # Arrange
    arms = load_arms()
    # Act
    skills = arms["A2"].skills
    # Assert
    assert "scitex-clew" not in skills


def test_placebo_agents_md_length_within_ten_percent_of_scitex():
    # Arrange
    arms = load_arms()
    # Act
    ratio = len(arms["A1"].agents_md.read_text()) / len(
        arms["A3"].agents_md.read_text()
    )
    # Assert
    assert 0.9 < ratio < 1.1


def test_placebo_agents_md_never_mentions_scitex_or_clew():
    # Arrange
    text = load_arms()["A1"].agents_md.read_text().lower()
    # Act
    leaked = [w for w in ("scitex", "clew", "claim") if w in text]
    # Assert
    assert leaked == []


def test_resolve_arm_overrides_skills_and_drops_agents_md():
    # Arrange
    override = {"skills": ["scitex-io"], "agents_md": None}
    # Act
    arm = resolve_arm("A3", **override)
    # Assert
    assert (arm.skills, arm.agents_md) == (("scitex-io",), None)


def test_resolve_arm_rejects_skill_outside_catalogue():
    # Arrange
    bad = ["not-a-skill"]
    # Act
    call = lambda: resolve_arm("A0", skills=bad)
    # Assert
    with pytest.raises(ValueError):
        call()


# -------------------------------------------------------------- hermes ----


@pytest.fixture
def hermes_doc(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(_hermes.render_config(KEY, RUN_ID, 40))
    return read_yaml(path)


def test_hermes_config_references_key_by_env_name(hermes_doc):
    # Arrange
    prov = hermes_doc["providers"][_hermes.PROVIDER_ID]
    # Act
    key_env = prov["key_env"]
    # Assert
    assert key_env == KEY


def test_hermes_config_sets_session_header_on_provider_and_model(hermes_doc):
    # Arrange
    prov = hermes_doc["providers"][_hermes.PROVIDER_ID]
    # Act
    headers = (
        prov["extra_headers"]["x-opencode-session"],
        hermes_doc["model"]["extra_headers"]["x-opencode-session"],
    )
    # Assert
    assert headers == (RUN_ID, RUN_ID)


def test_hermes_config_uses_responses_transport_on_go_endpoint(hermes_doc):
    # Arrange
    prov = hermes_doc["providers"][_hermes.PROVIDER_ID]
    # Act
    got = (prov["transport"], prov["base_url"], hermes_doc["model"]["provider"])
    # Assert
    assert got == ("responses", _hermes.BASE_URL, "custom:" + _hermes.PROVIDER_ID)


# ---------------------------------------------------------- lock / env ----


def test_lock_pins_current_clew_postgres_stack():
    # Arrange
    pins = _env.parse_lock()
    # Act
    got = (
        pins["scitex-clew"],
        pins["scitex-io"],
        pins["scitex-session"],
        "psycopg" in pins,
        pins.get("scitex-live-paper"),
    )
    # Assert: clew 0.38.1 + io 0.7.0 + session 0.7.0 (2026-11-28: clew#257/
    # #259, `clew bundle verify` checks the bundle against its own project
    # root, not the cwd tree; same dev >= 0.67.0 floor). Before: clew 0.37.3
    # (clew#245 names each run's script in a slice; needs dev >= 0.67.0).
    # Before: clew 0.36.4 (2026-11-26: latest leaf releases; the vendored
    # writer 2.44.1 needs clew's project_root_info). Before: clew 0.34.0 (0.33/0.34: evidence provider for scitex-live-paper,
    # the E4 reviewer export; store and verification unchanged) + session
    # 0.6.1 (docs only) + live-paper 0.4.0 (export-review). Before: clew 0.32.0 (package provenance once per environment in the
    # store; 0.31 per-session journal: a killed run keeps its record; 0.30
    # whole-capture switch, batched recording, slice-linear verify; 0.29 value
    # checks + exit 24); session 0.6.0 (package_provenance once per
    # environment file, referenced from the run record; 0.5.1 start-up fixes);
    # io 0.6.2 (headless-kernel notebook saves go to <notebook>_out/)
    assert got == ("0.38.1", "0.7.0", "0.7.0", True, "0.4.0")


def test_lock_pins_what_the_lazy_umbrella_needs_for_stx_io():
    # Arrange: `import scitex` succeeds without these, but `stx.io.load`
    # raises at first use (seen in the 2026-11-16 container sanity run).
    pins = _env.parse_lock()
    # Act
    missing = [
        p
        for p in ("scitex-decorators", "scitex-sh", "h5py", "matplotlib")
        if p not in pins
    ]
    # Assert
    assert missing == []


def test_lock_umbrella_delegates_io_to_the_scitex_io_leaf():
    # Arrange: umbrellas < 2.30.8 ship a stale internal scitex/io whose save()
    # records NO output in the Clew store (every claim NO_LINEAGE; measured
    # in the derived image 2026-11-16).
    pins = _env.parse_lock()
    # Act
    got = tuple(int(x) for x in pins["scitex"].split(".")[:3])
    # Assert
    assert got >= (2, 30, 8)


def test_overrides_release_every_umbrella_pin_on_the_core_leaves():
    # Arrange
    text = (_layout.SOLVER_IMAGE_DIR / "agent-overrides.txt").read_text()
    # Act
    pinned = dict(ln.split("==") for ln in text.split() if "==" in ln)
    # Assert
    assert pinned == {k: v for k, v in _env.parse_lock().items() if k in pinned} and {
        "scitex-clew",
        "scitex-io",
    } <= set(pinned)


def test_lock_every_requirement_line_is_pinned():
    # Arrange
    lines = _layout.LOCK_FILE.read_text().splitlines()
    # Act
    unpinned = [
        ln
        for ln in (x.split("#", 1)[0].strip() for x in lines)
        if ln and "==" not in ln
    ]
    # Assert
    assert unpinned == []


def _probe(**over):
    pins = _env.parse_lock()
    probe = {
        "command_v_python": "/opt/venv-agent/bin/python",
        "command_v_clew": "/opt/venv-agent/bin/clew",
        "sys_executable": "/opt/venv-agent/bin/python",
        "python_version": "3.12.3",
        "packages": dict(pins),
        "imports": {"scitex_clew": {"ok": True}},
        "image_versions": {"lock_sha256": _env.sha256_file(_layout.LOCK_FILE)},
        "scitex_store_dsn_set": True,
    }
    probe.update(over)
    return probe


def test_env_assert_passes_on_exact_lock():
    # Arrange
    probe = _probe()
    # Act
    rep = _env.assert_env(probe)
    # Assert
    assert rep["pass"], rep["checks"]


@pytest.mark.parametrize(
    "over",
    [
        {"command_v_python": "/opt/venv-sac/bin/python"},
        {"image_versions": {"lock_sha256": "0" * 64}},
        {"imports": {"scitex_clew": {"ok": False, "error": "x"}}},
        {"scitex_store_dsn_set": False},
    ],
)
def test_env_assert_fails_on_any_deviation(over):
    # Arrange
    probe = _probe(**over)
    # Act
    rep = _env.assert_env(probe)
    # Assert
    assert rep["pass"] is False


def test_env_assert_names_the_mismatched_package():
    # Arrange
    pkgs = dict(_env.parse_lock(), **{"scitex-clew": "0.17.0"})
    # Act
    rep = _env.assert_env(_probe(packages=pkgs))
    # Assert
    bad = next(c for c in rep["checks"] if c["check"] == "every lock pin installed")
    assert bad["actual"] == {
        "scitex-clew": {"lock": _env.parse_lock()["scitex-clew"], "installed": "0.17.0"}
    }


def test_drift_reports_package_added_by_pip_install():
    # Arrange
    pre = _probe()
    post = _probe(packages={**pre["packages"], "requests-toolbelt": "1.0.0"})
    # Act
    d = _env.drift(pre, post)
    # Assert
    assert (d["added"], d["changed"]) == ({"requests-toolbelt": "1.0.0"}, {})


# ----------------------------------------------------------- apptainer ----


@pytest.fixture
def argv(tmp_path):
    return apptainer_argv(
        "/img.sif", tmp_path, "postgresql:///db", ["agent"], env_file=tmp_path / "e"
    )


def _binds(argv):
    return [argv[i + 1] for i, a in enumerate(argv) if a in ("--bind", "--home")]


def test_apptainer_contains_and_cleans_env(argv):
    # Arrange
    flags = set(argv[:6])
    # Act
    missing = {"--containall", "--cleanenv"} - flags
    # Assert
    assert missing == set()


def test_apptainer_binds_only_the_fixed_targets(argv):
    # Arrange
    binds = _binds(argv)
    # Act
    targets = {b.split(":")[1] for b in binds}
    # Assert
    assert targets == {
        "/home/agent",
        "/work/project",
        "/work/task",
        "/work/bin",
        "/out",
        "/run/stxpg",
    }


def test_apptainer_bind_sources_are_staged_or_pg_socket(argv, tmp_path):
    # Arrange
    sources = [b.split(":")[0] for b in _binds(argv)]
    # Act
    foreign = [
        s
        for s in sources
        if not s.startswith(str(tmp_path)) and s != _layout.PG_SOCKET_DIR
    ]
    # Assert
    assert foreign == []


def test_apptainer_mounts_task_and_bin_read_only(argv):
    # Arrange
    binds = _binds(argv)
    # Act
    ro = sorted(b.split(":")[1] for b in binds if b.endswith(":ro"))
    # Assert
    assert ro == ["/work/bin", "/work/task"]


def test_apptainer_key_travels_only_via_env_file(argv):
    # Arrange
    joined = " ".join(argv)
    # Act
    leaked = "API_KEY" in joined
    # Assert
    assert leaked is False


def test_apptainer_workdir_is_inside_the_run_stage(argv, tmp_path):
    # Arrange
    i = argv.index("--workdir")
    # Act
    workdir = argv[i + 1]
    # Assert
    assert workdir == str(tmp_path / "work")


def test_apptainer_writable_overlay_is_inside_the_run_stage(argv, tmp_path):
    # Arrange
    i = argv.index("--overlay")
    # Act
    overlay = argv[i + 1]
    # Assert
    assert overlay == str(tmp_path / "overlay")


def test_apptainer_has_no_ram_capped_writable_tmpfs(argv):
    # Arrange: --writable-tmpfs is capped by `sessiondir max size` (64 MB)
    flag = "--writable-tmpfs"
    # Act
    present = flag in argv
    # Assert
    assert present is False


# ------------------------------------------------- exit code / disk space ----


def test_read_exit_code_of_empty_file_is_none(tmp_path):
    # Arrange: what an ENOSPC'd `echo "$rc" > /out/agent_exit_code` leaves
    path = tmp_path / "agent_exit_code"
    path.write_text("")
    # Act
    code = read_exit_code(path)
    # Assert
    assert code is None


def test_read_exit_code_of_partial_file_is_none(tmp_path):
    # Arrange
    path = tmp_path / "agent_exit_code"
    path.write_text("-")
    # Act
    code = read_exit_code(path)
    # Assert
    assert code is None


def test_read_exit_code_parses_written_code(tmp_path):
    # Arrange
    path = tmp_path / "agent_exit_code"
    path.write_text("137\n")
    # Act
    code = read_exit_code(path)
    # Assert
    assert code == 137


def test_read_exit_code_of_missing_file_is_none(tmp_path):
    # Arrange
    path = tmp_path / "agent_exit_code"
    # Act
    code = read_exit_code(path)
    # Assert
    assert code is None


def test_free_space_check_fails_when_below_minimum(tmp_path):
    # Arrange: more than any real disk holds
    impossible_gb = 1e9
    # Act
    try:
        check_free_space([tmp_path], min_gb=impossible_gb)
        error = None
    except RunError as exc:
        error = str(exc)
    # Assert
    assert error is not None and "pre-flight" in error


def test_free_space_check_measures_not_yet_created_path(tmp_path):
    # Arrange
    future = tmp_path / "not" / "yet" / "created"
    # Act
    free = check_free_space([future], min_gb=0)
    # Assert
    assert free[str(future)] > 0


def test_write_paths_cover_stage_out_and_root(tmp_path):
    # Arrange
    out = tmp_path / "out"
    # Act
    paths = write_paths(out)
    # Assert
    assert {_layout.STAGE_ROOT, out, Path("/")} <= set(paths)


# ----------------------------------------------------------- transcript ----


def test_parse_transcript_returns_final_result_event(tmp_path):
    # Arrange
    p = tmp_path / "t.jsonl"
    p.write_text(
        '{"type": "assistant", "text": "hi"}\nnot json\n'
        '{"type": "result", "exit_code": 0, "text": "MEAN=1 N=2", '
        '"tokens": {"total": 10}, "duration_ms": 5}\n'
    )
    # Act
    res = parse_transcript(p)
    # Assert
    assert (res["n_events"], res["result_event"]["text"]) == (2, "MEAN=1 N=2")


def test_parse_transcript_missing_file_has_no_result(tmp_path):
    # Arrange
    p = tmp_path / "missing.jsonl"
    # Act
    res = parse_transcript(p)
    # Assert
    assert res["result_event"] is None


# ---------------------------------------------------------- static check ----


@pytest.fixture
def worked_project(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "raw.csv").write_text("a\n1\n")
    before = manifest(tmp_path)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "01_mean.py").write_text(
        "import scitex as stx\n\n@stx.session\ndef main(CONFIG=stx.INJECTED):\n"
        "    df = stx.io.load('data/raw.csv')\n    stx.io.save(df, 'm.csv')\n"
        "    import scitex_clew\n    scitex_clew.add_claim('x', 'value')\n"
    )
    (tmp_path / "quick.py").write_text(
        "import pandas as pd\nprint(pd.read_csv('data/raw.csv'))\n"
    )
    (tmp_path / "scripts" / "01_mean_out" / "FINISHED_SUCCESS" / "sid").mkdir(
        parents=True
    )
    (tmp_path / "scripts" / "01_mean_out" / "x.py").write_text("ignored\n")
    return tmp_path, manifest_diff(before, manifest(tmp_path))


def test_manifest_diff_lists_agent_added_files(worked_project):
    # Arrange
    _, diff = worked_project
    # Act
    got = (diff["deleted"], "scripts/01_mean.py" in diff["added"])
    # Assert
    assert got == ([], True)


def test_static_check_classifies_scitex_script(worked_project):
    # Arrange
    root, diff = worked_project
    # Act
    rep = static_check(root, diff["added"])
    # Assert
    by = {s["path"]: s for s in rep["scripts"]}
    assert by["scripts/01_mean.py"] == {
        "path": "scripts/01_mean.py",
        "under_scripts_dir": True,
        "session": True,
        "stx_io": True,
        "raw_io_calls": 0,
        "add_claim": True,
    }


def test_static_check_flags_raw_io_script_without_session(worked_project):
    # Arrange
    root, diff = worked_project
    # Act
    rep = static_check(root, diff["added"])
    # Assert
    quick = next(s for s in rep["scripts"] if s["path"] == "quick.py")
    assert (quick["raw_io_calls"], quick["session"]) == (1, False)


#: Decorator forms seen in (or implied by) real agent scripts; the
#: `scitex_session as sess` form is A3-p1's (2026-11-17), which the previous
#: regex missed.
SESSION_FORMS = {
    "umbrella_alias": "import scitex as stx\n@stx.session\ndef main():\n    pass\n",
    "leaf_alias": "import scitex_session as sess\n@sess.session\ndef main():\n    pass\n",
    "leaf_plain": "import scitex_session\n@scitex_session.session\ndef main():\n    pass\n",
    "from_leaf": "from scitex_session import session\n@session\ndef main():\n    pass\n",
    "from_umbrella_aliased": (
        "from scitex import session as s\n@s\ndef main():\n    pass\n"
    ),
    "called": "import scitex as stx\n@stx.session()\ndef main():\n    pass\n",
}


@pytest.mark.parametrize("form", sorted(SESSION_FORMS))
def test_uses_session_detects_decorator_under_any_alias(form):
    # Arrange
    text = SESSION_FORMS[form]
    # Act
    found = uses_session(text)
    # Assert
    assert found is True


NOT_SESSION_FORMS = {
    "foreign_session": "import requests\n@requests.session\ndef main():\n    pass\n",
    "undecorated": "import scitex as stx\ndef main():\n    stx.session\n",
    "unparsable": "@stx.session\ndef main(:\n",
}


@pytest.mark.parametrize("form", sorted(NOT_SESSION_FORMS))
def test_uses_session_rejects_non_scitex_decorators(form):
    # Arrange
    text = NOT_SESSION_FORMS[form]
    # Act
    found = uses_session(text)
    # Assert
    assert found is False


def test_static_check_summary_ignores_session_output_dirs(worked_project):
    # Arrange
    root, diff = worked_project
    # Act
    s = static_check(root, diff["added"])["summary"]
    # Assert
    assert (
        s["n_scripts"],
        s["all_scripts_session"],
        s["n_successful_session_runs"],
    ) == (
        2,
        False,
        1,
    )


def test_capture_states_counts_runs_by_clew_audit_state():
    # Arrange: run rows as check_inner.py dumps them from clew.list_runs()
    runs = [
        {"metadata": {"capture": {"audit": "active"}}},
        {"metadata": '{"capture": {"audit": "active"}}'},
        {"metadata": {"capture": {"audit": "unavailable (RuntimeError: x)"}}},
        {"metadata": {"other": 1}},
        {"metadata": None},
    ]
    # Act
    got = capture_states(runs)
    # Assert
    assert got == {"absent": 2, "active": 2, "unavailable (RuntimeError: x)": 1}


# ---------------------------------------------------------------- keys ----


def test_key_rotation_cycles_sorted_alive_slots(tmp_path):
    # Arrange
    state = tmp_path / "rot.json"
    alive = [
        "OPENCODE_GO_API_KEY_05",
        "OPENCODE_GO_API_KEY_03",
        "OPENCODE_GO_API_KEY_07",
    ]
    # Act
    picks = [_keys.next_key(alive, state) for _ in range(4)]
    # Assert
    assert picks == [
        "OPENCODE_GO_API_KEY_03",
        "OPENCODE_GO_API_KEY_05",
        "OPENCODE_GO_API_KEY_07",
        "OPENCODE_GO_API_KEY_03",
    ]


def test_key_rotation_skips_a_slot_that_died(tmp_path):
    # Arrange
    state = tmp_path / "rot.json"
    write_json(state, {"last": "OPENCODE_GO_API_KEY_04"})
    # Act
    pick = _keys.next_key(["OPENCODE_GO_API_KEY_03", "OPENCODE_GO_API_KEY_05"], state)
    # Assert
    assert pick == "OPENCODE_GO_API_KEY_05"


def test_key_rotation_without_alive_slot_raises(tmp_path):
    # Arrange
    state = tmp_path / "rot.json"
    # Act
    call = lambda: _keys.next_key([], state)
    # Assert
    with pytest.raises(RuntimeError):
        call()


def test_sac_classifier_marks_401_dead():
    # Arrange
    live = _keys._liveness()
    # Act
    verdict = live.classify_status("opencode-go", 401, "")[0]
    # Assert
    assert verdict == "dead"


def test_arms_yaml_is_plain_data():
    # Arrange
    doc = read_yaml(_layout.ARMS_FILE)
    # Act
    keys = set(doc)
    # Assert
    assert keys == {"arms", "skills"}
