"""scripts/_ops: an ops run keeps the solver seal; keys, jobs and change sets (no mocks)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts._ops import _jobs
from scripts._ops.publish import tree_entries

from scripts._runner._files import write_json
from scripts._sac_runner import _layout as L
from scripts._sac_runner import _spec
from scripts._sac_runner._driver import run

VALUES = {
    "REPO": "/scratch/u/stx-oneshot-sac/runs/r0/project",
    "WORKDIR": "/scratch/u/stx-oneshot-sac/runs/r0/project/.worktrees/task",
    "PG_DIR": "/scratch/u/stx-oneshot-sac/runs/r0/pg",
    "MODEL_KEY": "OPENCODE_GO_API_KEY_03",
    "SANDBOX_ROOT": "/scratch/u/stx-oneshot-sac/sac-runs",
    "SAC_PREFIX": "/scratch/u/stx-oneshot-sac/sac-venv",
    "SAC_PYTHON_ROOT": "/scratch/u/stx-oneshot-sac/python/cpython-3.12",
    "STORE_DSN": "postgresql:///run_r0?host=/run/stxpg&port=55999&user=run_r0",
    "IMAGE": "/scratch/u/stx-oneshot-sac/images/solver-abc.sif",
    "PROMPT": "task\n\nWhen done, write DONE.",
    "BUDGET_S": "1800",
}


@pytest.fixture
def base_and_ops(tmp_path):
    base = _spec.write_spec(tmp_path / "base.yaml", _spec.render_spec(VALUES))
    ops = _spec.write_spec(tmp_path / "ops.yaml", _spec.render_spec(VALUES))
    return base, _spec.patch_spec(ops, _jobs.ops_patch("ops-oc-09"))


def _without_patched(doc: dict) -> dict:
    doc = {
        **doc,
        "metadata": {**doc["metadata"], "labels": dict(doc["metadata"]["labels"])},
    }
    doc["metadata"]["labels"].pop("description")
    spec = {**doc["spec"], "apptainer": dict(doc["spec"]["apptainer"])}
    spec["apptainer"]["env"] = {
        k: v
        for k, v in spec["apptainer"]["env"].items()
        if k not in _jobs.ops_patch("x")["spec.apptainer.env+"]
    }
    return {**doc, "spec": spec}


# ------------------------------------------------------------------ seal
def test_ops_patch_changes_only_its_declared_fields(base_and_ops):
    # Arrange
    base, ops = base_and_ops
    # Act
    rest = _without_patched(ops)
    # Assert
    assert rest == _without_patched(base)


def test_ops_run_keeps_the_sandbox_and_capsule_scope(base_and_ops):
    # Arrange
    _, ops = base_and_ops
    # Act
    seal = (
        ops["spec"]["secret_scope"],
        ops["spec"]["sandbox"]["egress"]["allow"],
        ops["spec"]["apptainer"]["jail"],
        ops["spec"]["comms"]["a2a"]["listen"],
    )
    # Assert
    assert seal == (
        "capsule",
        ["opencode.ai:443", "pypi.org:443", "files.pythonhosted.org:443"],
        True,
        False,
    )


def test_ops_run_carries_the_agent_identity(base_and_ops):
    # Arrange
    _, ops = base_and_ops
    # Act
    env = ops["spec"]["apptainer"]["env"]
    # Assert
    assert (env["SCITEX_CARDS_AGENT_ID"], env["GIT_AUTHOR_NAME"]) == (
        "ops-oc-09",
        "ops-oc-09",
    )


def test_ops_run_sees_no_github_credential(base_and_ops):
    # Arrange
    _, ops = base_and_ops
    # Act
    names = set(ops["spec"]["apptainer"]["env"]) | set(
        ops["spec"]["sandbox"]["env"]["allow"]
    )
    # Assert
    assert not names & {"GH_TOKEN", "GITHUB_TOKEN"}


# ------------------------------------------------------------------ keys
def _jobs_n(n: int) -> list[_jobs.Job]:
    return [
        _jobs.Job(f"ops-{i}", Path("p"), Path("t"), Path(f"o{i}")) for i in range(n)
    ]


def test_assign_keys_round_robins_over_the_given_slots():
    # Arrange
    keys = ("OPENCODE_GO_API_KEY_03", "OPENCODE_GO_API_KEY_04")
    # Act
    plan = _jobs.assign_keys(_jobs_n(3), keys)
    # Assert
    assert list(plan.values()) == [keys[0], keys[1], keys[0]]


def test_assign_keys_refuses_a_slot_outside_the_sealed_pool():
    # Arrange
    keys = ("OPENCODE_GO_API_KEY",)
    # Act
    call = lambda: _jobs.assign_keys(_jobs_n(1), keys)
    # Assert
    with pytest.raises(ValueError, match="outside the sealed pool"):
        call()


def test_driver_refuses_a_model_key_outside_the_pool(tmp_path):
    # Arrange
    out = tmp_path / "out"
    # Act
    call = lambda: run(
        "A0",
        tmp_path,
        None,
        out,
        check=False,
        prompt="x",
        model_key="COMMANDCODE_API_KEY",
    )
    # Assert
    with pytest.raises(ValueError, match="not in the pool"):
        call()


def test_driver_pool_is_what_the_ops_keys_draw_from():
    # Arrange
    pool = L.MODEL_KEYS
    # Act
    plan = _jobs.assign_keys(_jobs_n(len(pool)), pool)
    # Assert
    assert sorted(plan.values()) == sorted(pool)


# ------------------------------------------------------------------ jobs
def test_load_jobs_reads_a_job_list(tmp_path):
    # Arrange
    path = write_json(
        tmp_path / "jobs.json",
        [
            {
                "ident": "ops-a",
                "project": "/p",
                "task": "/t",
                "out": "/o",
                "budget_s": 60,
            }
        ],
    )
    # Act
    jobs = _jobs.load_jobs(path)
    # Assert
    assert jobs == [_jobs.Job("ops-a", Path("/p"), Path("/t"), Path("/o"), 60)]


def test_load_jobs_refuses_duplicate_identities(tmp_path):
    # Arrange
    row = {"ident": "ops-a", "project": "/p", "task": "/t", "out": "/o"}
    path = write_json(tmp_path / "jobs.json", [row, row])
    # Act
    call = lambda: _jobs.load_jobs(path)
    # Assert
    with pytest.raises(ValueError, match="duplicate"):
        call()


def test_prompt_ends_with_the_done_protocol():
    # Arrange
    task = "Do X.\n"
    # Act
    prompt = _jobs.ops_prompt(task)
    # Assert
    assert prompt.startswith("Do X.") and prompt.endswith(
        "creating it ends your session."
    )


# ------------------------------------------------------------ change set
def test_change_set_drops_caches_and_the_done_marker():
    # Arrange
    diff = {
        "added": [
            "DONE",
            ".coverage",
            ".coverage.h.1.x",
            ".pytest_cache/v/x",
            ".ruff_cache/0/x",
            "pkg/__pycache__/a.pyc",
            "src/x.egg-info/PKG-INFO",
            "tests/integration/test_new.py",
        ],
        "modified": ["pyproject.toml"],
        "deleted": [],
    }
    # Act
    changes = _jobs.change_set(diff)
    # Assert
    assert changes == {
        "added": ["tests/integration/test_new.py"],
        "modified": ["pyproject.toml"],
        "deleted": [],
    }


def test_unified_diff_shows_the_agent_change(tmp_path):
    # Arrange
    project, work = tmp_path / "p", tmp_path / "w"
    for root, text in ((project, ".coverage\n"), (work, ".coverage\n.coverage.*\n")):
        root.mkdir()
        (root / ".gitignore").write_text(text)
    # Act
    diff = _jobs.unified_diff(
        project, work, {"added": [], "modified": [".gitignore"], "deleted": []}
    )
    # Assert
    assert "+.coverage.*" in diff.splitlines()


def test_publish_tree_entries_upload_present_and_delete_absent_files(tmp_path):
    # Arrange
    (tmp_path / "a.txt").write_text("A")
    seen = []
    # Act
    entries = tree_entries(
        tmp_path, ["a.txt", "gone.txt"], lambda data: seen.append(data) or "sha-a"
    )
    # Assert
    assert ([e["sha"] for e in entries], seen) == (["sha-a", None], [b"A"])


def test_change_set_drops_a_self_ignoring_tool_output_dir(tmp_path):
    # Arrange
    report = tmp_path / "tests" / "coverage"
    report.mkdir(parents=True)
    (report / _jobs.IGNORE_FILE).write_text("# Created by coverage.py\n*\n")
    diff = {
        "added": [
            "tests/coverage/index.html",
            "tests/coverage/favicon.png",
            "tests/integration/test_new.py",
        ],
        "modified": [],
        "deleted": [],
    }
    # Act
    changes = _jobs.change_set(diff, tmp_path)
    # Assert
    assert changes["added"] == ["tests/integration/test_new.py"]


def test_unified_diff_names_a_binary_file_instead_of_failing(tmp_path):
    # Arrange
    project, work = tmp_path / "p", tmp_path / "w"
    project.mkdir()
    work.mkdir()
    (work / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00")
    # Act
    diff = _jobs.unified_diff(
        project, work, {"added": ["logo.png"], "modified": [], "deleted": []}
    )
    # Assert
    assert diff == "Binary file logo.png differs\n"
