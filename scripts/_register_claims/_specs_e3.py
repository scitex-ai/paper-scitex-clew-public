"""E3 claims (is the Clew trace faithful under planted faults?), DEVELOPMENT values.

Minted from ``data/paper_e3_faults/summary.json``, written by
``scripts/paper/summarise_e3_claims.py`` from the archived clew 0.34.0 run
(``CONFIG.DEV_RUNS.E3_FAULTS``; docs/dev-runs/2026-11-19-e3-rerun-clew034.md).
``e3_reached_correct`` is the paper's running example for ``clew slice``. It is
the one E3 claim minted from the per-class table ``e3_claim_states.csv`` (the
same producer run's other output) WITH a row/column locator, so ``clew verify``
re-reads both numbers from the "all fault classes" row instead of searching
the file for them. Its spec is the second entry, ``paper_e3_faults_states``.
"""

import os

from ._spec_helpers import load_keyed_csv, ratio, scalar
from ._spec_types import ClaimSpec, ExperimentSpec

_DEV = "[dev, clew 0.34.0, E3 planted faults, seed 20261118]"

#: The producer's row label for the pooled classes (summarise_e3_claims.ALL_FAULTS).
ALL_FAULTS_ROW = {"group": "all fault classes"}
#: Where the two numbers of e3_reached_correct live in e3_claim_states.csv.
REACHED_CORRECT_KEYS = {
    "correct": {"row": ALL_FAULTS_ROW, "column": "correct_excl_value_unchanged"},
    "judged": {"row": ALL_FAULTS_ROW, "column": "judged_excl_value_unchanged"},
}


def states_csv_path(ctx):
    """The producer's per-class table, beside its summary.json."""
    return os.path.join(ctx.data_dir, "paper_e3_faults", "e3_claim_states.csv")


#: ``{row["group"]: row}`` through the registrar's one CSV reader
#: (_spec_helpers.read_csv_rows).
load_states_csv = load_keyed_csv("group")


def reached_correct_value(table):
    """The located value of e3_reached_correct: both numbers and the display
    template (writer renders ``{correct}/{judged}``)."""
    row = table[ALL_FAULTS_ROW["group"]]
    return {
        "correct": int(row[REACHED_CORRECT_KEYS["correct"]["column"]]),
        "judged": int(row[REACHED_CORRECT_KEYS["judged"]["column"]]),
        "template": "{correct}/{judged}",
    }


def _n_of(k, n):
    return ("ratio", f"/{k}", f"/{n}")


def _int(k):
    return ("scalar", f"/{k}", "{:d}")


def _copy_detect(fault):
    return ("ratio", f"/copy_level/{fault}/detected", f"/copy_level/{fault}/planted")


def _claim(cid, located, context, claim_type="value"):
    """A located E3 claim: a scalar at one pointer or an n/N at two."""
    kind, first, second = located
    if kind == "ratio":
        return ratio(cid, first, second, f"{_DEV} {context}")
    return scalar(cid, claim_type, first, second, f"{_DEV} {context}")


EXPERIMENTS_E3 = (
    ExperimentSpec(
        "paper_e3_faults",
        (
            _claim(
                "e3_wrong_supported",
                _int("n_wrong_supported"),
                "reached registered claims wrongly reported supported",
            ),
            _claim(
                "e3_value_unchanged",
                _int("n_value_unchanged"),
                "reached claims whose value the wrong_binding plant left unchanged "
                "(reported supported, counted outside the rate)",
            ),
            _claim(
                "e3_controls_unchanged",
                _n_of("controls_unchanged", "controls_claims"),
                "registered claims of control copies whose state equals the "
                "untouched project's / all control-copy claims",
            ),
            _claim(
                "e3_unreached_unchanged",
                _n_of("unreached_unchanged", "unreached_claims"),
                "registered claims in fault copies that no plant reaches whose "
                "state is unchanged / all such claims",
            ),
            _claim(
                "e3_n_fault_copies",
                _int("n_fault_copies"),
                "scored project copies with a planted fault",
            ),
            _claim(
                "e3_n_control_copies",
                _int("n_control_copies"),
                "scored control copies (no plant)",
            ),
            _claim("e3_n_projects", _int("n_projects_scored"), "projects scored in E3"),
            _claim(
                "e3_n_excluded",
                _int("n_projects_excluded"),
                "projects excluded (untouched project fails both verify verdicts)",
            ),
            _claim("e3_n_classes", _int("n_fault_classes"), "planted fault classes"),
            _claim(
                "e3_copy_detect_wrong_binding",
                _copy_detect("wrong_binding"),
                "copy level: wrong_binding copies detected (non-zero verify exit) / "
                "copies planted and scored",
            ),
            _claim(
                "e3_copy_detect_value_transcription",
                _copy_detect("value_transcription"),
                "copy level: value_transcription copies detected / planted and scored",
            ),
            _claim(
                "e3_copy_detect_capture_loss",
                _copy_detect("capture_loss"),
                "copy level: capture_loss copies detected / planted and scored",
            ),
            _claim(
                "e3_copy_false_alarms",
                _n_of("copy_false_alarms", "copy_controls"),
                "copy level: control copies with a non-zero verify exit (false "
                "alarms) / control copies",
            ),
            _claim("e3_seed", _int("seed"), "random seed of the fault planting"),
        ),
        producer="scripts/paper/summarise_e3_claims.py",
    ),
    ExperimentSpec(
        "paper_e3_faults_states",
        (
            # writer type "value": only value claims render a dict through
            # its ``template``; a "statistic" dict renders as the dict repr.
            ClaimSpec(
                "e3_reached_correct",
                "value",
                reached_correct_value,
                f"{_DEV} registered claims reached by a planted fault and reported "
                "in the correct state / claims judged (excluding claims whose value "
                "the plant left unchanged), over all fault classes",
                source_keys=REACHED_CORRECT_KEYS,
            ),
        ),
        label="paper_e3_faults",
        path_of=states_csv_path,
        producer="scripts/paper/summarise_e3_claims.py",
        load=load_states_csv,
    ),
)

# EOF
