# E3 re-scored per registered claim (2026-11-19): DEVELOPMENT

**Status: DEVELOPMENT material, not a result.** Nothing was re-run. This re-scores the kept
outputs of the clew 0.30.0 E3 run (`/scratch/ywatanabe/paper-scitex-clew-runs/e3-faults-clew030/`,
seed 20261118, 3 per class; see [`2026-11-19-rebuild-clew030.md`](2026-11-19-rebuild-clew030.md)
and the outcome split in [`2026-11-19-rebuild-clew031.md`](2026-11-19-rebuild-clew031.md)).
Synthetic probes and the replayed batch-2 A3 projects only; no post-T material.

## Framing

- **Registering claims is the authors' (and their agents') responsibility.** A number that is
  not connected to a source is acceptable; it is simply not supported by evidence.
- **The unit is a registered claim.** The question is whether the state Clew reports for each
  registered claim is correct, under each planted fault and under no fault. This replaces the
  copy-level verdict (one `clew verify` exit code per copy) of the earlier E3 docs.
- **Text that was never registered as a claim is out of scope.** Nothing here (and nothing
  live-paper shows) says anything about it: it may be supported; no graph connects it.

## Method (`python -m scripts._fault_eval claims <dir>`; code `scripts/_fault_eval/_claims.py`)

A claim's **reported state** is its per-claim outcome in the copy's kept
`clew verify --strict --json` (the outcome names a reason; it does not depend on severity, so
the two projects earlier scored on the default verify need no special mode here):

| state | per-claim outcome |
|---|---|
| supported | `OK` |
| not checkable | `VALUE_UNCHECKED` (24): registered, but the value has no locator and was not found at exactly one place in its source |
| no evidence graph | `NO_LINEAGE` (13) |
| not supported (reason) | any other outcome; its name is the reason |

Ground truth is the plant (`plan.json`), never Clew's report.

- **Claims the plant reaches**: the planted claim, or every claim whose level-1 slice holds the
  planted file or runs the planted script. Each must not be reported `supported`, and is judged:
  - **correct: not supported, contract reason**: the outcome is the class's contract code. Per
    claim, a hand-edited file that is the claim's *own* source is `HASH_MISMATCH`; seen from a
    claim whose source is downstream of it, the same edit is `STALE_LINEAGE`;
  - **correct: not checkable (24, no locator)**: a value fault on a claim registered without a
    locator. Clew correctly says the value cannot be checked. This is its own category, not a miss;
  - **value unchanged by the plant**: wrong_binding whose twin left the claimed value equal
    (the located value compared equal, or a text value, which the number-only twin cannot
    change). Nothing the claim states became false, so `supported` is not wrong. Counted on its
    own and left out of the rate;
  - **wrong: reported supported**: `OK` otherwise (a miss);
  - **other state**: any other outcome.
- **Claims no plant reaches** (the other claims of a fault copy, every claim of a control copy)
  must keep the state they had in the untouched project.
- **No fault**: the state of every registered claim in each untouched project.
- Copies whose plant failed or was refused were never scored and stay out, as before (3
  wrong_binding plant failures, 3 value_transcription and 2 transcription_text refusals; see the
  earlier docs). The 3 excluded projects have no fault copies; their untouched claims are listed.

## Results

Produced by `python -m scripts._fault_eval claims /scratch/ywatanabe/paper-scitex-clew-runs/e3-faults-clew030`
(also written to `claims_summary.json` there, with every per-claim row), verbatim:

projects: 22 scored, 3 excluded (baseline only); registered-claim rows: 1063

No fault — untouched projects, state of every registered claim (`clew verify --strict`):

| untouched projects | projects | registered claims | supported | not checkable | no evidence graph | not supported (reason) |
|---|---|---|---|---|---|---|
| scored in E3 | 22 | 63 | 59 | 4 | 0 | 0 |
| excluded from E3 | 3 | 13 | 0 | 0 | 0 | EXTERNAL_MISSING×1, SOURCE_MISSING×12 |

Registered claims reached by the planted fault:

