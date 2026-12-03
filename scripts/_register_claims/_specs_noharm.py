"""Claims for the no-harm check and the manipulation check (batch-2 capsules).

Evidence: data/paper_noharm/summary.json, written by
scripts/paper/summarise_noharm.py from the archived batch-2 capsule runs
(CONFIG.DEV_RUNS.BATCH2_RUNS). DEVELOPMENT values; reported, not interpreted.

Every claim is located: the "n/N" claims by one JSON pointer per count into
the per-arm table (``per_arm/<arm>``), the counts by a pointer to their key.
"""

from ._spec_helpers import ratio, scalar
from ._spec_types import ExperimentSpec

_DEV = "[dev, batch-2 capsules, A0 plain vs A3 SciTeX]"


def _arm(arm, num, den):
    return f"/per_arm/{arm}/{num}", f"/per_arm/{arm}/{den}"


EXPERIMENTS_NOHARM = (
    ExperimentSpec(
        "paper_noharm",
        (
            ratio(
                "noharm_acc_a0",
                *_arm("A0", "correct", "n_questions"),
                f"{_DEV} no-harm check: A0 (plain) capsule answers correct / questions, all runs",
            ),
            ratio(
                "noharm_acc_a3",
                *_arm("A3", "correct", "n_questions"),
                f"{_DEV} no-harm check: A3 (SciTeX) capsule answers correct / questions, all runs",
            ),
            scalar(
                "noharm_n_projects",
                "value",
                "/n_projects",
                "{:d}",
                f"{_DEV} number of capsule projects",
            ),
            scalar(
                "noharm_n_repeats",
                "value",
                "/n_repeats",
                "{:d}",
                f"{_DEV} repeats per arm x project cell",
            ),
            scalar(
                "noharm_n_projects_differing",
                "value",
                "/n_projects_differing",
                "{:d}",
                lambda s: (
                    f"{_DEV} projects whose summed correct answers differ between arms "
                    f"({', '.join(s['projects_differing']) or 'none'})"
                ),
            ),
            ratio(
                "manip_check_a3",
                *_arm("A3", "manip_took", "n_runs"),
                f"{_DEV} manipulation check, A3 runs passing / runs (scripts/, "
                "successful @session run, stx.io, clew audit capture active)",
            ),
            ratio(
                "manip_check_a0",
                *_arm("A0", "manip_took", "n_runs"),
                f"{_DEV} manipulation check, A0 runs passing / runs (same instrument)",
            ),
        ),
        producer="scripts/paper/summarise_noharm.py",
    ),
)

# EOF
