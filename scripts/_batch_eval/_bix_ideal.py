"""Interim BixBench re-score against the oracle's ``ideal`` field.

Runs under the scitex-dataset venv (host, operator side). scitex-dataset
0.11.0's ``_expected_value`` prefers the bixbench payload's ``answer`` key,
which at the pinned revision is a boolean flag, not the reference, so every
bixbench task scores ``wrong`` against ``False``. Until that is fixed in the
package, this applies the package's OWN comparators to ``ideal``:

* ``ideal`` of the form ``(lo,hi)`` -> numeric, correct iff lo <= x <= hi
* ``ideal`` numeric                -> ``is_close_sigfig`` (the package policy)
* otherwise                        -> ``score_string`` (case/whitespace)

    python _bix_ideal.py ANSWERS_JSONL SUBMISSION_JSON OUT_JSON
"""

import json
import re
import sys

from scitex_dataset.ai_for_science._score import _to_float, score_string
from scitex_dataset.ai_for_science._sigfig import is_close_sigfig

RANGE = re.compile(r"^\(\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)\s*\)$")


def verdict(ideal, sub):
    if sub is None:
        return "no_submission"
    s = str(ideal).strip()
    m = RANGE.match(s)
    if m:
        x = _to_float(sub)
        if x is None:
            return "wrong"
        return "correct" if float(m[1]) <= x <= float(m[2]) else "wrong"
    ref = _to_float(s)
    if ref is not None and _to_float(sub) is not None:
        return "correct" if is_close_sigfig(_to_float(sub), ref) else "wrong"
    return "correct" if score_string(s, sub) else "wrong"


def main(answers, submission, out):
    oracle = {}
    with open(answers) as fh:
        for line in fh:
            r = json.loads(line)  # stx-allow: STX-IO006
            oracle[r["task_id"]] = r["answer"]
    with open(submission) as fh:
        subs = json.load(fh)  # stx-allow: STX-IO006
    rows = []
    for r in subs:
        ideal = (oracle.get(r["task_id"]) or {}).get("ideal")
        kind = "range" if RANGE.match(str(ideal).strip()) else "scalar"
        rows.append(
            {
                "task_id": r["task_id"],
                "verdict": verdict(ideal, r.get("answer")),
                "ideal_kind": kind,
            }
        )
    with open(out, "w") as fh:
        json.dump(rows, fh, indent=1)  # stx-allow: STX-IO006


if __name__ == "__main__":
    main(*sys.argv[1:4])
