#!/usr/bin/env python3
"""No-harm check and manipulation check from the batch-2 capsule runs.

DEVELOPMENT material (docs/dev-runs/2026-11-18-capsule-batch2.md): 4 projects
x {A0 plain, A3 full SciTeX} x 3 repeats. Values are REPORTED, not
interpreted: no effect estimate, no inferential statistics.

Inputs (read with stx.io.load so they are recorded with hashes), all under
CONFIG.DEV_RUNS.BATCH2_RUNS/<arm>-p<k>-r<j>/:

- ``evaluation/summary.json``: the operator-side evaluation that
  ``scripts/_batch_eval`` wrote per run (answer score against the oracle,
  manipulation-check summary from ``scripts/_runner/_check.py``).
- ``env_probe_pre.json``: package versions inside the image.
- ``transcript.jsonl``: first event names the served solver model.

Instrument code called, not re-implemented:

- ``scripts._batch_eval._aggregate.metrics``: flattens one evaluation summary
  into ``correct`` / ``n_q`` (answer accuracy) and the manipulation fields.
  It is the function that printed the dev-run doc's tables.
- ``scripts._batch_eval._facts._jsonl``: the evaluator's transcript reader,
  registered as stx.io's ``.jsonl`` loader for this script.

New in this script (documented, not in the instrument): the composite
"manipulation took" predicate. ``_runner/_check.py`` reports the components
but no single verdict; the dev-run doc defines it in words ("research code was
written as scripts/*.py, at least one @session script succeeded, stx.io was
used, and every recorded session has clew_capture_states = {active: ...}").
``manipulation_took`` encodes exactly those four conditions.

Outputs (committed): data/paper_noharm/summary.json and
data/paper_noharm/noharm_per_project.csv (one row per run).
"""

import os
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd
import scitex as stx

# Repo-root anchor. NEVER count parent directories (scripts/_shared/_paths.py).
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

from scripts._batch_eval._aggregate import metrics
from scripts._batch_eval._facts import _jsonl

EVIDENCE_NAME = "paper_noharm"
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", EVIDENCE_NAME)

ARMS = ("A0", "A3")
VERSION_PACKAGES = ("scitex", "scitex-clew", "scitex-session", "scitex-io")


def manipulation_took(m: dict) -> bool:
    """The dev-run doc's manipulation-check verdict over one run's metrics.

    All four must hold: research code under scripts/, >= 1 successful
    @session run, stx.io used, and every recorded clew run had its audit
    hook active (non-empty capture states, all "active").
    """
    states = m.get("capture_states") or {}
    return bool(
        m.get("research_code_as_scripts")
        and (m.get("sessions_ok") or 0) >= 1
        and m.get("uses_stx_io")
        and states
        and set(states) == {"active"}
    )


def parse_cell(cell: str) -> tuple[str, str, int]:
    """'A3-p4-r1' -> ('A3', 'p4', 1)."""
    arm, proj, rep = cell.split("-")
    if not (proj.startswith("p") and rep.startswith("r")):
        raise ValueError(f"unexpected run dir name {cell!r}")
    return arm, proj, int(rep[1:])


def one_value(values: dict, what: str):
    """The single value shared by every run, or raise (no silent pick)."""
    distinct = set(values.values())
    if len(distinct) != 1:
        raise ValueError(f"{what} differs across runs: {values}")
    return distinct.pop()


def per_arm_project(rows: list[dict]) -> dict:
    """{arm: {project: {correct, n_q, n_runs}}} summed over repeats."""
    out: dict = defaultdict(
        lambda: defaultdict(lambda: dict(correct=0, n_q=0, n_runs=0))
    )
    for r in rows:
        cell = out[r["arm"]][r["project"]]
        cell["correct"] += r["correct"]
        cell["n_q"] += r["n_questions"]
        cell["n_runs"] += 1
    return {a: dict(p) for a, p in out.items()}


def projects_differing(table: dict, a: str = "A0", b: str = "A3") -> list[str]:
    """Projects whose summed correct answers differ between two arms."""
    projs = sorted(set(table[a]) | set(table[b]))
    return [p for p in projs if table[a][p]["correct"] != table[b][p]["correct"]]


