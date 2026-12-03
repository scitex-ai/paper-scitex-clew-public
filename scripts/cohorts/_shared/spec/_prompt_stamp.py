"""Prompt-template stamping for the SAC v3 spec emitter.

Extracted from ``_emit.py`` 2026-06-04. Substitutes the per-capsule
placeholders into the operator's prompt template:

- ``{{CAPSULE_ID}}``           — the assigned capsule id
- ``{{COHORT}}``               — the cohort letter (A/B/C)
- ``{{BENCHMARK}}``            — the cohort's display benchmark name
                                  (retained for downstream stub-prompt
                                  unit tests; the published prompt
                                  templates removed the CONTEXT block
                                  that referenced this in the
                                  2026-06-04 leak-rewrite)
- ``{{QUESTION_FILES_BLOCK}}`` — the per-cohort `/questions/*.json[l]`
                                  filenames, indented column-aligned
- ``{{DIRECTORY_TREE}}``       — DEPRECATED single multi-root tree
                                  spanning all binds. Retained for any
                                  template still using it; the current
                                  published templates use the split
                                  variants below instead.
- ``{{SOURCE_TREE}}``          — multi-root tree of the READ-ONLY
                                  source binds (/input + /questions
                                  + /prompts, plus /workdir-example
                                  when scitex arm). Retained for any
                                  template using a single aggregated
                                  source tree.
- ``{{OUTPUT_TREE}}``          — tree of the writable /workdir bind.
- ``{{TREE_INPUT}}``         — single-root tree of /input.
- ``{{TREE_QUESTIONS}}``       — single-root tree of /questions.
- ``{{TREE_PROMPTS}}``         — single-root tree of /prompts.
- ``{{TREE_WORKDIR_EXAMPLE}}`` — single-root tree of
                                  /workdir-example. Always emits the
                                  graceful "host path not supplied"
                                  marker when not in scope (plain arm).
- ``{{TREE_WORKDIR}}``         — single-root tree of /workdir,
                                  always force-empty.

Any placeholder left unsubstituted raises a hard RuntimeError — the
emitter refuses to produce a spec whose prompt would crash on read.
"""

from __future__ import annotations

from pathlib import Path

from _config import CohortInfo
from _tree import _render_multi_root_tree


def _stamp_prompt(
    prompt_tmpl: str,
    *,
    capsule_id: str,
    cohort: CohortInfo,
    capsule_dir: Path | None = None,
    questions_dir: Path | None = None,
    prompts_dir: Path | None = None,
    workdir: Path | None = None,
    workdir_example_dir: Path | None = None,
) -> str:
    """Fill {{CAPSULE_ID}} / {{COHORT}} / {{BENCHMARK}} /
    {{QUESTION_FILES_BLOCK}} / {{DIRECTORY_TREE}}.

    Indented question-files block mirrors the layout in the template.

    The ``{{DIRECTORY_TREE}}`` placeholder is filled with a multi-root
    tree-like rendering across the 4 bind sources the agent will see
    inside the container: ``/input``, ``/questions``, ``/prompts``,
    ``/workdir``. Any of the host-side paths passed as ``None`` get a
    graceful placeholder marker — used by unit tests that don't want
    to plumb real host directories.
    """
    # Cohorts on the modern per-capsule layout (cohort A from
    # 2026-07-01) carry ``task.jsonl`` inside the capsule itself and
    # drop the shared /questions bind. When there are no question
    # files to enumerate, render an "n/a" note pointing the agent at
    # the in-capsule ``/input/task.jsonl`` instead — keeps the
    # {{QUESTION_FILES_BLOCK}} placeholder well-defined without
    # dangling references to a bind that no longer exists.
    if cohort.question_files:
        qfiles_lines = "\n".join(
            f"    /questions/{f}"
            for f in cohort.question_files
        )
    else:
        qfiles_lines = "    n/a - see /input/task.jsonl"
    # Split tree (operator brief msg 680, 2026-06-04): the prompt
    # template now carries TWO tree subsections — Source > Tree (read-
    # only mounts) and Outputs > Tree (the writable /workdir). The old
    # single multi-root tree is kept available via {{DIRECTORY_TREE}}
    # for any caller still using it.
    source_roots: dict[str, Path | None] = {
        "/input": capsule_dir,
        "/questions": questions_dir,
        "/prompts": prompts_dir,
    }
    if workdir_example_dir is not None:
        source_roots["/workdir-example"] = workdir_example_dir
    output_roots: dict[str, Path | None] = {
        "/workdir": workdir,
    }
    # Composite (legacy) tree concatenates source + output sections.
    all_roots = dict(source_roots)
    all_roots["/workdir"] = workdir
    source_tree = _render_multi_root_tree(source_roots)
    output_tree = _render_multi_root_tree(output_roots)
    composite_tree = _render_multi_root_tree(all_roots)
    # Per-bind trees, one root each. Operator brief msg 701, 2026-06-04:
    # the prompt's ### /input subsection should hold its own tree
    # inline, etc. — co-locating the bind's tree with its description
    # instead of one big ### Tree umbrella.
    per_bind = {
        "{{TREE_INPUT}}": _render_multi_root_tree({"/input": capsule_dir}),
        "{{TREE_QUESTIONS}}": _render_multi_root_tree({"/questions": questions_dir}),
        "{{TREE_PROMPTS}}": _render_multi_root_tree({"/prompts": prompts_dir}),
        "{{TREE_WORKDIR_EXAMPLE}}": _render_multi_root_tree(
            {"/workdir-example": workdir_example_dir}
        ),
        "{{TREE_WORKDIR}}": _render_multi_root_tree({"/workdir": workdir}),
    }
    stamped = (
        prompt_tmpl
        .replace("{{CAPSULE_ID}}", capsule_id)
        .replace("{{COHORT}}", cohort.letter)
        .replace("{{BENCHMARK}}", cohort.benchmark)
        .replace("{{QUESTION_FILES_BLOCK}}", qfiles_lines)
        .replace("{{SOURCE_TREE}}", source_tree)
        .replace("{{OUTPUT_TREE}}", output_tree)
        .replace("{{DIRECTORY_TREE}}", composite_tree)
    )
    for tag, tree_text in per_bind.items():
        stamped = stamped.replace(tag, tree_text)
    remaining = [
        ln for ln in stamped.splitlines() if "{{" in ln and "}}" in ln
    ]
    if remaining:
        raise RuntimeError(
            f"unsubstituted placeholders remain in stamped prompt: "
            f"{remaining[:3]}"
        )
    return stamped
