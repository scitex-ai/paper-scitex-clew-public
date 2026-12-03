"""Per-cohort knowledge needed to stamp a SAC v3 ``spec.yaml`` for one capsule.

Single source of truth for cohort-letter -> on-disk paths + display labels.
Used by ``_emit.py`` to fill in the four mount-discipline binds and by
``_guard.py`` to validate that no oracle-shaped substring slipped in.

``capsule_root_rel`` is ALSO the SSoT for the capsule-corpus root that the
prose docs cite (``docs/COHORT_LAYOUT.md``, ``docs/benchmark_datasets/``) and
that ``scripts/cohorts/_shared/launcher/local_one_capsule_tui.sh`` hardcodes.
``tests/scripts/cohorts/dataset/test_corpus_path_ssot.py`` asserts those three
stay in agreement — card ``docs-corpus-path-drift`` (2026-07-28), where the
docs named a corpus path (``data/cohort_a_corebench/src/capsules/``) that
existed on no host, and that false path was then repeated as the premise for
authorizing a deletion. Change the value here, not in the docs or the launcher.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CohortInfo:
    letter: str  # "A" / "B" / "C"
    slug: str  # "cohort_a_corebench"
    benchmark: str  # human-readable; goes into prompt + labels
    # ROOT-RELATIVE SUFFIX (no leading slash) of the dir holding <id>/
    # subdirs. It is NOT anchored here — the caller supplies the anchor,
    # and the two live callers use DIFFERENT anchors:
    #   * ``_spec_paths._resolve_paths`` + ``stage_capsule._resolve_canonical``
    #     anchor at their ``repo_root`` arg (``--host-repo-root`` /
    #     ``$PAPER_SCITEX_CLEW_HOST_ROOT``);
    #   * ``launcher/local_one_capsule_tui.sh`` and the emitted
    #     ``spec.yaml`` volume binds anchor at ``$HOME``.
    # On operator-laptop only the ``$HOME`` anchor resolves: the corpus is
    # at ``$HOME/.scitex/dataset/...`` and the repo has no ``.scitex/dataset``
    # at all. Reconciling the two anchors is deliberately NOT done here
    # (it would change Spartan launch behaviour); see the "known
    # divergence" note in ``test_corpus_path_ssot.py``.
    capsule_root_rel: str
    capsule_id_re: re.Pattern  # id shape validator
    # repo-rel dir holding questions_*.json[l]; ``None`` for cohorts
    # whose per-capsule tree ships its own ``task.jsonl`` (no separate
    # questions bind). Cohort A on the modern for_solver layout
    # (2026-07-01 operator directive) is the first such cohort — its
    # capsule dir already carries ``task.jsonl`` + ``submission.*``
    # so the ``/questions:ro`` bind is dropped entirely (and every
    # ``mount source doesn't exist`` regression from the old
    # ``src/benchmark/`` path goes away with it).
    questions_dir_rel: str | None
    question_files: tuple[str, ...]  # filenames the agent should consult


COHORTS: dict[str, CohortInfo] = {
    "A": CohortInfo(
        letter="A",
        slug="cohort_a_corebench",
        benchmark="CORE-Bench",
        # Modern for_solver layout (2026-07-01 operator directive): each
        # per-capsule dir under this root ships ``task.jsonl``,
        # ``submission.schema.json``, ``submission.example.json``,
        # ``README.md``, and ``input/`` — so a SINGLE ``/capsule:ro``
        # bind carries everything the solver needs and the old
        # ``/questions:ro`` bind (which hardcoded ``src/benchmark/``, a
        # path that never existed on Spartan) can be dropped entirely.
        # Ground-truth for scoring lives at
        # ``.scitex/dataset/ai-for-science/corebench/eval/`` and is
        # NEVER bound into the container by construction.
        capsule_root_rel=".scitex/dataset/ai-for-science/corebench/for_solver",
        capsule_id_re=re.compile(r"^capsule-\d{3}$"),
        # No standalone questions dir — the per-capsule ``task.jsonl``
        # under ``/input/task.jsonl`` supersedes the old shared
        # questions.json. See ``_spec_paths._resolve_paths`` +
        # ``_emit.build_spec`` for how ``None`` propagates into a
        # dropped bind and a "n/a" prompt block.
        questions_dir_rel=None,
        question_files=(),
    ),
    "B": CohortInfo(
        letter="B",
        slug="cohort_b_bixbench",
        benchmark="BixBench",
        # Modern for_solver layout (mirrors cohort A's 2026-07-01
        # migration): each per-capsule dir under this root ships its
        # own ``task.jsonl`` (+ ``submission.*`` / ``README.md`` /
        # ``input/``), so a SINGLE ``/capsule:ro`` bind carries
        # everything the solver needs and no separate ``/questions:ro``
        # bind is required. The old ``src/capsules_extracted`` +
        # ``src/benchmark`` paths never materialized on Spartan; the
        # 59 for_solver capsules live under the path below with
        # ``capsule-NNN`` ids (not the pre-migration ``bix-NN``).
        capsule_root_rel=".scitex/dataset/ai-for-science/bixbench/for_solver",
        capsule_id_re=re.compile(r"^capsule-\d{3}$"),
        # No standalone questions dir — the per-capsule ``task.jsonl``
        # supersedes the old shared questions.jsonl (see cohort A).
        questions_dir_rel=None,
        question_files=(),
    ),
    "C": CohortInfo(
        letter="C",
        slug="cohort_c_biomysterybench",
        benchmark="BioMysteryBench",
        # Modern for_solver layout (mirrors cohorts A + B): each per-capsule
        # dir under this root ships its own ``task.jsonl`` (+ ``submission.*``
        # / ``README.md`` / ``input/``), so a SINGLE ``/capsule:ro`` bind
        # carries everything the solver needs and no separate
        # ``/questions:ro`` bind is required. Verified 2026-07-04 on Spartan:
        # 99 capsules (``capsule-001`` .. ``capsule-099``, native ids ``hb###``
        # / ``rec…``) live under the path below with ``capsule-NNN`` ids — NOT
        # the pre-migration ``problem-NN`` under
        # ``data/cohort_c_biomysterybench/src/capsules_extracted``.
        #
        # PROVENANCE DESIGN-FORK (scitex-dataset flag): BioMysteryBench
        # scoring is RUBRIC / free-text (``eval/answers.jsonl`` carries a
        # per-task ``rubric`` string, e.g. "Answer is the lung."), NOT the
        # numeric-value grounding cohorts A/B use. The answers are biological
        # interpretations of the per-capsule scRNA-seq inputs
        # (``input/{counts.mtx.gz,genes.tsv.gz,cells.tsv.gz}``), so a
        # ``cohortC_safe_sources.json`` DATA-ONLY allow-list CAN be produced
        # over those input files — but as of 2026-07-04 it does NOT yet exist
        # (``eval/`` on host + Spartan has ``answers.jsonl`` + ``evaluate.py``
        # only). Until scitex-dataset emits it, the signed arm cannot seed
        # source anchors; run the 4-capsule pilot UNSIGNED/plain first.
        capsule_root_rel=".scitex/dataset/ai-for-science/biomysterybench/for_solver",
        capsule_id_re=re.compile(r"^capsule-\d{3}$"),
        # No standalone questions dir — the per-capsule ``task.jsonl``
        # supersedes the old shared ``questions.jsonl`` (see cohorts A/B).
        questions_dir_rel=None,
        question_files=(),
    ),
}


def get_cohort(letter: str) -> CohortInfo:
    letter = letter.upper().strip()
    if letter not in COHORTS:
        raise ValueError(
            f"unknown cohort {letter!r}; expected one of {sorted(COHORTS)}"
        )
    return COHORTS[letter]


def validate_capsule_id(cohort: CohortInfo, capsule_id: str) -> None:
    if not cohort.capsule_id_re.match(capsule_id):
        raise ValueError(
            f"capsule_id {capsule_id!r} does not match cohort-{cohort.letter} "
            f"pattern {cohort.capsule_id_re.pattern!r}"
        )