| class | copies | registered claims reached by the plant | correct: not supported, contract reason | correct: not checkable (24, no locator) | other state | value unchanged by the plant | wrong: reported supported | correct state (excl. value unchanged) | reported outcomes |
|---|---|---|---|---|---|---|---|---|---|
| altered_input | 45 | 162 | 162 | 0 | 0 | 0 | 0 | 162/162 = 1.00 | STALE_LINEAGE×162 |
| stale_output | 25 | 66 | 66 | 0 | 0 | 0 | 0 | 66/66 = 1.00 | HASH_MISMATCH×63, STALE_LINEAGE×3 |
| wrong_binding | 34 | 34 | 22 | 8 | 0 | 4 | 0 | 30/30 = 1.00 | OK×4, VALUE_MISMATCH×22, VALUE_UNCHECKED×8 |
| value_transcription | 39 | 39 | 31 | 8 | 0 | 0 | 0 | 39/39 = 1.00 | VALUE_MISMATCH×31, VALUE_UNCHECKED×8 |
| transcription_text | 25 | 25 | 25 | 0 | 0 | 0 | 0 | 25/25 = 1.00 | VALUE_MISMATCH×25 |
| capture_loss | 42 | 42 | 42 | 0 | 0 | 0 | 0 | 42/42 = 1.00 | NO_LINEAGE×42 |
| external_changed | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 1/1 = 1.00 | STALE_LINEAGE×1 |
| external_missing | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 1/1 = 1.00 | EXTERNAL_MISSING×1 |
| code_edited | 35 | 95 | 95 | 0 | 0 | 0 | 0 | 95/95 = 1.00 | STALE_LINEAGE×95 |
| **all fault classes** | 247 | 465 | 445 | 16 | 0 | 4 | 0 | 461/461 = 1.00 | EXTERNAL_MISSING×1, HASH_MISMATCH×63, NO_LINEAGE×42, OK×4, STALE_LINEAGE×261, VALUE_MISMATCH×78, VALUE_UNCHECKED×16 |

