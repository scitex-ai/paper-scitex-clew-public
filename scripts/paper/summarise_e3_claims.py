#!/usr/bin/env python3
"""E3 evidence for the manuscript: is the Clew trace faithful under planted faults?

DEVELOPMENT values. Reads the archived E3 run named by
``CONFIG.DEV_RUNS.E3_FAULTS`` (clew 0.34.0, documented in
``docs/dev-runs/2026-11-19-e3-rerun-clew034.md``) and writes

* ``data/paper_e3_faults/e3_claim_states.csv``: one row per fault class, one
  for all fault classes, one for the control copies and one for the other
  (unreached) claims in fault copies;
* ``data/paper_e3_faults/summary.json``: the flat values the claims
  ``e3_*`` are minted from, plus provenance.

Nothing is re-run. The inputs are exactly the two files the instrument
(``python -m scripts._fault_eval``) wrote into the run directory:

* ``claims_summary.json`` (``claims``): every per-registered-claim row. The
  per-claim numbers are produced by the instrument's own table code
  (``_claims.fault_table`` / ``_verdict_row`` / ``untouched_table``) on those
  rows, and the regenerated tables must equal the archived ones verbatim.
* ``summary.json`` (``table``): the copy-level table, which ``_score.table``
  rendered from the per-project ``project.json`` files. It is read as the
  instrument printed it, so the session does not open the 25 project files.

This script is the paper's running example for ``clew slice``: keep it one
small session with these two inputs and two outputs.
"""

import os
import re
import sys
from pathlib import Path

import pandas as pd
import scitex as stx

# Repo-root anchor (never count parents; see scripts/_shared/_paths.py).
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

from _shared._paths import project_root

