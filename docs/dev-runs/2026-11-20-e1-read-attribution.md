# E1 read attribution follow-up

This is a diagnostic rescore of two archived development replays. It uses
their recorded counts and syscall order. The original measurement files
and the general E1 scoring rule are preserved.

| Archived replay | Original TP / FN / FP | Original recall | Diagnostic TP / FN / FP | Diagnostic recall |
| --- | --- | --- | --- | --- |
| `p2d-A3-p2-r1-fixed` | 17 / 5 / 0 | 17/22 | 17 / 0 / 0 | 17/17 |
| `inputtree2-A3-p3-r1` | 7 / 2 / 0 | 7/9 | 7 / 0 / 0 | 7/7 |

The diagnostic column excludes the reads discussed below. Precision is
1.00 in both columns.

## F15. Verification reads in the composing session

The four module paths and the prior script were all missed inputs of
`02_compose_answers.py`. That script reads the metrics and writes the
answers, then calls Clew verification. It has no direct import or load of
the five paths. The trace for that step shows the paths being opened
repeatedly after the answers write, in the portion consistent with the
verification calls. The prior producer recorded the four modules as
inputs and its own program as the script.

The sequence supports a verification attribution for these five reads.
The archived strace records syscalls and does not record Python call
stacks, so this remains an inference. The table shows the sensitivity
of the replay score to that attribution.

## F16. Comparing an existing file before saving a CSV

The two missed inputs were the same CSV paths that the analysis had
already written in its earlier step. In subsequent invocations the
analysis passed those paths to `stx.io.save`. The archived trace shows
read-only opens of the existing CSVs before overwrite.

A separate synthetic probe ran the recorded `scitex-io` 0.6.2 CSV saver
inside the pinned solver image. A Python audit hook observed an existing
target opened for reading and then for writing, both from the saver call.
The saver uses the old contents to decide whether it needs to write.
The diagnostic column treats those target checks as save operations.

Future general scoring needs a way to distinguish tool-internal reads
from application reads. Excluding all reads of a path that is also an
output would remove legitimate dependencies in read-modify-write code.
