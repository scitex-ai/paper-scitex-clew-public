"""E5 (is it cheap?) claims, minted from data/paper_e5_cost/summary.json.

DEVELOPMENT values: the archived E5 runs (config/DEV_RUNS.yaml), recording
overhead on scitex-clew 0.31.0 and verification cost on 0.26.0, summarised by
scripts/paper/summarise_e5_cost.py. Units are supplied by the manuscript text;
values are plain numbers, each located by a JSON pointer to the key that holds
it in the unit the text states (the producer writes ms / KiB / MiB / percent
alongside seconds / bytes / fractions).
"""

from ._spec_helpers import scalar
from ._spec_types import ExperimentSpec


def _ov(s):
    return f"[dev, clew {s['provenance']['clew_version_overhead']}, E5 overhead run]"


def _vf(s):
    return f"[dev, clew {s['provenance']['clew_version_verify']}, E5 verify run]"


def _per_input_claims(size, tag, label):
    p = lambda s: s["per_input"][size]
    ptr = lambda key: f"/per_input/{size}/{key}"
    ctx = lambda what: (
        lambda s: (
            f"{_ov(s)} recording cost per {label} input, ms: {what} of the least-squares "
            f"(Clew-on x N inputs) interaction over {p(s)['n_units']} timed runs of the synthetic "
            f"one-part projects, N = {', '.join(map(str, p(s)['n_inputs_levels']))}"
        )
    )
    return (
        scalar(
            f"e5_cost_per_input_{tag}_ms",
            "statistic",
            ptr("slope_ms"),
            "{:.1f}",
            ctx("estimate"),
        ),
        scalar(
            f"e5_cost_per_input_{tag}_ms_ci_lo",
            "statistic",
            ptr("ci_lo_ms"),
            "{:.1f}",
            ctx("stratified percentile-bootstrap interval, lower end"),
        ),
        scalar(
            f"e5_cost_per_input_{tag}_ms_ci_hi",
            "statistic",
            ptr("ci_hi_ms"),
            "{:.1f}",
            ctx("stratified percentile-bootstrap interval, upper end"),
        ),
    )


