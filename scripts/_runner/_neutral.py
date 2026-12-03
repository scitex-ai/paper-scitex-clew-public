"""Neutral solver projects from a prepared dataset capsule, and back.

Thin delegate: scitex-dataset owns the assembly and its guard
(``scitex_dataset.ai_for_science.build_solver_project``). A prepared capsule
dir (``for_solver/capsule-NNN/``: ``input/`` + ``task.jsonl``) becomes a
project dir = ``input/`` (minus OS junk) + ``questions.json``
``[{"id": "q1", "question": ...}, ...]``; the ``q<n> -> task id`` mapping is
written OUTSIDE the project (operator side). The finished project is refused
-- and removed -- if it holds any operator file, a copy of an ``eval/`` file, a
symlink out of the project, a task/capsule identifier, or an answer value of
its own tasks.

``dataset_submission`` converts the solver's ``answers.json`` (``{"q1": value,
...}``, the format the task text declares) back into the dataset's
``[{"task_id", "answer"}]`` array for the operator-side scorer.
"""

from __future__ import annotations

from pathlib import Path

from scitex_dataset.ai_for_science import build_solver_project, submission_from_answers

QUESTIONS_FILE = "questions.json"
ANSWERS_FILE = "answers.json"


def default_eval_dir(task_dir: str | Path) -> Path:
    """``<bench>/eval`` of a ``<bench>/for_solver/capsule-NNN`` dir."""
    return Path(task_dir).resolve().parent.parent / "eval"


def neutral_project(task_dir: str | Path, out: str | Path, mapping: str | Path,
                    eval_dir: str | Path | None = None) -> dict:  # fmt: skip
    return build_solver_project(task_dir, out, mapping=mapping,
                                eval_dir=eval_dir or default_eval_dir(task_dir))  # fmt: skip


def dataset_submission(answers: str | Path | None, mapping: str | Path) -> list[dict]:
    """``[{"task_id", "answer"}]`` for every mapped question; an unanswered
    question (or a missing/unreadable answers file) becomes ``answer: None``."""
    return submission_from_answers(answers, mapping)
