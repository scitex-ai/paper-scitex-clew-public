#!/usr/bin/env python3
"""Step 1: mean classification accuracy over subjects -> metrics.json."""

from pathlib import Path

import scitex_clew as clew
import scitex_io as sio
import scitex_session as sss

# The study root, found by its project marker (clew's own rule), not by
# counting directory levels from this file.
ROOT = Path(clew.project_root_info(start=Path(__file__).parent)["project_root"])


@sss.session
def main(CONFIG=sss.INJECTED):
    scores = sio.load(str(ROOT / "data" / "scores.csv"))
    metrics = {
        "accuracy": {
            "mean": round(float(scores["accuracy"].mean()), 4),
            "sd": round(float(scores["accuracy"].std(ddof=1)), 4),
        },
        "n": len(scores),
    }
    sio.save(metrics, "./metrics.json")
    report = (
        f"Accuracy over {metrics['n']} subjects: "
        f"mean {metrics['accuracy']['mean']:.3f}, "
        f"SD {metrics['accuracy']['sd']:.3f}\n"
    )
    sio.save(report, "./report.txt")
    return 0


if __name__ == "__main__":
    main()