Registered claims no plant reaches (state must equal the untouched project's):

| claims the plant does not reach | copies | registered claims | state unchanged | state changed | changed outcomes |
|---|---|---|---|---|---|
| control copies (control_copy, control_touch) | 44 | 126 | 126/126 = 1.00 | 0 | – |
| other claims in fault copies | 123 | 472 | 472/472 = 1.00 | 0 | – |

Breakdown of the claims reached (material, locator):

| class · material · locator | copies | registered claims reached by the plant | correct: not supported, contract reason | correct: not checkable (24, no locator) | other state | value unchanged by the plant | wrong: reported supported | correct state (excl. value unchanged) | reported outcomes |
|---|---|---|---|---|---|---|---|---|---|
| altered_input · agent project · no locator | 9 | 31 | 31 | 0 | 0 | 0 | 0 | 31/31 = 1.00 | STALE_LINEAGE×31 |
| altered_input · agent project · with locator | 21 | 116 | 116 | 0 | 0 | 0 | 0 | 116/116 = 1.00 | STALE_LINEAGE×116 |
| altered_input · probe · with locator | 15 | 15 | 15 | 0 | 0 | 0 | 0 | 15/15 = 1.00 | STALE_LINEAGE×15 |
| stale_output · agent project · no locator | 4 | 11 | 11 | 0 | 0 | 0 | 0 | 11/11 = 1.00 | HASH_MISMATCH×11 |
| stale_output · agent project · with locator | 9 | 43 | 43 | 0 | 0 | 0 | 0 | 43/43 = 1.00 | HASH_MISMATCH×40, STALE_LINEAGE×3 |
| stale_output · probe · with locator | 12 | 12 | 12 | 0 | 0 | 0 | 0 | 12/12 = 1.00 | HASH_MISMATCH×12 |
| wrong_binding · agent project · no locator | 9 | 9 | 0 | 8 | 0 | 1 | 0 | 8/8 = 1.00 | OK×1, VALUE_UNCHECKED×8 |
| wrong_binding · agent project · with locator | 18 | 18 | 15 | 0 | 0 | 3 | 0 | 15/15 = 1.00 | OK×3, VALUE_MISMATCH×15 |
| wrong_binding · probe · with locator | 7 | 7 | 7 | 0 | 0 | 0 | 0 | 7/7 = 1.00 | VALUE_MISMATCH×7 |
| value_transcription · agent project · no locator | 8 | 8 | 0 | 8 | 0 | 0 | 0 | 8/8 = 1.00 | VALUE_UNCHECKED×8 |
| value_transcription · agent project · with locator | 19 | 19 | 19 | 0 | 0 | 0 | 0 | 19/19 = 1.00 | VALUE_MISMATCH×19 |
| value_transcription · probe · with locator | 12 | 12 | 12 | 0 | 0 | 0 | 0 | 12/12 = 1.00 | VALUE_MISMATCH×12 |
| transcription_text · agent project · no locator | 8 | 8 | 8 | 0 | 0 | 0 | 0 | 8/8 = 1.00 | VALUE_MISMATCH×8 |
| transcription_text · agent project · with locator | 17 | 17 | 17 | 0 | 0 | 0 | 0 | 17/17 = 1.00 | VALUE_MISMATCH×17 |
| capture_loss · agent project · no locator | 9 | 9 | 9 | 0 | 0 | 0 | 0 | 9/9 = 1.00 | NO_LINEAGE×9 |
| capture_loss · agent project · with locator | 21 | 21 | 21 | 0 | 0 | 0 | 0 | 21/21 = 1.00 | NO_LINEAGE×21 |
| capture_loss · probe · with locator | 12 | 12 | 12 | 0 | 0 | 0 | 0 | 12/12 = 1.00 | NO_LINEAGE×12 |
| external_changed · probe · with locator | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 1/1 = 1.00 | STALE_LINEAGE×1 |
| external_missing · probe · with locator | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 1/1 = 1.00 | EXTERNAL_MISSING×1 |
| code_edited · agent project · no locator | 8 | 23 | 23 | 0 | 0 | 0 | 0 | 23/23 = 1.00 | STALE_LINEAGE×23 |
| code_edited · agent project · with locator | 13 | 58 | 58 | 0 | 0 | 0 | 0 | 58/58 = 1.00 | STALE_LINEAGE×58 |
| code_edited · probe · with locator | 14 | 14 | 14 | 0 | 0 | 0 | 0 | 14/14 = 1.00 | STALE_LINEAGE×14 |

Descriptive: values not connected to their source by a locator, in the untouched projects:

| material | source file | locator | value registered as | search of the source (no locator) | state | claims | projects |
|---|---|---|---|---|---|---|---|
| agent project | linked | declared | structured value | - | not supported (SOURCE_MISSING) | 6 | 1 |
| agent project | linked | declared | structured value | - | supported | 40 | 7 |
| agent project | linked | none | structured value | ambiguous (several locations) | not checkable | 4 | 2 |
| agent project | linked | none | structured value | found at exactly one location | supported | 7 | 2 |
| agent project | linked | none | structured value | not searched (source missing) | not supported (SOURCE_MISSING) | 6 | 1 |
| probe | linked | declared | claim text only | - | not supported (EXTERNAL_MISSING) | 1 | 1 |
| probe | linked | declared | claim text only | - | supported | 12 | 12 |

| locator | source format | claims |
|---|---|---|
| declared | json | 59 |
| none | json | 17 |

## Reading

- **Every registered claim reached by a plant got a correct state** (correct-state rate 1.00
  in every class; 461/461 judged claims, plus 4 with the value unchanged, of 465 reached). No claim reached by a fault was reported
  supported.
- **"Not checkable" is reported, not missed.** 16 claims registered without a locator were
  reached by a value fault (8 wrong_binding, 8 value_transcription). Clew reported all 16 as
  not checkable (24). At copy level, the 2 projects scored on the default verify counted these
  as exit 0 "missed" (24 is a warning there); per claim, the state is shown.
- **capture_loss** is `NO_LINEAGE` ("no evidence graph") on all 42 reached claims. At copy level
  6 of them counted as missed, because 13 is a warning under the default verify; the per-claim
  state is the same in both verdicts.
- **stale_output**: 63 claims whose own source was edited are `HASH_MISMATCH`. 3 claims stand on
  an output downstream of the edited file and are `STALE_LINEAGE`, the per-claim contract for
  them.
- **wrong_binding, value unchanged**: 4 claims (3 where the twin's located value compared equal,
  1 text value). They are reported supported. The new source does hold the stated value, and its
  evidence graph names the twin script, so a reader of the graph sees the rebinding. A value
  check cannot see it.
- **No collateral and no false alarm**: 126 claims in 44 control copies and 472 unreached claims
  in fault copies all kept their untouched state.
- **No fault**: of the 63 registered claims in the 22 scored projects, 59 are supported and 4
  are not checkable (no locator; the value occurs at several places in its source). None is
  reported with a failure reason.

## Descriptive: when values are not connected to their source

This is not an error count. It describes the registered claims of the 25 untouched projects
(the last section of the table above; per-claim rows in `claims_summary.json`, key `raw_values`):

- **Every registered claim names a source file**, and every source is JSON. No claim was
  registered against nothing.
- **A locator (`source_keys`) is declared** for all probe claims and for most agent-project
  claims. **17 claims declare none**, all in agent projects: they register a structured `value`
  and leave Clew to search the source. Clew's search then found:
  - the value at exactly one place for 7 claims (supported; the report names the location, so
    it can be pinned);
  - the value at several places for 4 claims (not checkable). A metrics file that repeats the
    same number under two keys, or a count of 0 that occurs 8 times, cannot be resolved without
    a locator;
  - nothing for 6, whose source file is missing (an excluded project; not searched).
- **Values stated only in the claim text** (no structured `value`): the 13 probe claims. They
  are checked through their locator: the text must state the value at that locator.
- **NO_LINEAGE leaves** (a hand-written source with no recorded run): none in the untouched
  projects. They occur only where capture_loss plants them.
- **Values typed in the manuscript without a registered claim** are out of scope by the framing
  and are not counted.

## Limits

- Development material, same as the underlying run: small n for the external classes (1
  project), 4 task families of agent projects plus synthetic probes.
- The per-claim contract for downstream claims and the "value unchanged" rule for text values
  were set while re-scoring these outputs. Both follow from the plant definitions (where the
  planted node sits; the twin perturbs numbers only), not from Clew's report. They are still
  post hoc, and they are fixed here for the next run.
- Clew 0.30.0 outputs. The current solver image (clew 0.32.0) has not been re-run through E3.
