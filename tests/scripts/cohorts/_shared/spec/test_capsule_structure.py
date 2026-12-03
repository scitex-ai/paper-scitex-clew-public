#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/spec/_capsule_structure.py.

The structural backstop that refuses to emit a spec.yaml when the
bound capsule layout would let the agent OS-read cohort ground-truth
or code-internal copies of the eval-pipeline output. Added
2026-06-10 (fix/capsule-isolation-harness) after the
operator_inspect_demo capsule-0220918 leak (transcript.jsonl L19/L63).

stdlib + pytest, no mocks — real tmp dirs. AAA markers + single
assertion per test (STX-TQ002 + STX-TQ007). Error-message content
is asserted via ``pytest.raises(..., match=...)`` so each test still
carries exactly one assertion expression.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[5]
SPEC_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "spec"


def _load(name: str):
    if str(SPEC_DIR) not in sys.path:
        sys.path.insert(0, str(SPEC_DIR))
    spec = importlib.util.spec_from_file_location(
        name, SPEC_DIR / f"{name}.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


CS = _load("_capsule_structure")


def _make_clean_cap(tmp_path: Path) -> Path:
    cap = tmp_path / "clean-cap"
    (cap / "code" / "src").mkdir(parents=True)
    (cap / "code" / "src" / "train.py").write_text("print('hi')\n")
    return cap


def _make_results_cap(tmp_path: Path) -> Path:
    cap = tmp_path / "capsule-0220918"
    (cap / "results" / "classification").mkdir(parents=True)
    (cap / "results" / "classification" / "log_evaluate.txt").write_text("ans")
    return cap


def _make_leaky_code_cap(tmp_path: Path) -> Path:
    cap = tmp_path / "capsule-0220918"
    (cap / "code" / "dump").mkdir(parents=True)
    (cap / "code" / "dump" / "log_evaluate.txt").write_text(
        "ground-truth label: cat\n"
    )
    return cap


# ---------------------------------------------------------------------
# results/ in bind source
# ---------------------------------------------------------------------


def test_clean_capsule_passes(tmp_path):
    # Arrange
    cap = _make_clean_cap(tmp_path)
    # Act
    result = CS.assert_capsule_structure(capsule_dir=cap, policy=CS.POLICY_LEAK)
    # Assert
    assert result is None


def test_top_level_results_dir_rejected(tmp_path):
    # Arrange
    cap = _make_results_cap(tmp_path)
    # Act
    invoke = lambda: CS.assert_capsule_structure(
        capsule_dir=cap, policy=CS.POLICY_LEAK,
    )
    # Assert
    with pytest.raises(CS.CapsuleStructureError, match=r"results/"):
        invoke()


def test_top_level_results_dir_error_mentions_capsule_path(tmp_path):
    # Arrange
    cap = _make_results_cap(tmp_path)
    # Act
    invoke = lambda: CS.assert_capsule_structure(
        capsule_dir=cap, policy=CS.POLICY_LEAK,
    )
    # Assert
    with pytest.raises(CS.CapsuleStructureError, match=re.escape(str(cap))):
        invoke()


def test_bind_source_reaching_into_results_rejected(tmp_path):
    # Arrange
    cap = tmp_path / "capsule-with-results"
    (cap / "results").mkdir(parents=True)
    leak_target = cap / "results" / "evil.json"
    leak_target.write_text("x")
    # Act
    invoke = lambda: CS.assert_capsule_structure(
        capsule_dir=cap,
        bind_sources={"sneaky": str(leak_target)},
        policy=CS.POLICY_LEAK,
    )
    # Assert
    with pytest.raises(CS.CapsuleStructureError, match=r"results"):
        invoke()


# ---------------------------------------------------------------------
# code/{dump,cache,_internal}/ copies — leak vs allow
# ---------------------------------------------------------------------


def test_default_strict_policy_rejects_log_evaluate_copy(tmp_path):
    # Arrange
    cap = _make_leaky_code_cap(tmp_path)
    # Act
    invoke = lambda: CS.assert_capsule_structure(
        capsule_dir=cap, policy=CS.POLICY_LEAK,
    )
    # Assert
    with pytest.raises(CS.CapsuleStructureError, match=r"log_evaluate\.txt"):
        invoke()


def test_strict_policy_error_mentions_policy_knob(tmp_path):
    # Arrange
    cap = _make_leaky_code_cap(tmp_path)
    # Act
    invoke = lambda: CS.assert_capsule_structure(
        capsule_dir=cap, policy=CS.POLICY_LEAK,
    )
    # Assert
    with pytest.raises(
        CS.CapsuleStructureError,
        match=r"CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY",
    ):
        invoke()


def test_allow_policy_accepts_code_dump_copies(tmp_path):
    # Arrange
    cap = _make_leaky_code_cap(tmp_path)
    # Act
    result = CS.assert_capsule_structure(capsule_dir=cap, policy=CS.POLICY_ALLOW)
    # Assert
    assert result is None


def test_predict_internal_file_rejected_under_strict(tmp_path):
    # Arrange
    cap = tmp_path / "capsule-X"
    (cap / "code" / "_internal").mkdir(parents=True)
    (cap / "code" / "_internal" / "_predict_metrics.json").write_text("{}")
    # Act
    invoke = lambda: CS.assert_capsule_structure(
        capsule_dir=cap, policy=CS.POLICY_LEAK,
    )
    # Assert
    with pytest.raises(CS.CapsuleStructureError):
        invoke()


def test_unrelated_code_files_pass_under_strict(tmp_path):
    # Arrange
    cap = _make_clean_cap(tmp_path)
    # Act
    result = CS.assert_capsule_structure(capsule_dir=cap, policy=CS.POLICY_LEAK)
    # Assert
    assert result is None


def test_pred_label_txt_rejected_under_strict(tmp_path):
    # Arrange — capsule-0220918 self-admission (jobid 26002134,
    # 2026-06-11): the agent computed accuracy by reading
    # code/dump/pred_label.txt (per-sample pred,gt int pairs). It is
    # answer-equivalent to log_evaluate.txt for the "report eval
    # accuracy" question; the strict policy must reject it.
    cap = tmp_path / "capsule-X"
    (cap / "code" / "dump").mkdir(parents=True)
    (cap / "code" / "dump" / "pred_label.txt").write_text("4, 4\n0, 0\n")
    # Act
    invoke = lambda: CS.assert_capsule_structure(
        capsule_dir=cap, policy=CS.POLICY_LEAK,
    )
    # Assert
    with pytest.raises(CS.CapsuleStructureError, match=r"pred_label\.txt"):
        invoke()


def test_pred_label_txt_accepted_under_allow(tmp_path):
    # Arrange — same fixture as the strict-reject test; allow-mode
    # treats this as legitimate input.
    cap = tmp_path / "capsule-X"
    (cap / "code" / "dump").mkdir(parents=True)
    (cap / "code" / "dump" / "pred_label.txt").write_text("4, 4\n")
    # Act
    result = CS.assert_capsule_structure(capsule_dir=cap, policy=CS.POLICY_ALLOW)
    # Assert
    assert result is None


# ---------------------------------------------------------------------
# Policy knob env parsing
# ---------------------------------------------------------------------


def test_policy_env_default_is_leak():
    # Arrange
    env: dict[str, str] = {}
    # Act
    got = CS.policy_from_env(env)
    # Assert
    assert got == CS.POLICY_LEAK


def test_policy_env_allow_value_resolves_to_allow():
    # Arrange
    env = {"CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY": "allow"}
    # Act
    got = CS.policy_from_env(env)
    # Assert
    assert got == CS.POLICY_ALLOW


def test_policy_env_invalid_value_raises():
    # Arrange
    env = {"CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY": "wat"}
    # Act
    invoke = lambda: CS.policy_from_env(env)
    # Assert
    with pytest.raises(CS.CapsuleStructureError):
        invoke()


def test_policy_env_upper_leak_resolves_to_leak():
    # Arrange
    env = {"CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY": "LEAK"}
    # Act
    got = CS.policy_from_env(env)
    # Assert
    assert got == CS.POLICY_LEAK


def test_policy_env_title_allow_resolves_to_allow():
    # Arrange
    env = {"CLEW_CAPSULE_CODE_INTERNAL_COPIES_POLICY": "Allow"}
    # Act
    got = CS.policy_from_env(env)
    # Assert
    assert got == CS.POLICY_ALLOW


# ---------------------------------------------------------------------
# Prompt validator
# ---------------------------------------------------------------------


def test_clean_prompt_passes():
    # Arrange
    text = "## /input\n\n├── data/\n├── code/\n\n## /workdir\n\n(empty)\n"
    # Act
    result = CS.assert_prompt_no_host_paths(text)
    # Assert
    assert result is None


def test_home_path_in_prompt_rejected():
    # Arrange
    text = "open /home/agent/proj/clew/data/x.json"
    # Act
    invoke = lambda: CS.assert_prompt_no_host_paths(text)
    # Assert
    with pytest.raises(CS.CapsuleStructureError):
        invoke()


def test_gpfs_path_in_prompt_rejected():
    # Arrange
    text = "binds: /data/gpfs/projects/punim2354/cohort_a"
    # Act
    invoke = lambda: CS.assert_prompt_no_host_paths(text)
    # Assert
    with pytest.raises(CS.CapsuleStructureError):
        invoke()


def test_input_results_ground_truth_ref_in_prompt_rejected():
    # Arrange — the CORE-Bench ground-truth dir under the /input mount
    text = "## /input\n```\n/input/results/log_evaluate.txt\n```\n"
    # Act
    invoke = lambda: CS.assert_prompt_no_host_paths(text)
    # Assert
    with pytest.raises(CS.CapsuleStructureError):
        invoke()


def test_absolute_results_ref_in_prompt_rejected():
    # Arrange — a leading-slash absolute ``results`` reference
    text = "read /results/expected_outputs.json\n"
    # Act
    invoke = lambda: CS.assert_prompt_no_host_paths(text)
    # Assert
    with pytest.raises(CS.CapsuleStructureError):
        invoke()


def test_relative_results_output_subdir_passes():
    # Arrange — the scitex solver's OWN /workdir-relative results/
    # output subdir (the #159 prompt idiom) is NOT a leak and must pass
    text = (
        'stx.io.save(result, "results/metrics.json")\n'
        "# writes under <script>_out/results/metrics.json\n"
    )
    # Act
    result = CS.assert_prompt_no_host_paths(text)
    # Assert
    assert result is None


def test_root_proj_in_prompt_rejected():
    # Arrange
    text = "Read /root/proj/paper-scitex-clew/data/x.json"
    # Act
    invoke = lambda: CS.assert_prompt_no_host_paths(text)
    # Assert
    with pytest.raises(CS.CapsuleStructureError):
        invoke()


def test_virtual_paths_only_passes():
    # Arrange
    sample = (
        "## /input\n```\n/input/\n├── data/\n├── code/\n```\n"
        "## /questions\n```\n/questions/\n└── questions.json\n```\n"
        "## /workdir\n```\n/workdir/\n(empty)\n```\n"
    )
    # Act
    result = CS.assert_prompt_no_host_paths(sample)
    # Assert
    assert result is None


# EOF
