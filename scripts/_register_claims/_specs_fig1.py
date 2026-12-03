"""Fig. 1 claims: the running example's slice and the material it replaces.

DEVELOPMENT values. Minted from ``data/paper_fig1/slice_counts.csv``, written
by ``scripts/paper/summarise_fig1_slice.py`` from the clew slice of the
running-example claim (``CONFIG.FIG1.CLAIM_ID``) and from the size of the
archived E3 run directory (``CONFIG.DEV_RUNS.E3_FAULTS``). Every claim carries
a row/column locator, so ``clew verify`` re-reads its number from the table.
"""

import os

from ._spec_helpers import load_keyed_csv
from ._spec_types import ClaimSpec, ExperimentSpec

_DEV = "[dev, running example e3_reached_correct]"

RAW = "archived run directory"
L0 = "slice level 0"
L1 = "slice level 1"


def counts_csv_path(ctx):
    return os.path.join(ctx.data_dir, "paper_fig1", "slice_counts.csv")


#: ``{row["material"]: row}`` through the registrar's one CSV reader
#: (_spec_helpers.read_csv_rows).
load_counts_csv = load_keyed_csv("material")


def _located(cid, material, column, cast, context):
    """A claim whose one number sits at (material row, column)."""

    def value(table):
        return {"n": cast(table[material][column]), "template": "{n}"}

    return ClaimSpec(
        cid,
        "value",
        value,
        f"{_DEV} {context}",
        source_keys={"n": {"row": {"material": material}, "column": column}},
    )


EXPERIMENTS_FIG1 = (
    ExperimentSpec(
        "paper_fig1",
        (
            _located(
                "slice_example_runs_l0", L0, "runs", int, "runs in the level-0 slice"
            ),
            _located(
                "slice_example_files_l0", L0, "files", int, "files in the level-0 slice"
            ),
            _located(
                "slice_example_runs_l1", L1, "runs", int, "runs in the level-1 slice"
            ),
            _located(
                "slice_example_files_l1", L1, "files", int, "files in the level-1 slice"
            ),
            _located(
                "slice_example_code_l1",
                L1,
                "code",
                int,
                "project code files (imported modules) in the level-1 slice",
            ),
            _located(
                "slice_example_config_l1",
                L1,
                "config",
                int,
                "configuration files in the level-1 slice",
            ),
            _located(
                "slice_example_external_l1",
                L1,
                "external",
                int,
                "external inputs (outside the project, not bundled) in the "
                "level-1 slice",
            ),
            _located(
                "slice_example_mb_l1",
                L1,
                "megabytes",
                float,
                "size of the level-1 slice's files, MB (10^6 bytes)",
            ),
            _located(
                "slice_example_raw_files",
                RAW,
                "files",
                int,
                "regular files in the archived E3 run directory",
            ),
            _located(
                "slice_example_raw_mb",
                RAW,
                "megabytes",
                float,
                "size of the archived E3 run directory, MB (10^6 bytes)",
            ),
        ),
        path_of=counts_csv_path,
        producer="scripts/paper/summarise_fig1_slice.py",
        load=load_counts_csv,
    ),
)

# EOF
