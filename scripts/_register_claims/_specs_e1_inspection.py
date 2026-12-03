"""E1 read-attribution claims, minted from data/paper_e1_inspection/summary.json.

DEVELOPMENT values: the archived pilot replays whose E1 misses were inspected
in detail (config/DEV_RUNS.yaml E1_INSPECTED;
docs/dev-runs/2026-11-20-e1-read-attribution.md), summarised by
scripts/paper/summarise_e1_inspection.py from each replay's own E1 score.
"""

from ._spec_helpers import scalar
from ._spec_types import ExperimentSpec

_DEV = "[dev, archived pilot replays, E1 read attribution]"

EXPERIMENTS_E1_INSPECTION = (
    ExperimentSpec(
        "paper_e1_inspection",
        (
            scalar(
                "e1_n_inspected_replays",
                "value",
                "/n_replays",
                "{:d}",
                lambda s: (
                    f"{_DEV} replays whose missed files were inspected in detail "
                    f"({', '.join(sorted(s['per_replay']))})"
                ),
            ),
            scalar(
                "e1_n_inspected_misses",
                "value",
                "/n_missed",
                "{:d}",
                f"{_DEV} missed files (E1 false negatives) in the inspected replays",
            ),
        ),
        producer="scripts/paper/summarise_e1_inspection.py",
    ),
)

# EOF
