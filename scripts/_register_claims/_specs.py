"""Declarative table of every manuscript claim, one entry per claim.

WHY THIS IS A TABLE. main() used to carry twelve near-identical blocks --
load a summary.json, then a run of add(...) calls -- and grew by one block per
experiment until it was 894 lines against a 512 limit. Adding an experiment is
a DATA edit, so the per-experiment definitions live here as data.

WHY THE ENTRIES ARE CALLABLES AND NOT PLAIN VALUES. A claim's value is an
expression over the summary dict (``str(s["scitex_io"]["n_unique_extensions"])``),
and several blocks compute before minting -- exp_01 derives median overheads
and per-row inner diffs from ``s["results"]``. A pure (key, format) table
cannot express that, so ``value`` and ``context`` are functions of the loaded
summary. Most collapse to one line; the computed ones stay honest.

The ``test`` label passed to scitex-writer is ExperimentSpec.label, which is
NOT always the directory name (exp_01's bm198 row loads a nested summary but
labels its claims ``exp_01_clew_overhead_bm198``).

RETIRED 2026-11-25: the thirteen pre-rewrite specs (exp_package_stats,
exp_round_trip_io, exp_session_patterns, exp_01_clew_overhead[_bm198],
exp_02_tamper_detection, exp_06_figrecipe_separation, exp_07_grouper_dedup,
exp_08_mcp_coverage, exp_09_clew_levels, exp_scholar_citations, cohort_scope,
exp_cohort_a_v1). None of their claims is cited by a \vclaim in the built
manuscript or supplementary, and each claim still in the corpus was archived
(docs/dev-runs/2026-11-25-retired-claims.json) and retired through writer
(``register_claims.py --retire-undeclared``). Their evidence files and
producers are kept; a spec comes back with the sentence that cites it.
"""

from ._spec_types import ClaimSpec, ExperimentSpec
from ._specs_e1_e2 import EXPERIMENTS_E1_E2
from ._specs_e1_inspection import EXPERIMENTS_E1_INSPECTION
from ._specs_e3 import EXPERIMENTS_E3
from ._specs_e5 import EXPERIMENTS_E5
from ._specs_fig1 import EXPERIMENTS_FIG1
from ._specs_noharm import EXPERIMENTS_NOHARM

# The manuscript's claims (2026-11-25 rewrite): DEVELOPMENT values,
# each minted from the evidence file one scripts/paper/ producer wrote from
# an archived run named in config/DEV_RUNS.yaml. After the freeze the
# producers re-run on post-freeze material; the claim ids stay.
EXPERIMENTS = (
    EXPERIMENTS_E1_E2
    + EXPERIMENTS_E1_INSPECTION
    + EXPERIMENTS_E3
    + EXPERIMENTS_E5
    + EXPERIMENTS_NOHARM
    + EXPERIMENTS_FIG1
)


def select_specs(experiments, only=None):
    """The specs to (re-)mint: all, or only the named ones.

    ``only`` lets a new experiment be registered without re-minting every
    older claim (whose evidence may predate the current scripts). An unknown
    name is an error, never a silent no-op.
    """
    if not only:
        return tuple(experiments)
    names = {s.name for s in experiments}
    unknown = sorted(set(only) - names)
    if unknown:
        raise SystemExit(f"--only: no ExperimentSpec named {unknown}")
    return tuple(s for s in experiments if s.name in set(only))


# cohort_a_v0_pilot: RETIRED 2026-07-28. Nine claims were minted here from a
# hard-coded 2026-05-05 pilot snapshot with
#     output_file = "GITIGNORED/cohort_a_v0_pilot.txt"   -- never existed
#     output_hash = "honor-system-masking"               -- NOT A HASH
# i.e. the FORM of a verified claim around a hand-typed number, which is worse
# than weak evidence because it is what a reader checks INSTEAD of asking where
# the number came from. All nine were verified UNCITED before removal. If the
# pilot numbers are wanted back, the route is a producing script under
# @stx.session writing a committed summary.json, like every other entry above.

__all__ = ["EXPERIMENTS", "ClaimSpec", "ExperimentSpec", "select_specs"]

# EOF
