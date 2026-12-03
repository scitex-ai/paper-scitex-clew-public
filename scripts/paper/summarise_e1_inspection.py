#!/usr/bin/env python3
"""E1 misses inspected in detail -- the count behind the read-attribution sentence.

The Results say that in the replays whose missed files were inspected in
detail, the missed files had been read by the SciTeX tools themselves. That
inspection is ``docs/dev-runs/2026-11-20-e1-read-attribution.md``; the replays
it inspected are archived pilot replays (``docs/dev-runs/2026-11-19-live-pilot-2.md``),
named in ``CONFIG.DEV_RUNS.DEV_RUNS.E1_INSPECTED``. They are pilot material,
not part of the E1 batch scored by ``summarise_e1_e2_slices.py``.

Inputs (DEVELOPMENT material, read with ``stx.io.load`` so they are recorded
with their hashes):

* ``<replay>/evaluation/e1.json`` of every inspected replay: the E1 instrument's
  own score (``tp`` / ``fn`` / ``fp`` against the strace truth);
* the inspection document (``CONFIG.DEV_RUNS.DEV_RUNS.E1_INSPECTION_DOC``).

Checks (no silent pick): every inspected replay is named in the inspection
document, and every one has at least one missed file (otherwise it is not an
inspection of misses).

Output (committed): ``data/paper_e1_inspection/summary.json`` -- the number of
inspected replays, the number of missed files they hold, and each replay's
counts.

Run (from the repo root, private store):

    SCITEX_STORE_DSN=... <pinned python> scripts/paper/summarise_e1_inspection.py
"""

from __future__ import annotations

import sys
from pathlib import Path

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

PROJECT_ROOT = project_root(__file__)
EVIDENCE_NAME = "paper_e1_inspection"
OUTPUT_DIR = PROJECT_ROOT / "data" / EVIDENCE_NAME
E1_SCORE = Path("evaluation") / "e1.json"
COUNTS = ("tp", "fn", "fp")


def replay_counts(score: dict, name: str) -> dict:
    """The instrument's counts for one inspected replay; it must hold a miss."""
    counts = {k: int(score[k]) for k in COUNTS}
    if counts["fn"] < 1:
        raise ValueError(f"{name}: no missed file (fn = 0), so nothing was inspected")
    return counts


def summarise(per_replay: dict[str, dict], doc_text: str) -> dict:
    """Totals over the inspected replays, each of which the document names."""
    if not per_replay:
        raise ValueError("no inspected replay configured (E1_INSPECTED is empty)")
    unnamed = sorted(n for n in per_replay if n not in doc_text)
    if unnamed:
        raise ValueError(f"replays not named in the inspection document: {unnamed}")
    return {
        "n_replays": len(per_replay),
        "n_missed": sum(c["fn"] for c in per_replay.values()),
        "per_replay": per_replay,
    }


@stx.session
def main(
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    """Count the inspected E1 replays and their missed files."""
    dev = CONFIG.DEV_RUNS.DEV_RUNS
    replays = [Path(str(p)) for p in dev.E1_INSPECTED]
    doc_path = PROJECT_ROOT / str(dev.E1_INSPECTION_DOC)
    doc = stx.io.load(str(doc_path))
    doc_text = doc if isinstance(doc, str) else "\n".join(map(str, doc))
    per_replay = {
        d.name: replay_counts(stx.io.load(str(d / E1_SCORE)), d.name) for d in replays
    }
    summary = {
        "experiment": EVIDENCE_NAME,
        "material": "development (archived pilot replays)",
        **summarise(per_replay, doc_text),
        "provenance": {
            "replay_dirs": [str(d) for d in replays],
            "score_file": str(E1_SCORE),
            "inspection_doc": str(dev.E1_INSPECTION_DOC),
            "config_key": "CONFIG.DEV_RUNS.DEV_RUNS.E1_INSPECTED (config/DEV_RUNS.yaml)",
            "producer_versions": {
                "scitex": stx.__version__,
                "scitex_clew": getattr(__import__("scitex_clew"), "__version__", None),
            },
        },
    }
    stx.io.save(summary, str(OUTPUT_DIR / "summary.json"))
    logger.info(
        f"E1 inspection: {summary['n_replays']} replays, {summary['n_missed']} missed files"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