PROJECT_ROOT = str(project_root(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scripts._fault_eval._claims import (
    VERDICTS,
    _verdict_row,
    fault_table,
    untouched_table,
)
from scripts._fault_eval._faults import FAULTS

EVIDENCE_DIR = os.path.join(PROJECT_ROOT, "data", "paper_e3_faults")
ALL_FAULTS = "all fault classes"
CONTROLS_LABEL = "controls"
UNREACHED_LABEL = "other claims in fault copies"


# ---------------------------------------------------------------- parsing
def _cells(md_row):
    """The cells of one markdown table row, stripped."""
    return [c.strip() for c in md_row.strip().strip("|").split("|")]


def _frac(cell):
    """``"25/34 = 0.74"`` (or ``"false alarms 0/46 = 0.00"``) -> (25, 34).
    The instrument's ``_pct`` writes ``"n/a"`` for an empty group: (0, 0)."""
    if cell.strip() == "n/a":
        return 0, 0
    m = re.search(r"(\d+)/(\d+)", cell)
    if not m:
        raise ValueError(f"no k/n in table cell {cell!r}")
    return int(m.group(1)), int(m.group(2))


def _counts(cell):
    """``"OK×4, VALUE_MISMATCH×22"`` -> {"OK": 4, "VALUE_MISMATCH": 22}."""
    out = {}
    for part in filter(None, (p.strip() for p in cell.split(","))):
        name, n = part.rsplit("×", 1)
        out[name] = int(n)
    return out


def parse_verdict_row(md_row):
    """One ``_claims._verdict_row`` line -> the per-claim counts it shows."""
    c = _cells(md_row)
    verdicts = dict(zip(VERDICTS, map(int, c[3 : 3 + len(VERDICTS)])))
    correct, judged = _frac(c[3 + len(VERDICTS)])
    return {
        "copies": int(c[1]),
        "claims": int(c[2]),
        "correct_contract": verdicts[VERDICTS[0]],
        "correct_not_checkable": verdicts[VERDICTS[1]],
        "other_state": verdicts[VERDICTS[2]],
        "value_unchanged": verdicts[VERDICTS[3]],
        "wrong_supported": verdicts[VERDICTS[4]],
        "correct": correct,
        "judged": judged,
        "reported_outcomes": _counts(c[4 + len(VERDICTS)]),
    }


def parse_untouched(md_table):
    """``_claims.untouched_table`` -> {controls|unreached: counts}."""
    rows = [r for r in md_table.splitlines() if r.startswith("|")][2:]
    out = {}
    for key, row in zip((CONTROLS_LABEL, UNREACHED_LABEL), rows):
        c = _cells(row)
        unchanged, n = _frac(c[3])
        out[key] = {
            "copies": int(c[1]),
            "claims": int(c[2]),
            "state_unchanged": unchanged,
            "state_changed": int(c[4]),
        }
        assert n == out[key]["claims"], row
    return out


def parse_copy_level(table_md):
    """The copy-level class table that ``_score.table`` wrote into the run's
    ``summary.json``: planted (scored) and detected copies per class, false
    alarms on the controls, projects scored / excluded and the seed(s)."""
    head = re.search(
        r"projects: (\d+) scored, (\d+) excluded; seed\(s\) \[([^\]]*)\]", table_md
    )
    if not head:
        raise ValueError("archived summary.json has no 'projects: ... seed(s)' line")
    seeds = [int(s) for s in head.group(3).split(",") if s.strip()]
    copy = {}
    for line in table_md.splitlines():
        c = _cells(line) if line.startswith("|") else []
        if c and c[0] in FAULTS:
            planted = int(c[2])
            detected, n = _frac(c[4]) if planted else (0, 0)
            assert n == planted, line
            copy[c[0]] = {"planted": planted, "detected": detected}
        elif c and c[0].startswith("**controls**"):
            fa, n = _frac(c[4])
            copy[CONTROLS_LABEL] = {"planted": n, "false_alarms": fa}
    missing = set(FAULTS) - set(copy)
    if missing:
        raise ValueError(f"copy-level table lacks classes {sorted(missing)}")
    return {
        "n_projects_scored": int(head.group(1)),
        "n_projects_excluded": int(head.group(2)),
        "seeds": seeds,
        "copy": copy,
    }


# ---------------------------------------------------------------- tables
def claim_tables(rows, archived_md):
    """Per-claim counts per class, recomputed with the instrument's own table
    code, after checking it reproduces the archived tables verbatim."""
    regenerated = (fault_table(rows), untouched_table(rows))
    for tbl in regenerated:
        if tbl not in archived_md:
            raise AssertionError(
                "instrument table regenerated from claims_summary.json rows "
                "differs from the archived one:\n" + tbl
            )
    reached = [r for r in rows if r["fault"] in FAULTS and r["affected"]]
    per = {
        f: parse_verdict_row(_verdict_row(f, [r for r in reached if r["fault"] == f]))
        for f in FAULTS
    }
    per[ALL_FAULTS] = parse_verdict_row(_verdict_row(ALL_FAULTS, reached))
    return per, parse_untouched(regenerated[1])


def _outcomes_str(d):
    return "; ".join(f"{k}x{v}" for k, v in sorted(d.items()))


def tidy_rows(per, untouched, copy):
    """One CSV row per fault class, all classes, controls, unreached claims."""
    out = []
    for group in (*FAULTS, ALL_FAULTS):
        p = per[group]
        if group == ALL_FAULTS:
            planted = sum(copy[f]["planted"] for f in FAULTS)
            detected = sum(copy[f]["detected"] for f in FAULTS)
        else:
            planted, detected = copy[group]["planted"], copy[group]["detected"]
        out.append(
            {
                "group": group,
                "kind": "fault",
                "copies": p["copies"],
                "claims": p["claims"],
                "correct_contract": p["correct_contract"],
                "correct_not_checkable": p["correct_not_checkable"],
                "other_state": p["other_state"],
                "value_unchanged": p["value_unchanged"],
                "wrong_supported": p["wrong_supported"],
                "correct_excl_value_unchanged": p["correct"],
                "judged_excl_value_unchanged": p["judged"],
                "state_unchanged": "",
                "state_changed": "",
                "reported_outcomes": _outcomes_str(p["reported_outcomes"]),
                "copy_planted_scored": planted,
                "copy_detected": detected,
                "copy_false_alarms": "",
            }
        )
    for key, kind in ((CONTROLS_LABEL, "control"), (UNREACHED_LABEL, "unreached")):
        u = untouched[key]
        is_ctl = key == CONTROLS_LABEL
        out.append(
            {
                "group": key,
                "kind": kind,
                "copies": u["copies"],
                "claims": u["claims"],
                **{
                    k: ""
                    for k in (
                        "correct_contract",
                        "correct_not_checkable",
                        "other_state",
                        "value_unchanged",
                        "wrong_supported",
                        "correct_excl_value_unchanged",
                        "judged_excl_value_unchanged",
                    )
                },
                "state_unchanged": u["state_unchanged"],
                "state_changed": u["state_changed"],
                "reported_outcomes": "",
                "copy_planted_scored": copy[CONTROLS_LABEL]["planted"]
                if is_ctl
                else "",
                "copy_detected": "",
                "copy_false_alarms": copy[CONTROLS_LABEL]["false_alarms"]
                if is_ctl
                else "",
            }
        )
    return out


def build_summary(per, untouched, copy_level, n_claim_projects, run_dir, targets):
    """The flat values the e3_* claims are minted from."""
    a, ctl, unr = per[ALL_FAULTS], untouched[CONTROLS_LABEL], untouched[UNREACHED_LABEL]
    cp = copy_level["copy"]
    if n_claim_projects != copy_level["n_projects_scored"]:
        raise AssertionError(
            f"projects scored: claims_summary {n_claim_projects} != "
            f"summary {copy_level['n_projects_scored']}"
        )
    if cp[CONTROLS_LABEL]["planted"] != ctl["copies"]:
        raise AssertionError("control copies differ between copy and claim level")
    return {
        "material": "development (archived run, seen before any freeze)",
        "n_fault_classes": len(FAULTS),
        "n_fault_copies": a["copies"],
        "n_control_copies": ctl["copies"],
        "n_projects_scored": copy_level["n_projects_scored"],
        "n_projects_excluded": copy_level["n_projects_excluded"],
        "seed": copy_level["seeds"][0] if len(copy_level["seeds"]) == 1 else None,
        "seeds": copy_level["seeds"],
        "n_reached": a["claims"],
        "n_correct": a["correct"],
        "n_judged": a["judged"],
        "correct_frac": round(a["correct"] / a["judged"], 2),
        "n_value_unchanged": a["value_unchanged"],
        "n_wrong_supported": a["wrong_supported"],
        "n_not_checkable": a["correct_not_checkable"],
        "n_other_state": a["other_state"],
        "controls_unchanged": ctl["state_unchanged"],
        "controls_claims": ctl["claims"],
        "unreached_unchanged": unr["state_unchanged"],
        "unreached_claims": unr["claims"],
        "copy_level": {
            f: {"planted": cp[f]["planted"], "detected": cp[f]["detected"]}
            for f in FAULTS
        },
        "copy_false_alarms": cp[CONTROLS_LABEL]["false_alarms"],
        "copy_controls": cp[CONTROLS_LABEL]["planted"],
        "target_detection_pct": round(100 * float(targets["DETECTION_MIN"])),
        "target_false_alarm_pct": round(100 * float(targets["FALSE_ALARM_MAX"])),
        "provenance": {
            "run_dir": run_dir,
            "config_key": "CONFIG.DEV_RUNS.DEV_RUNS.E3_FAULTS",
            "dev_run_doc": "docs/dev-runs/2026-11-19-e3-rerun-clew034.md",
            "inputs": ["claims_summary.json", "summary.json"],
            "instrument": [
                "scripts._fault_eval._claims.fault_table",
                "scripts._fault_eval._claims.untouched_table",
                "scripts._fault_eval._claims._verdict_row",
                "scripts._fault_eval._score.table (archived output in summary.json)",
            ],
            "versions": _versions(),
        },
    }


def _versions():
    from importlib.metadata import PackageNotFoundError, version

    out = {}
    for pkg in ("scitex", "scitex-session", "scitex-clew", "scitex-io"):
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = None
    return out


@stx.session
def main(
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    """Summarise the archived E3 run into the manuscript evidence files."""
    # config/DEV_RUNS.yaml and TARGETS.yaml carry an outer wrapper key, so the
    # session loads them as CONFIG.<FILE>.<FILE>.<KEY>.
    run_dir = str(CONFIG.DEV_RUNS.DEV_RUNS.E3_FAULTS)
    claims = stx.io.load(os.path.join(run_dir, "claims_summary.json"))
    copies = stx.io.load(os.path.join(run_dir, "summary.json"))

    per, untouched = claim_tables(claims["rows"], claims["table_md"])
    copy_level = parse_copy_level(copies["table_md"])
    m = re.match(r"projects: (\d+) scored", claims["table_md"])
    summary = build_summary(
        per, untouched, copy_level, int(m.group(1)), run_dir, CONFIG.TARGETS.TARGETS.E3
    )

    stx.io.save(
        pd.DataFrame(tidy_rows(per, untouched, copy_level["copy"])),
        os.path.join(EVIDENCE_DIR, "e3_claim_states.csv"),
        index=False,
    )
    stx.io.save(summary, os.path.join(EVIDENCE_DIR, "summary.json"))
    logger.info(
        f"E3 reached claims correct {summary['n_correct']}/{summary['n_judged']}, "
        f"wrongly supported {summary['n_wrong_supported']}, controls unchanged "
        f"{summary['controls_unchanged']}/{summary['controls_claims']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