EXPERIMENTS_E5 = (
    ExperimentSpec(
        "paper_e5_cost",
        (
            scalar(
                "e5_delta_wall_min",
                "value",
                "/delta_wall_per_session_s_min",
                "{:.2f}",
                lambda s: (
                    f"{_ov(s)} fixed recording cost per session, s: smallest of the three material medians"
                ),
            ),
            scalar(
                "e5_delta_wall_max",
                "value",
                "/delta_wall_per_session_s_max",
                "{:.2f}",
                lambda s: (
                    f"{_ov(s)} fixed recording cost per session, s: largest of the three material medians"
                ),
            ),
            *_per_input_claims("small", "small", "small (1 KiB)"),
            *_per_input_claims("large", "1mib", "1 MiB"),
            scalar(
                "e5_ci_level_pct",
                "value",
                "/per_input/large/ci_level_pct",
                "{:d}",
                lambda s: (
                    f"{_ov(s)} coverage of the per-input bootstrap intervals, percent"
                ),
            ),
            scalar(
                "e5_payload_small_kib",
                "value",
                "/per_input/small/payload_kib",
                "{:g}",
                lambda s: f"{_ov(s)} payload of one small synthetic input, KiB",
            ),
            scalar(
                "e5_payload_large_mib",
                "value",
                "/per_input/large/payload_mib",
                "{:g}",
                lambda s: f"{_ov(s)} payload of one large synthetic input, MiB",
            ),
            scalar(
                "e5_overhead_pct_min",
                "value",
                "/clew_wall_overhead_pct_min",
                "{:.1f}",
                lambda s: (
                    f"{_ov(s)} Clew wall overhead, percent: smallest of the three material medians"
                ),
            ),
            scalar(
                "e5_overhead_pct_max",
                "value",
                "/clew_wall_overhead_pct_max",
                "{:.1f}",
                lambda s: (
                    f"{_ov(s)} Clew wall overhead, percent: largest of the three material medians"
                ),
            ),
            scalar(
                "e5_clewoff_session_s_min",
                "value",
                "/clewoff_wall_per_session_s_min",
                "{:.2f}",
                lambda s: (
                    f"{_ov(s)} Clew-off wall per session, s: smallest of the three material medians"
                ),
            ),
            scalar(
                "e5_clewoff_session_s_max",
                "value",
                "/clewoff_wall_per_session_s_max",
                "{:.2f}",
                lambda s: (
                    f"{_ov(s)} Clew-off wall per session, s: largest of the three material medians"
                ),
            ),
            scalar(
                "e5_verify_per_claim_min",
                "value",
                "/verify/real_verify_strict_s_min",
                "{:.2f}",
                lambda s: (
                    f"{_vf(s)} clew verify --strict per claim, s (median of timed rounds): fastest of "
                    f"{s['verify']['real_claims']} claims in {s['verify']['real_projects']} probe and agent projects"
                ),
            ),
            scalar(
                "e5_verify_per_claim_max",
                "value",
                "/verify/real_verify_strict_s_max",
                "{:.2f}",
                lambda s: (
                    f"{_vf(s)} clew verify --strict per claim, s (median of timed rounds): slowest of "
                    f"{s['verify']['real_claims']} claims in {s['verify']['real_projects']} probe and agent projects"
                ),
            ),
            scalar(
                "e5_verify_slowest_s",
                "value",
                "/verify/slowest/strict_minus_floor_s",
                "{:.1f}",
                lambda s: (
                    f"{_vf(s)} slowest claim verification, s above the CLI floor (synthetic stress project)"
                ),
            ),
            scalar(
                "e5_verify_slowest_runs",
                "value",
                "/verify/slowest/slice_runs",
                "{:d}",
                lambda s: f"{_vf(s)} runs in the slice of the slowest-verifying claim",
            ),
            scalar(
                "e5_verify_slowest_files",
                "value",
                "/verify/slowest/slice_files",
                "{:d}",
                lambda s: f"{_vf(s)} files in the slice of the slowest-verifying claim",
            ),
            scalar(
                "e5_verify_matched_nodes_min",
                "value",
                "/verify/matched_slices/nodes_min",
                "{:d}",
                lambda s: (
                    f"{_vf(s)} synthetic slices of similar size (slice nodes within "
                    f"{100 * s['verify']['matched_slices']['nodes_tol']:g} percent of the slowest claim's): fewest nodes"
                ),
            ),
            scalar(
                "e5_verify_matched_nodes_max",
                "value",
                "/verify/matched_slices/nodes_max",
                "{:d}",
                lambda s: (
                    f"{_vf(s)} synthetic slices of similar size (slice nodes within "
                    f"{100 * s['verify']['matched_slices']['nodes_tol']:g} percent of the slowest claim's): most nodes"
                ),
            ),
            scalar(
                "e5_verify_matched_fastest_runs",
                "value",
                "/verify/matched_slices/fastest/slice_runs",
                "{:d}",
                lambda s: (
                    f"{_vf(s)} runs in the slice of the fastest-verifying of the "
                    f"{s['verify']['matched_slices']['n_claims']} similar-size synthetic slices"
                ),
            ),
            scalar(
                "e5_verify_matched_ratio",
                "value",
                "/verify/matched_slices/slowest_over_fastest",
                "{:.0f}",
                lambda s: (
                    f"{_vf(s)} verification time above the CLI floor, slowest / fastest of the "
                    f"{s['verify']['matched_slices']['n_claims']} similar-size synthetic slices (fold)"
                ),
            ),
            scalar(
                "e5_n_repeats",
                "value",
                "/repeats_per_condition",
                "{:d}",
                lambda s: (
                    f"{_ov(s)} timed repeats per workload with recording on and with it off "
                    "(warm-ups excluded)"
                ),
            ),
            scalar(
                "e5_target_overhead_pct",
                "value",
                "/target_overhead_wall_max_pct",
                "{:g}",
                "[study plan, PROPOSED, not met] E5 target: Clew wall overhead at most this percent",
            ),
            scalar(
                "e5_clew_version_overhead",
                "value",
                "/provenance/clew_version_overhead",
                "{}",
                "[dev] scitex-clew version inside the container of the E5 overhead run",
            ),
            scalar(
                "e5_clew_version_verify",
                "value",
                "/provenance/clew_version_verify",
                "{}",
                "[dev] scitex-clew version inside the container of the E5 verify run",
            ),
        ),
        producer="scripts/paper/summarise_e5_cost.py",
    ),
)

# EOF
