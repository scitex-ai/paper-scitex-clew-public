"""E1 (capture) and E2 (claim slices) claims: DEVELOPMENT values.

Minted from data/paper_e1_e2_slices/summary.json, written by
scripts/paper/summarise_e1_e2_slices.py from the archived batch-2 A3 replay
(CONFIG.DEV_RUNS.E2_BATCH2, clew 0.30.0). Every claim is located: a
scalar by a JSON pointer to its own key, an "n/N" by one pointer per count;
the manuscript text supplies units and percent signs.

E1 is reported as mean and sample sd over runs (the instrument, replay-table,
prints mean ± sd), hence ``_mean`` / ``_sd``. E2 size values are per-claim
MEDIANS at slice level 1. The E2 minimality fraction and size medians carry
bootstrap confidence intervals (``<key>_ci_lower`` / ``<key>_ci_upper``,
claims resampled; parameters from config/BOOTSTRAP.yaml), each bound in the
format of its estimate.
"""

from ._spec_helpers import ratio, scalar
from ._spec_types import ExperimentSpec

_CTX = "[dev, clew 0.30.0, batch-2 A3 replay]"


def _f2(key):
    return f"/{key}", "{:.2f}"


def _g3(key):
    return f"/{key}", "{:.3g}"


def _int(key):
    return f"/{key}", "{:d}"


def _pct(key):
    # the producer writes each target in percent too (``<key>_pct``)
    return f"/{key}_pct", "{:g}"


def _ci(key, fmt, what):
    """The two bootstrap-CI bound claims of the estimate ``key``, in its format."""
    return tuple(
        _claim(
            f"{key}_ci_{side}",
            "statistic",
            (f"/{key}_ci_{side}", fmt),
            f"{what}: {side} bound of the bootstrap CI (claims resampled)",
        )
        for side in ("lower", "upper")
    )


def _claim(cid, ctype, located, context):
    pointer, fmt = located
    return scalar(cid, ctype, pointer, fmt, f"{_CTX} {context}")


def _ratio(cid, num, den, context):
    return ratio(cid, f"/{num}", f"/{den}", f"{_CTX} {context}")


EXPERIMENTS_E1_E2 = (
    ExperimentSpec(
        "paper_e1_e2_slices",
        (
            # ---- E1 capture (session-script units vs the strace truth)
            _claim(
                "e1_recall_mean",
                "statistic",
                _f2("e1_recall_mean"),
                "E1 capture recall of session-script units vs strace, mean over runs",
            ),
            _claim(
                "e1_recall_sd",
                "statistic",
                _f2("e1_recall_sd"),
                "E1 capture recall, sample sd over runs",
            ),
            _claim(
                "e1_precision_mean",
                "statistic",
                _f2("e1_precision_mean"),
                "E1 capture precision of session-script units vs strace, mean over runs",
            ),
            _claim(
                "e1_precision_sd",
                "statistic",
                _f2("e1_precision_sd"),
                "E1 capture precision, sample sd over runs",
            ),
            _claim(
                "e1_n_runs", "value", _int("e1_n_runs"), "E1/E2 replayed agent runs"
            ),
            _claim(
                "e1_n_projects",
                "value",
                _int("e1_n_projects"),
                "E1/E2 distinct projects (3 runs each)",
            ),
            # ---- E2 sufficiency
            _ratio(
                "e2_sufficiency",
                "e2_n_sufficient",
                "e2_n_feasible",
                "E2 level-1 sufficiency: claims reproduced by re-running only the slice / feasible claims",
            ),
            _claim(
                "e2_n_infeasible",
                "value",
                _int("e2_n_infeasible"),
                "E2 claims whose level-1 slice holds no recorded run (sufficiency not testable)",
            ),
            # ---- E2 minimality (L1 node ablation)
            _ratio(
                "e2_minimality",
                "e2_minimality_necessary",
                "e2_minimality_decided",
                "E2 level-1 minimality: necessary slice nodes / decided nodes, pooled",
            ),
            _claim(
                "e2_minimality_frac",
                "statistic",
                _f2("e2_minimality_frac"),
                "E2 level-1 minimality: fraction of decided slice nodes that are necessary",
            ),
            *_ci("e2_minimality_frac", "{:.2f}", "E2 level-1 minimality fraction"),
            _claim(
                "e2_unnecessary_input",
                "value",
                _int("e2_unnecessary_input"),
                "E2 level-1 unnecessary nodes: inputs read whose content does not reach the claim",
            ),
            _claim(
                "e2_unnecessary_code",
                "value",
                _int("e2_unnecessary_code"),
                "E2 level-1 unnecessary nodes: code modules loaded but unused",
            ),
            # ---- E2 size (L1 per-claim medians, slice / raw)
            _claim(
                "e2_size_files_median",
                "statistic",
                _g3("e2_size_files_median"),
                "E2 level-1 size: per-claim median slice/raw FILES, reviewer view "
                "(run dirs and input data removed from both sides; primary size "
                "metric, descriptive, no threshold)",
            ),
            *_ci(
                "e2_size_files_median",
                "{:.3g}",
                "E2 level-1 size, median slice/raw files (reviewer view)",
            ),
            _claim(
                "e2_size_files_all_median",
                "statistic",
                _g3("e2_size_files_all_median"),
                "E2 level-1 size: per-claim median slice/raw files, all project files",
            ),
            *_ci(
                "e2_size_files_all_median",
                "{:.3g}",
                "E2 level-1 size, median slice/raw files (all project files)",
            ),
            _claim(
                "e2_size_bytes_median",
                "statistic",
                _g3("e2_size_bytes_median"),
                "E2 level-1 size: per-claim median slice/raw BYTES, all project files (original metric)",
            ),
            *_ci(
                "e2_size_bytes_median",
                "{:.3g}",
                "E2 level-1 size, median slice/raw bytes (all project files)",
            ),
            _claim(
                "e2_size_bytes_noinputs_median",
                "statistic",
                _g3("e2_size_bytes_noinputs_median"),
                "E2 level-1 size: per-claim median slice/raw bytes with input data removed from both sides",
            ),
            # fixed decimals: the lower bound would print in e-notation under {:.3g}
            *_ci(
                "e2_size_bytes_noinputs_median",
                "{:.5f}",
                "E2 level-1 size, median slice/raw bytes (input data removed)",
            ),
            # ---- E2 bootstrap-CI parameters (config/BOOTSTRAP.yaml constants)
            _claim(
                "e2_ci_level_pct",
                "value",
                ("/e2_ci_level_pct", "{:g}"),
                "E2 bootstrap CI confidence level (percent)",
            ),
            _claim(
                "e2_ci_n_resamples",
                "value",
                _int("e2_ci_n_resamples"),
                "E2 bootstrap CI: resamples per interval",
            ),
            # ---- PROPOSED targets (config/TARGETS.yaml; not frozen)
            _claim(
                "e2_target_sufficiency_pct",
                "value",
                _pct("e2_target_sufficiency"),
                "E2 PROPOSED target: minimum level-1 sufficiency (percent)",
            ),
            _claim(
                "e2_target_minimality_pct",
                "value",
                _pct("e2_target_minimality"),
                "E2 PROPOSED target: minimum level-1 minimality (percent)",
            ),
            _claim(
                "e2_target_size_bytes_pct",
                "value",
                _pct("e2_target_size_bytes"),
                "E2 original target, missed: maximum slice/raw bytes (percent)",
            ),
        ),
        producer="scripts/paper/summarise_e1_e2_slices.py",
    ),
)

# EOF
