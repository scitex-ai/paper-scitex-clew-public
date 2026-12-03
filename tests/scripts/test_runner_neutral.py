"""Tests for scripts/_runner/_neutral.py and the solver-facing task text.

Real files on disk only (a prepared-task dir laid out like a dataset
preparer writes it); no mocks.

Run:
    /home/ywatanabe/.venv-3.12/bin/python -m pytest tests/scripts/test_runner_neutral.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts/cohorts/_shared/verify"))

import lint_solver_leaks
from scitex_dataset.ai_for_science import SolverProjectLeakError
from scripts._runner._files import read_json, write_json
from scripts._runner._neutral import (
    QUESTIONS_FILE,
    dataset_submission,
    neutral_project,
)

TASK_TEXT = REPO_ROOT / "scripts/_runner/tasks/reproduce_and_answer.txt"
TASK_IDS = ("bench/thing-0001__question_aa", "bench/thing-0001__question_bb")
TASK_JSONL = (
    '{"task_id": "bench/thing-0001__question_aa", "prompt": "Run main.py. Report x."}\n'
    '{"task_id": "bench/thing-0001__question_bb", "prompt": "Run main.py. Report y."}\n'
)


ANSWERS_JSONL = (
    '{"task_id": "bench/thing-0001__question_aa", "answer": {"value": 0.73519}}\n'
    '{"task_id": "bench/thing-0001__question_bb", "answer": {"value": 12.4471}}\n'
)


@pytest.fixture
def task_dir(tmp_path: Path) -> Path:
    """A capsule dir in the scitex-dataset layout: <bench>/for_solver/<dir>
    next to the operator-side <bench>/eval/answers.jsonl."""
    d = tmp_path / "bench/for_solver/capsule-001"
    (d / "input/code").mkdir(parents=True)
    (d / "input/code/main.py").write_text("print(1)\n")
    (d / "input/.DS_Store").write_bytes(b"\0junk")
    (d / "task.jsonl").write_text(TASK_JSONL)
    (d / "README.md").write_text(f"answer task ids {TASK_IDS}\n")
    (tmp_path / "bench/eval").mkdir(parents=True)
    (tmp_path / "bench/eval/answers.jsonl").write_text(ANSWERS_JSONL)
    return d


@pytest.fixture
def built(task_dir: Path, tmp_path: Path) -> dict:
    out, mapping = tmp_path / "p", tmp_path / "ops/map.json"
    neutral_project(task_dir, out, mapping)
    return {"out": out, "mapping": mapping, "tmp": tmp_path}


def test_neutral_project_numbers_questions_neutrally(built):
    # Arrange
    path = built["out"] / QUESTIONS_FILE
    # Act
    ids = [q["id"] for q in read_json(path)]
    # Assert
    assert ids == ["q1", "q2"]


def test_neutral_project_questions_carry_no_task_id(built):
    # Arrange
    path = built["out"] / QUESTIONS_FILE
    # Act
    text = path.read_text()
    # Assert
    assert not any(tid in text for tid in TASK_IDS)


def test_neutral_project_copies_input_only_without_os_junk(built):
    # Arrange
    out = built["out"]
    # Act
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    # Assert
    assert files == ["code/main.py", QUESTIONS_FILE]


def test_neutral_project_mapping_resolves_question_ids(built):
    # Arrange
    mapping = built["mapping"]
    # Act
    ids = read_json(mapping)["ids"]
    # Assert
    assert ids == {"q1": TASK_IDS[0], "q2": TASK_IDS[1]}


def test_neutral_project_refuses_mapping_inside_project(task_dir, tmp_path):
    # Arrange
    out = tmp_path / "p"
    # Act
    call = lambda: neutral_project(task_dir, out, out / "map.json")
    # Assert
    with pytest.raises(ValueError):
        call()


def test_neutral_project_refuses_an_input_holding_the_answer_key(task_dir, tmp_path):
    # Arrange
    (task_dir / "input/notes.dat").write_text(ANSWERS_JSONL)
    # Act
    call = lambda: neutral_project(task_dir, tmp_path / "p", tmp_path / "ops/map.json")
    # Assert
    with pytest.raises(SolverProjectLeakError):
        call()


def test_neutral_project_refuses_an_input_restating_a_reference_value(
    task_dir, tmp_path
):
    # Arrange
    (task_dir / "input/code/README.md").write_text("expected accuracy: 0.7352\n")
    # Act
    call = lambda: neutral_project(task_dir, tmp_path / "p", tmp_path / "ops/map.json")
    # Assert
    with pytest.raises(SolverProjectLeakError):
        call()


def test_dataset_submission_keeps_unanswered_questions_as_null(built):
    # Arrange
    answers = write_json(built["tmp"] / "answers.json", {"q2": 0.5})
    # Act
    rows = dataset_submission(answers, built["mapping"])
    # Assert
    assert rows == [
        {"task_id": TASK_IDS[0], "answer": None},
        {"task_id": TASK_IDS[1], "answer": 0.5},
    ]


def test_dataset_submission_without_answers_file_is_all_null(built):
    # Arrange
    missing = built["tmp"] / "missing.json"
    # Act
    rows = dataset_submission(missing, built["mapping"])
    # Assert
    assert [r["answer"] for r in rows] == [None, None]


def test_leak_lint_scans_the_runner_task_text():
    # Arrange
    repo = REPO_ROOT
    # Act
    _, texts = lint_solver_leaks.collect_targets(repo)
    # Assert
    assert TASK_TEXT in texts


def test_runner_task_text_is_leak_free():
    # Arrange
    repo = REPO_ROOT
    # Act
    # staged skills are gitignored launch-time copies of whatever packages the
    # host has installed; they are linted by `make check-leaks` after staging,
    # so they must not make this repository-content test environment-dependent
    leaks = lint_solver_leaks.lint(
        repo, include_staged_skills=False, extra_paths=[TASK_TEXT]
    )
    # Assert
    assert leaks == []


def test_leak_lint_extra_path_flags_a_task_id(task_dir):
    # Arrange
    (task_dir / "README.md").write_text("see capsule-1234567\n")
    # Act
    leaks = lint_solver_leaks.lint(REPO_ROOT, extra_paths=[task_dir])
    # Assert
    assert any(leak.rule == "capsule-id" for leak in leaks)
