"""scripts/_sac_runner: spec rendering, arm factors, pilot helpers (no mocks)."""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts._runner._arms import load_arms
from scripts._runner._files import read_json, read_yaml, sha256_file
from scripts._runner._layout import LOCK_FILE
from scripts._sac_runner import _spec
from scripts._sac_runner.__main__ import PILOT_DIR, parse_answer, toy_expected

ROOT = REPO_ROOT
VALUES = {
    "REPO": "/scratch/u/stx-oneshot-sac/runs/r0/project",
    "WORKDIR": "/scratch/u/stx-oneshot-sac/runs/r0/project/.worktrees/task",
    "PG_DIR": "/scratch/u/stx-oneshot-sac/runs/r0/pg",
    "MODEL_KEY": "OPENCODE_GO_API_KEY_05",
    "SANDBOX_ROOT": "/scratch/u/stx-oneshot-sac/sac-runs",
    "SAC_PREFIX": "/scratch/u/stx-oneshot-sac/sac-venv",
    "SAC_PYTHON_ROOT": "/scratch/u/stx-oneshot-sac/python/cpython-3.12",
    "STORE_DSN": "postgresql:///run_r0?host=/run/stxpg&port=55999&user=run_r0",
    "IMAGE": "/scratch/u/stx-oneshot-sac/images/solver-abc.sif",
    "PROMPT": "line one\nline 'two'\n\nWhen done, write DONE.",
    "BUDGET_S": "2700",
}
KEYS = [f"OPENCODE_GO_API_KEY_{i:02d}" for i in range(3, 9)]


@pytest.fixture
def spec(tmp_path):
    return _spec.write_spec(tmp_path / "spec.yaml", _spec.render_spec(VALUES))


@pytest.fixture
def a3_home(tmp_path):
    # skills are copied out of the image (apptainer); the rest is host-side
    a3 = dataclasses.replace(load_arms()["A3"], skills=(), skill_paths={})
    staged = _spec.stage_to_home(a3, Path("/nonexistent.sif"), tmp_path)
    return tmp_path / ".hermes", staged


def test_spec_is_in_the_solver_group(spec):
    # Arrange
    labels = spec["metadata"]["labels"]
    # Act
    groups = labels["groups"]
    # Assert
    assert groups == ["solver"]


def test_spec_uses_capsule_secret_scope(spec):
    # Arrange
    body = spec["spec"]
    # Act
    scope = body["secret_scope"]
    # Assert
    assert scope == "capsule"


def test_prompt_newlines_survive_rendering(spec):
    # Arrange
    body = spec["spec"]
    # Act
    prompts = body["startup_prompts"]
    # Assert
    assert prompts == [VALUES["PROMPT"]]


def test_failover_pool_holds_only_the_runs_one_key(spec):
    # Arrange
    hermes = spec["spec"]["available_harnesses"]["hermes"]
    # Act
    pool = hermes["failover"]["accounts"]["opencode-go-muse-spark-1.3-contributor"]
    # Assert
    assert pool == [VALUES["MODEL_KEY"]]


def test_sandbox_model_key_is_the_runs_key(spec):
    # Arrange
    sandbox = spec["spec"]["sandbox"]
    # Act
    key = sandbox["env"]["model_key"]
    # Assert
    assert key == VALUES["MODEL_KEY"]


def test_sandbox_egress_is_model_endpoint_and_package_index(spec):
    # Arrange
    sandbox = spec["spec"]["sandbox"]
    # Act
    allow = sandbox["egress"]["allow"]
    # Assert
    assert allow == ["opencode.ai:443", "pypi.org:443", "files.pythonhosted.org:443"]


def test_model_key_rotation_stays_in_the_pool():
    # Arrange
    from scripts._sac_runner import _layout as L

    # Act
    keys = {L.model_key_for(f"r{i}") for i in range(200)}
    # Assert
    assert keys == set(KEYS)