@stx.session
def main(
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    # @stx.session keys each config/<NAME>.yaml under NAME, and DEV_RUNS.yaml
    # itself has a top-level DEV_RUNS key, hence the double level.
    batch = Path(str(CONFIG.DEV_RUNS.DEV_RUNS.BATCH2_RUNS))
    stx.io.register_loader(".jsonl", lambda p, **_: _jsonl(Path(p)))

    run_dirs = sorted(
        d for d in batch.iterdir() if d.is_dir() and d.name.split("-")[0] in ARMS
    )
    rows, models, versions = [], {}, {}
    for d in run_dirs:
        ev = stx.io.load(str(d / "evaluation" / "summary.json"))
        m = metrics(ev)
        arm, proj, rep = parse_cell(m["cell"])
        if (arm, proj) != (m["arm"], m["proj"]) or m["cell"] != d.name:
            raise ValueError(f"{d}: cell {m['cell']} does not match its directory")
        if not m["n_q"]:
            raise ValueError(f"{d}: no scored questions")
        # metrics() maps only part of the manipulation summary; the static
        # fields (scripts/ layout, stx.io use) are read from the same record.
        man = ev.get("manipulation") or {}
        check = {
            "research_code_as_scripts": bool(man.get("research_code_as_scripts")),
            "sessions_ok": m["sessions_ok"] or 0,
            "uses_stx_io": bool(man.get("uses_stx_io")),
            "capture_states": m["capture_states"] or {},
        }
        probe = stx.io.load(str(d / "env_probe_pre.json"))
        versions[d.name] = tuple(probe["packages"][k] for k in VERSION_PACKAGES)
        transcript = stx.io.load(str(d / "transcript.jsonl"))
        models[d.name] = next(e["model"] for e in transcript if e.get("model"))
        rows.append(
            {
                "arm": arm,
                "project": proj,
                "repeat": rep,
                "correct": m["correct"],
                "n_questions": m["n_q"],
                "scorer": (ev.get("score") or {}).get("scorer"),
                "research_code_as_scripts": check["research_code_as_scripts"],
                "n_successful_session_runs": check["sessions_ok"],
                "uses_stx_io": check["uses_stx_io"],
                "clew_capture_states": ";".join(
                    f"{k}:{v}" for k, v in sorted(check["capture_states"].items())
                ),
                "claims_registered": m["claims"],
                "verify_strict_exit": m["verify_exit"],
                "manipulation_took": manipulation_took(check),
            }
        )

    df = pd.DataFrame(rows).sort_values(["arm", "project", "repeat"])
    table = per_arm_project(rows)
    reps = {f"{r['arm']}-{r['project']}": 0 for r in rows}
    for r in rows:
        reps[f"{r['arm']}-{r['project']}"] += 1
    n_repeats = one_value(reps, "repeats per (arm, project)")
    projects = sorted({r["project"] for r in rows})
    differing = projects_differing(table)

    arm_tot = {
        a: {
            "correct": int(df.loc[df.arm == a, "correct"].sum()),
            "n_questions": int(df.loc[df.arm == a, "n_questions"].sum()),
            "n_runs": int((df.arm == a).sum()),
            "manip_took": int(df.loc[df.arm == a, "manipulation_took"].sum()),
        }
        for a in ARMS
    }
    one_value({a: t["n_questions"] for a, t in arm_tot.items()}, "questions per arm")
    one_value({a: t["n_runs"] for a, t in arm_tot.items()}, "runs per arm")
    ver = dict(zip(VERSION_PACKAGES, one_value(versions, "image package versions")))

    summary = {
        "experiment": EVIDENCE_NAME,
        "status": "development material (batch-2 capsule runs, n = 3 per cell); reported, not interpreted",
        "acc_a0": f"{arm_tot['A0']['correct']}/{arm_tot['A0']['n_questions']}",
        "acc_a3": f"{arm_tot['A3']['correct']}/{arm_tot['A3']['n_questions']}",
        "manip_check_a0": f"{arm_tot['A0']['manip_took']}/{arm_tot['A0']['n_runs']}",
        "manip_check_a3": f"{arm_tot['A3']['manip_took']}/{arm_tot['A3']['n_runs']}",
        "n_projects": len(projects),
        "n_repeats": n_repeats,
        "n_runs_per_arm": arm_tot["A0"]["n_runs"],
        "n_questions_per_arm": arm_tot["A0"]["n_questions"],
        "n_projects_differing": len(differing),
        "projects_differing": differing,
        "per_arm": arm_tot,
        "per_arm_project": table,
        "solver_model": one_value(models, "solver model"),
        "run_image_versions": ver,
        "provenance": {
            "run_dir": str(batch),
            "config_key": "CONFIG.DEV_RUNS.DEV_RUNS.BATCH2_RUNS (config/DEV_RUNS.yaml)",
            "dev_run_doc": "docs/dev-runs/2026-11-18-capsule-batch2.md",
            "instrument": [
                "scripts._batch_eval._aggregate.metrics",
                "scripts._batch_eval._facts._jsonl",
            ],
            "manipulation_predicate": "scripts/paper/summarise_noharm.py:manipulation_took",
            "producer_versions": {
                "scitex": stx.__version__,
                "scitex_clew": __import__("scitex_clew").__version__,
                "scitex_session": __import__("scitex_session").__version__,
            },
        },
    }
    stx.io.save(df, os.path.join(OUTPUT_DIR, "noharm_per_project.csv"), index=False)
    stx.io.save(summary, os.path.join(OUTPUT_DIR, "summary.json"))
    logger.info(
        f"no-harm A0 {summary['acc_a0']} vs A3 {summary['acc_a3']}; "
        f"differing projects {differing}; manipulation A3 {summary['manip_check_a3']}, "
        f"A0 {summary['manip_check_a0']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
