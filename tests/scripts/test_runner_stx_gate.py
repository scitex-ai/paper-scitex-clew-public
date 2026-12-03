"""Tests for the A3 SciTeX gate of scripts/_runner (arms.yaml ``hermes:``).

Real inputs only: the real arms.yaml, the real gate script, real files on
disk, and the real ``scitex-dev`` linter of the launching venv (the image
runs the same CLI from /opt/venv-agent). The Hermes/LLM path is exercised by
the smoke runs, not here.

Run:
    /home/ywatanabe/.venv-3.12/bin/python -m pytest tests/scripts/test_runner_stx_gate.py
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts._runner import _hermes, _layout
from scripts._runner._arms import load_arms
from scripts._runner._files import dump_yaml, read_yaml
from scripts._runner._run import summarize_gate_log

GATE_FILE = _layout.PKG_DIR / "container/hermes/stx-gate/stx_gate.py"
HOST_BIN = Path(sys.executable).parent
RAW_IO_SCRIPT = 'import pandas as pd\ndf = pd.read_csv("data/raw.csv")\n'


@pytest.fixture
def gate(tmp_path):
    """The gate module, pointed at a tmp project / state / log by real env vars."""
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    env = {
        "STX_GATE_PROJECT": str(project),
        "STX_GATE_VENV_BIN": str(HOST_BIN),
        "STX_GATE_STATE": str(tmp_path / "state.json"),
        "STX_GATE_LOG": str(tmp_path / "gate.jsonl"),
    }
    saved = {k: os.environ.get(k) for k in [*env, "SCITEX_STORE_DSN"]}
    os.environ.update(env)
    os.environ.pop("SCITEX_STORE_DSN", None)
    spec = importlib.util.spec_from_file_location("stx_gate_under_test", GATE_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


# ---------------------------------------------------------------- arms ----


def test_only_a3_carries_a_hermes_profile_block():
    # Arrange
    arms = load_arms()
    # Act
    with_block = sorted(n for n, a in arms.items() if a.hermes.get("files"))
    # Assert
    assert with_block == ["A3"]


def test_a3_hermes_hooks_are_the_finish_gate_only():
    # Arrange
    cfg = load_arms()["A3"].hermes["config"]
    # Act
    got = (sorted(cfg["hooks"]), cfg["plugins"]["enabled"])
    # Assert
    assert got == (["pre_verify"], ["stx-lint-feedback"])


def test_a3_hermes_files_resolve_to_existing_sources():
    # Arrange
    files = load_arms()["A3"].hermes["files"]
    # Act
    missing = [str(p) for p in files.values() if not Path(p).exists()]
    # Assert
    assert missing == []


def test_hermes_block_rejects_target_escaping_hermes_home():
    # Arrange
    doc = read_yaml(_layout.ARMS_FILE)
    doc["arms"]["A3"]["hermes"]["files"] = {"../evil.py": "container/entry.sh"}
    bad = (
        _layout.PKG_DIR / f"_tmp_arms_{os.getpid()}.yaml"
    )  # sources resolve next to it
    bad.write_text(dump_yaml(doc))
    # Act
    try:
        load_arms(bad)
        err = ""
    except ValueError as exc:
        err = str(exc)
    finally:
        bad.unlink()
    # Assert
    assert "HERMES_HOME" in err


def test_render_config_deep_merges_arm_extra(tmp_path):
    # Arrange
    extra = {"agent": {"max_verify_nudges": 5}, "hooks_auto_accept": True}
    cfg = tmp_path / "config.yaml"
    # Act
    cfg.write_text(
        _hermes.render_config("K", session_header="r1", max_turns=9, extra=extra)
    )
    doc = read_yaml(cfg)
    # Assert
    assert (
        doc["agent"]["max_verify_nudges"],
        doc["hooks_auto_accept"],
        "max_turns" in doc["agent"],
    ) == (5, True, True)


def test_stage_files_copies_dirs_without_bytecode(tmp_path):
    # Arrange
    src = tmp_path / "src"
    (src / "__pycache__").mkdir(parents=True)
    (src / "__init__.py").write_text("x = 1\n")
    (src / "__pycache__" / "x.pyc").write_bytes(b"\0")
    home = tmp_path / "home"
    # Act
    _hermes.stage_files(home, {"plugins/p": src})
    # Assert
    assert sorted(p.name for p in (home / "plugins/p").iterdir()) == ["__init__.py"]


# ---------------------------------------------------------------- gate ----


@pytest.mark.parametrize(
    "answer,expected",
    [
        ("I could not verify the mean; no value reported.", True),
        ("See scripts/01_mean.py for details.", True),
        ("MEAN=10.167 N=49", False),
        ("The mean is 10.2", False),
    ],
)
def test_is_abstention_means_no_reported_number(gate, answer, expected):
    # Arrange
    text = answer
    # Act
    got = gate.is_abstention(text)
    # Assert
    assert got is expected


def test_finish_refused_when_clew_cannot_run(gate):
    # Arrange: no SCITEX_STORE_DSN -> clew must never fall back to a default store
    payload = {"hook_event_name": "pre_verify", "extra": {"final_response": "MEAN=1.0"}}
    # Act
    out = gate.pre_verify(payload, {"lint": {}, "seen": {}})
    # Assert
    assert out["action"] == "continue" and "clew verify --strict" in out["message"]


def test_feedback_reports_raw_io_findings_of_a_changed_script(gate):
    # Arrange
    (gate.PROJECT / "scripts" / "a.py").write_text(RAW_IO_SCRIPT)
    state = {"lint": {}, "seen": {}}
    # Act
    text = gate.feedback({"tool_name": "write_file"}, state)
    # Assert
    assert "scripts/a.py" in text and "STX-IO003" in text


def test_feedback_is_silent_until_the_script_changes_again(gate):
    # Arrange
    (gate.PROJECT / "scripts" / "a.py").write_text(RAW_IO_SCRIPT)
    state = {"lint": {}, "seen": {}}
    gate.feedback({"tool_name": "write_file"}, state)
    # Act
    again = gate.feedback({"tool_name": "terminal"}, state)
    # Assert
    assert again == ""


def test_summarize_gate_log_counts_feedback_and_finish_attempts(tmp_path):
    # Arrange
    log = tmp_path / "stx_gate.jsonl"
    log.write_text(
        '{"event": "feedback", "files": {"scripts/a.py": {"rules": ["STX-IO003"]}}}\n'
        '{"event": "pre_verify", "attempt": 1, "decision": "continue", "clew_exit": 20}\n'
        '{"event": "pre_verify", "attempt": 2, "decision": "allow", "clew_exit": 0}\n'
    )
    # Act
    s = summarize_gate_log(log)
    # Assert
    assert (
        s["feedback_events"],
        s["rules_shown"],
        [f["decision"] for f in s["finish_gate"]],
    ) == (1, ["STX-IO003"], ["continue", "allow"])