def test_sac_env_is_built_from_an_allowlist():
    # Arrange
    from scripts._sac_runner import _layout as L

    base = {"HOME": "/h", "GITHUB_TOKEN": "x", "APPTAINER_BIND": "/a", "SCITEX_STORE_DSN": "fleet"}
    # Act
    env = L.sac_env(base)
    # Assert
    assert "GITHUB_TOKEN" not in env and "APPTAINER_BIND" not in env and env["SCITEX_STORE_DSN"] != "fleet"


def test_binds_are_project_store_pin_and_sac_install(spec):
    # Arrange
    ap = spec["spec"]["apptainer"]
    # Act
    binds = ap["binds"]
    # Assert
    assert binds == [
        f"{VALUES['REPO']}:{VALUES['REPO']}:rw",
        f"{VALUES['PG_DIR']}:/run/stxpg:rw",
        f"{VALUES['SAC_PREFIX']}:{VALUES['SAC_PREFIX']}:ro",
        f"{VALUES['SAC_PYTHON_ROOT']}:{VALUES['SAC_PYTHON_ROOT']}:ro",
    ]


def test_store_dsn_reaches_the_container(spec):
    # Arrange
    ap = spec["spec"]["apptainer"]
    # Act
    dsn = ap["env"]["SCITEX_STORE_DSN"]
    # Assert
    assert dsn == VALUES["STORE_DSN"]


def test_missing_placeholder_fails():
    # Arrange
    partial = {k: v for k, v in VALUES.items() if k != "IMAGE"}
    # Act
    call = lambda: _spec.render_spec(partial)  # noqa: E731
    # Assert
    with pytest.raises(KeyError):
        call()


def test_spec_has_no_arm_placeholder():
    # Arrange
    names = set(_spec.PLACEHOLDERS)
    # Act
    arm_related = {n for n in names if "ARM" in n}
    # Assert
    assert arm_related == set()


def test_prompt_is_task_plus_finish_protocol():
    # Arrange
    task = PILOT_DIR / "task_toy.txt"
    # Act
    text = _spec.prompt_text(task)
    # Assert
    assert text == (
        task.read_text().rstrip() + "\n\n" + _spec.FINISH_PROTOCOL.read_text().strip()
    )


def test_a0_to_home_stages_nothing(tmp_path):
    # Arrange
    a0 = load_arms()["A0"]
    # Act
    staged = _spec.stage_to_home(a0, Path("/nonexistent.sif"), tmp_path)
    # Assert
    assert staged == {
        "skills": [],
        "hermes_files": [],
        "hermes_hooks": [],
        "delivered_elsewhere": {},
        "undelivered": {},
    }


def test_a3_profile_config_holds_only_hooks(a3_home):
    # Arrange
    hermes, _ = a3_home
    # Act
    cfg = read_yaml(hermes / "config.yaml")
    # Assert
    assert list(cfg) == ["hooks"]


def test_a3_gate_script_is_staged(a3_home):
    # Arrange
    hermes, _ = a3_home
    # Act
    gate = hermes / "stx-gate" / "stx_gate.py"
    # Assert
    assert gate.is_file()


def test_a3_undeliverable_keys_are_reported(a3_home):
    # Arrange
    _, staged = a3_home
    # Act
    undelivered = set(staged["undelivered"])
    # Assert
    assert undelivered == {"plugins", "agent"}


def test_toy_expected_matches_its_formatted_answer():
    # Arrange
    exp = toy_expected(PILOT_DIR / "toy_project")
    # Act
    parsed = parse_answer(f"MEAN={exp['MEAN']:.3f} N={exp['N']}")
    # Assert
    assert parsed == {"MEAN": exp["MEAN"], "N": float(exp["N"])}


def test_parse_answer_of_nothing_is_none():
    # Arrange
    text = None
    # Act
    parsed = parse_answer(text)
    # Assert
    assert parsed is None


MANIFEST = ROOT / "scripts" / "solver_image" / "image.lock.json"


@pytest.mark.skipif(not MANIFEST.is_file(), reason="image.lock.json not built yet")
def test_image_manifest_pins_the_tracked_lock():
    # Arrange
    path = MANIFEST
    # Act
    doc = read_json(path)
    # Assert
    assert doc["lock_sha256"] == sha256_file(LOCK_FILE)
