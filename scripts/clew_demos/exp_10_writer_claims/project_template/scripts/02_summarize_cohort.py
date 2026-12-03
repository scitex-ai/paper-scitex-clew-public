#!/usr/bin/env python3
"""Step 2: cohort size and mean age -> cohort.json."""

from pathlib import Path

import scitex_clew as clew
import scitex_io as sio
import scitex_session as sss

# The study root, found by its project marker (clew's own rule), not by
# counting directory levels from this file.
ROOT = Path(clew.project_root_info(start=Path(__file__).parent)["project_root"])


@sss.session
def main(CONFIG=sss.INJECTED):
    cohort = sio.load(str(ROOT / "data" / "cohort.csv"))
    summary = {
        "n_subjects": len(cohort),
        "age_mean": round(float(cohort["age"].mean()), 1),
    }
    sio.save(summary, "./cohort.json")
    return 0


if __name__ == "__main__":
    main()
