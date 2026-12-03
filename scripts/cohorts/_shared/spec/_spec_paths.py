"""Path resolution for the SAC v3 spec emitter.

Extracted from ``_emit.py`` 2026-06-04 to keep the orchestrator under
the project's 512-line-per-file limit; pure refactor, no behaviour
change.

Named ``_spec_paths`` rather than ``_paths`` to avoid colliding with
``cohorts/_shared/verify/_paths.py`` — both modules land on sys.path
during pytest collection.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from _config import CohortInfo

# Repo-root anchor SSoT. NEVER count parent directories -- see
# scripts/_shared/_paths.py for the rule and the incident behind it.
_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from _shared._paths import project_root  # noqa: E402


def repo_root() -> Path:
    """Repository root for the spec emitter, via marker search.

    Re-exported here so ``generate.py`` can drop its ``_HERE.parents[3]``
    without growing past the per-file line cap.
    """
    return project_root(__file__)

# Env override for the capsule bind source. Set by the cohort launcher
# (scripts/cohorts/_shared/launcher/spartan_array.sbatch via
# stage_capsule.py) to point ``/input`` at a leak-stripped staging
# copy instead of the canonical capsule tree. See the docstring on
# ``_resolve_paths`` for details.
_CAPSULE_OVERRIDE_ENV = "CLEW_CAPSULE_BIND_OVERRIDE"


def _resolve_paths(
    cohort: CohortInfo,
    capsule_id: str,
    repo_root: Path,
    sif_path: Path,
    runs_root: Path,
    prompts_dir: Path | None,
) -> dict[str, Path | None]:
    """Compute every absolute host path the spec needs.

    ``repo_root`` here is the **bind-source root** — i.e. the path the
    host's apptainer sees, NOT the path the script itself sees on its
    local filesystem. When running inside a SAC SIF, the parent
    container's /work mount makes ``(SIF /work) != (host workdir)``;
    bind sources MUST be host-visible or apptainer FATALs with
    ``"bind source ... doesn't exist"`` (verified live 2026-06-03 —
    capsule-0201225 hung 50 minutes pre-SDK because SIF-local ``/work``
    binds were passed verbatim to the host listen's apptainer-exec).
    The generator's ``--host-repo-root`` flag (or
    ``PAPER_SCITEX_CLEW_HOST_ROOT`` env) is how callers running inside
    a SIF supply the bare-host path.

    We deliberately do NOT call ``.resolve()`` on the bind-source paths:
    on a path that doesn't exist locally (the typical in-SIF case for
    host paths) ``.resolve()`` still returns an absolute path, but on
    a path that DOES exist locally as a symlink it follows the link.
    For SAC-from-SAC we want the literal host string the apptainer
    runtime will receive — no symlink traversal at spec-emit time.

    ``sif_path`` keeps ``.resolve()`` because the SIF on disk is
    rarely a symlink and the validator likes the canonical form.

    ``CLEW_CAPSULE_BIND_OVERRIDE`` env (lead-learnings/14, 2026-06-11):
    when set, the value REPLACES the computed ``capsule_dir``. The
    cohort launcher uses this to bind a leak-stripped staging copy
    (see ``scripts/cohorts/_shared/launcher/stage_capsule.py``) at
    ``/input`` so the agent cannot read CORE-Bench's bundled
    ``results/`` + ``code/dump/{log_evaluate,pred_label}.txt`` answer
    files. Canonical capsules_extracted/<id>/ stays untouched (it is
    the scoring ground-truth and must be byte-identical to upstream).
    Background: jobid 26002134 (capsule-0220918, 2026-06-11) bound
    canonical at /input, the agent walked into /input/code/dump/ and
    self-admitted reading the parked leak file. Renaming was
    insufficient; stripping must happen in a separate staged copy.
    """
    capsule_dir = repo_root / cohort.capsule_root_rel / capsule_id
    override = os.environ.get(_CAPSULE_OVERRIDE_ENV)
    if override:
        capsule_dir = Path(override)
    # Cohorts on the modern per-capsule layout (task.jsonl inside the
    # capsule dir itself) have ``questions_dir_rel=None`` — see cohort
    # A on the ``for_solver`` tree (2026-07-01 operator directive).
    # Propagate ``None`` all the way through so the emitter can drop
    # the ``/questions:ro`` bind and the prompt stamper can render an
    # "n/a" note in place of the questions block.
    if cohort.questions_dir_rel is None:
        questions_dir: Path | None = None
    else:
        questions_dir = repo_root / cohort.questions_dir_rel
    workdir = runs_root / capsule_id
    return {
        "capsule": capsule_dir,
        "questions": questions_dir,
        "prompts": prompts_dir,
        "workdir": workdir,
        "sif": sif_path.resolve(),
    }
