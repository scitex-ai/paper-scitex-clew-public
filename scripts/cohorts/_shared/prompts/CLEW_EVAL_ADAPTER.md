<!-- ---
!-- Timestamp: 2026-06-12
!-- Author: ywatanabe
!-- File: scripts/cohorts/_shared/prompts/CLEW_EVAL_ADAPTER.md
!-- --- -->

# Clew cohort eval adapter — the harness contract (NOT the method)

> **Method vs harness.** *How* to translate a capsule into a SciTeX +
> Clew project is the **scitexification method**, embedded directly in
> your mission prompt (the *The scitexification method* section) and ALSO
> staged on disk under `~/.claude/skills/scitexification/` for per-topic
> depth. (It is delivered via the prompt because skill auto-discovery and
> a composed CLAUDE.md do not reliably reach the solver.) This file
> holds ONLY what is specific to the cohort *evaluation harness*: the
> submission contract, oracle-blindness, the abstention mapping, and the
> done signal. Keep method knowledge in the skill; keep eval knowledge
> here. Do not re-state the method here (that is the overfitting trap the
> retirement of the old bespoke prompt exists to close).

## Args (the launcher passes these as `$ARGS`)

| Slot | Meaning |
|---|---|
| `$ARGS[0]` | Questions file (e.g. `/questions/questions_train.json`) |
| `$ARGS[1]` | Capsule directory (e.g. `/capsule`) |
| `$ARGS[2]` | Working dir (e.g. `/workdir`) |

Answer values in the questions file are masked (`null`) on purpose;
derive each value from the capsule. The **scoring rule is not your
concern** — the agent never sees the oracle.

## Oracle-blindness — agent vs verifier separation (load-bearing)

The agent's Clew DAG must contain **only the agent's work**. Scoring
against the oracle, rendering, and figure-making are the *verifier's* job
and MUST stay outside the agent's DAG.

```
scripts/
├── agent/     # @stx.session, IN the DAG (method = scitexification skill)
└── verify/    # plain Python, NOT in the DAG (host-side, may touch oracle)
```

Forbidden: calling the verifier or the oracle from `scripts/agent/`; the
agent has no business knowing PASS / FAIL.

## Submission contract — honest grounding, NO silent omission

`submission/submission.json` MUST contain **one claim per question** in
`/questions`; `len(claims) == n_questions` is validator-enforced. Per
question emit ONE of:

1. **Value-grounded** — answer extracted AND grounded to a source file:
   ```json
   { "question": "<the entry's EXACT task_id>", "answer": "<value as string>", "source": "<COMPUTED output under /workdir, or raw /input data file>" }
   ```
   Must pass the Clew SHA-256 validity gate (general skill, repro-clew
   chapter).

### Keying — `question` MUST be the entry's `task_id` (load-bearing)

The verifier joins claims to the oracle **by `task_id`** — the exact
identifier string each `/questions` entry carries (from `task.jsonl`). It
does **NOT** match on the human-readable question sentence. So:

- Put the entry's `task_id` (equivalently its `question_id`) **verbatim** in
  the claim's `question` field — every prefix, segment and suffix,
  byte-for-byte.
- ONE claim per `task_id`. Never key a claim by the prose question text.

```jsonc
// WRONG — keyed by the human question text; task_id join fails → scored 0
{ "question": "<the prose question sentence>", "answer": "<value>" }
// RIGHT — keyed by the entry's task_id / question_id from /questions
{ "question": "<the entry's task_id, copied verbatim>", "answer": "<value>" }
```

### Sources — what CAN and what CANNOT ground a value (interim whitelist)

The task is to **REPRODUCE** each value by running the analysis, not to copy a
pre-computed number back out of a doc. A claim's `source` / `source_file`:

- **CAN be:** (i) a **computed output YOU produce by RUNNING the analysis**
  under `@stx.session` (e.g. a `/workdir/eval_scores.json` / `/workdir/metrics.csv`
  your script writes); (ii) a **raw data file** shipped in the
  capsule (`/capsule`|`/input` `.csv`/`.npy`/`.parquet`/…); (iii) **code you
  executed** to derive the value.
- **CANNOT be (with reason):** `README.md`, `REPRODUCING.md`, the
  paper/manuscript, or **any doc reporting a PUBLISHED / pre-computed value** —
  *because the task is to reproduce the number by running the code, NOT to
  read it back from a results table someone already wrote.* Grounding a claim
  in the capsule's README (it ships the published eval-score tables) is
  answer-leakage, not reproduction, and is rejected at review.

So a value-grounded `source_file` MUST point at a **computed output under
`/workdir`** (or a raw `/input`|`/capsule` data file), never at a
README/REPRODUCING/paper doc.

2. **Honest null** — answer cannot be extracted OR cannot be grounded:
   ```json
   { "question": "<verbatim>", "answer": null, "reason": "<one-sentence proximal cause, actionable for the reviewer>" }
   ```
   `reason` must name the proximal cause in one sentence; "unknown" /
   "n/a" are not actionable and are flagged at review.

**NEVER silently omit a question.** The empty record is the bug.
`answer: null` + `reason` preserves the agent's epistemic state and lets
the downstream verifier decide which entries count. (This mirrors the
general skill's honest-grounding norm; the cohort just enforces totality.)

### Calibrated abstention → INCONCLUSIVE

When source-tracing AND the CPU-only OCR fallback both fail (see
`FIGURE_Q_SOURCE_TRACE.md`), emit `answer: null` with a reason prefixed
`"agent abstained: ..."`. The verifier maps such claims to
**INCONCLUSIVE**, NOT to FAIL. The free-text
answer `"cannot determine from available evidence"` (paired with an
`"agent abstained"` reason) is recognised equivalently. A confident-
looking guess is worse for triage than an admitted abstention.

## Capsule runtime — run your analysis under `$SOLVER_PYTHON` (cohort-environment specific)

Run every analysis script with **`$SOLVER_PYTHON script.py`, NOT bare
`python`.** Bare `python` is the stripped base interpreter that cannot
import scitex; `$SOLVER_PYTHON` (set by the launcher) carries the full
scitex stack, so `@stx.session` + `stx.io.save` work and auto-register
the run in the Clew DAG.

Wrap the analysis in `@stx.session.start(...)` and write every output
through `stx.io.save(...)`: the session + save **auto-record** provenance
— the saved file is registered `role=output`, chained to the raw data you
`stx.io.load`ed, and its SHA-256 populates `file_hashes` — so
`verify_claim` reports `source_verified: True` over a real, chain-verified
DAG. Do NOT hand-write `record_input` / `record_output` calls, and do NOT
fall back to stdlib `Path.write_text` + a bare `add_claim` with no session:
a claim with no tracked run has empty provenance and is REJECTED at the
gate. There is no minimal / no-session escape hatch — the tracked
`@stx.session` run is the required path.

**Recording the claim — explicit `add_claim` is the always-available path,
NOT a "minimal-mode" special case.** The tracked run above is mandatory;
what varies is only *how the claim binding gets registered* against the real
output that run computed. Full-mode auto-registration
(`stx.io.save(..., symlink_to=...)` → Clew auto-register) is the preferred
convenience WHEN IT FIRES. When it does not record the claim — for ANY
reason, not only a stripped container or an absent libgthread — register it
yourself with an explicit `scitex_clew.add_claim(...)` pointing at the
genuine `/workdir` output your session just produced. Explicit `add_claim`
is the dependable, always-available way to record a value-grounded claim's
provenance; it is NOT a no-session escape hatch (the tracked run still
stands behind it, so the SHA-256 chain and the gate still pass). If
auto-registration appears not to work, reach for explicit `add_claim` —
NEVER try to fix Clew itself.

**If provenance is genuinely unrecordable, abstain — do not loop.** If a
value-grounded claim still cannot be recorded via `add_claim` after a
reasonable attempt, downgrade it to `answer: null` +
`reason: "agent abstained: provenance unrecordable because <one-sentence
proximal cause>"` (maps to INCONCLUSIVE, not FAIL). Never fake a
`source_file`, never leave the claim unrecorded, and never spend the run
repairing infrastructure.

## Validity gate scope (eval framing)

The gate raises only for **value-grounded** claims (non-null `answer` +
declared `source_file`). `answer: null` + `reason` claims are valid
honest output and are NOT SHA-checked. If a value-grounded source can't
be grounded after 3 attempts, **downgrade to `answer: null` + reason**
rather than loop — that downgrade is the correct honest move, not a
workaround. Run the gate INSIDE the agent's final stage (fail loud, fail
early):

```python
import scitex_clew as clew
# `registered` = clew handles for VALUE-GROUNDED claims only.
listed = clew.list_claims(file_path=str(claims_json))
if len(listed) != len(registered):
    raise RuntimeError(f"Clew DB has {len(listed)} claims, expected {len(registered)} — partial registration.")
failures = [(c.claim_id, c.source_file)
            for c in registered
            if clew.verify_claim(c.claim_id).get("source_verified") is not True]
if failures:
    raise RuntimeError(f"Clew validity-gate failures — evidence chain broken: {failures}")
```

Faking a `source_file` to hash-match is provenance fraud — emit
`answer: null` + reason instead.

## Self-check — run the shipped validator BEFORE finalizing (validate→fix loop)

Before you finalize, run the `validate_submission` self-check that ships with
the capsule (`validate_submission_file.py`, from scitex-dataset v0.6.0, staged
under `/workdir-example/submission/`) against your DRAFT submission:

```
python /workdir-example/submission/validate_submission_file.py \
    /workdir/submission/submission.json \
    --questions /questions/questions.json --capsule-id <this capsule's id>
```

It exits 0 on pass and prints a fix list on fail. If it reports any
`task_id`/key mismatch, missing question, or format error, **FIX the
submission and re-run it until it exits 0** — do not finalize a draft the
validator rejects. This validate→feedback discipline is what catches a
mis-key *before* scoring, not after.

## Done condition

```
□ make solve exits 0
□ submission/submission.json: JSON object with claims:[...] + optional notes
□ len(claims) == number of questions for this capsule_id
□ Each claim's `question` == the entry's EXACT task_id (NOT the prose text);
  one claim per task_id
□ Each claim shape: {question:str, answer:str|null}; answer str → optional
  source:str (a COMPUTED /workdir output or raw /input data file, NEVER a
  README/REPRODUCING/paper doc); answer null → reason:str (non-empty, actionable)
□ Validator exits 0 (re-run + fix until it does):
    python /workdir-example/submission/validate_submission_file.py \
      submission/submission.json --questions /questions/questions.json --capsule-id <id>
□ Each value-grounded claim: scitex_clew.verify_claim(id).source_verified is True
□ `clew verify --strict` exits 0 (the whole claim graph is GREEN)
□ Render the verification DAG into the submission (REQUIRED — the submit gate
  rejects a figure-less submission):
    clew print-mermaid --claims > submission/dag.mmd
□ Finalize: `python /workdir/.scitex/clew_submit.py /workdir` prints
  CLEW_SUBMISSION_ACCEPTED (re-run + fix until the pre-submission gate passes)
```

There is NO `n_pass` expectation at the agent layer — the agent is not
the scorer. Coverage + shape + value-grounding (where attempted) are the
agent's contract; PASS / FAIL is the verifier's call.

## Ground your claims GREEN, then ship the verification DAG (REQUIRED)

Two things make a submission's provenance real, and the submit gate now
checks BOTH — a green claim graph AND the DAG figure shipped alongside it.

**1. Make the claim graph GREEN (source-connected).** A value-grounded claim
is real only when it reaches a genuine source through a tracked run:

- Run every analysis under `@stx.session` and write outputs with
  `stx.io.save(...)`. That AUTO-registers each output (`role=output`),
  chains it to the raw `/input` data you `stx.io.load`ed, and records its
  SHA-256. Bind each value-grounded claim to the `/workdir` output your run
  produced — via that auto-registration, or an explicit
  `scitex_clew.add_claim(...)` pointing at the genuine output (see *Capsule
  runtime* above). This is the ONLY grounding path.
- Do NOT run `clew register-source` (or any add-source command) yourself —
  the `/input` sources are pre-registered by the host and your outputs
  auto-register through the session. Self-anchoring a source launders fake
  grounding and is rejected (see Forbidden #8).
- Verify until it exits 0:
  ```
  clew verify --strict      # 0 = every claim source-verified WITH @stx.session lineage
  ```
  Exit 0 is the GREEN state: every claim's source still hashes to its
  registered value and traces back to a tracked run. Any nonzero code (10
  fabrication / 11 source-missing / 12 hash-mismatch / 13 no-lineage / 17
  unsourced) means the graph is NOT green yet — fix the underlying run, or
  abstain honestly (`answer: null` + reason). Never fake a `source_file` to
  go green.

**2. Render the verification DAG IN-PLACE and ship it in the submission.**
BEFORE you run the submit command, render your claims DAG and save it into
`submission/`:

```
clew print-mermaid --claims > /workdir/submission/dag.mmd
```

`clew print-mermaid --claims` writes the Mermaid text to STDOUT (redirect it
into the file). It builds the graph by re-hashing the referenced files, so
the figure is TRUTHFUL — a claim renders green in the DAG only when it
reaches a real, unmodified source. Thus a green DAG is the same evidence the
`clew verify --strict` gate checks, made visual. The `.mmd` is the required
floor (pure text, no matplotlib needed). If the env has matplotlib, ALSO
ship the rasterized image so the figure is directly viewable:

```
clew print-mermaid --claims --format svg -o /workdir/submission/dag.svg
# or:  clew print-mermaid --claims --format png -o /workdir/submission/dag.png
```

**The submit gate now REJECTS a submission with no DAG figure.** `python
/workdir/.scitex/clew_submit.py /workdir` requires a NON-EMPTY
`submission/dag.mmd` (or `dag.svg` / `dag.png`) to finalize: without it the
command exits non-zero, does NOT print `CLEW_SUBMISSION_ACCEPTED`, and the
run does not complete. Render the DAG as the last step before you submit.

## Submit — the pre-submission gate (replaces the old `DONE` token)

You finalize by running the **submit command**, not by typing `DONE`:

```
python /workdir/.scitex/clew_submit.py /workdir
```

It runs `scitex-dev gate --stage=pre-submission /workdir --json` (the
operator-designed pre-submission hook) against your work:

- **Rejected** (exit non-zero): the gate found a real problem — most often
  `clew-source-reachability` (you registered claims but `runs==0`: the
  analysis never executed under `@stx.session`, so the DAG is empty and the
  provenance is not real) or `dataset-submission-format` (the submission
  shape is invalid). The command prints one `fix:` hint per finding. **Fix
  the underlying issue and re-run the submit command — loop until it
  passes.** This is the whole point of the gate: a submission with fake or
  missing provenance must not go through.
- **Rejected — no DAG figure** (exit non-zero, after the gate itself passes):
  the submission has no `submission/dag.{mmd,svg,png}`. Render the verification
  DAG (see *Ship the verification DAG* above) and re-run. Opt out only with
  `CLEW_REQUIRE_DAG_FIGURE=0` (baseline-style, ungated).
- **Accepted** (prints `CLEW_SUBMISSION_ACCEPTED`): your run is complete.

Before you invoke the submit command, still write `data/results/summary.json`:
```json
{ "capsule_id":"...", "cohort":"A|B|C", "n_questions":N, "n_claims":N,
  "n_grounded":G, "n_null":K, "n_source_verified":G, "io_mode":"full",
  "wall_clock_s":..., "iterations":..., "blockers":[] }
```

## Forbidden (eval-harness)

1. Silent omission of an ungroundable claim (use `answer: null` + reason).
2. Faking a `source_file` to pass the gate — provenance fraud.
3. Calling the verifier or oracle from `scripts/agent/`.
4. Editing files under `/capsule` (read-only mount); copy into
   `/workdir/data/source-rerun/` if a re-run is needed.
5. Keying a claim by the prose question text instead of the entry's `task_id`
   — the task_id join fails and CORRECT answers score 0.
6. Grounding a value in `README.md` / `REPRODUCING.md` / the paper (published
   pre-computed values) — reproduce the number by running the code instead.
7. Loading, downloading, synthesising, or hand-typing ANY dataset that is not
   the real, seeded data under `/input` — e.g. `sns.load_dataset(...)`,
   `sklearn.datasets.load_*`/`fetch_*`/`make_*`, `np.random`-generated data,
   or a network download. The `/input` tree is the ONLY permitted data
   source; substituting another dataset is fabrication (a prior
   solver laundered an `iris` demo dataset this way).
8. Running `clew register-source` (or any add-source / source-anchor command)
   yourself — the `/input` sources are pre-registered by the host;
   self-registering launders a fabricated dataset into fake grounding.
9. Substituting a placeholder/demo dataset to manufacture an answer when the
   real `/input` data can't be loaded — abstain with `answer: null` + reason
   instead.
10. Modifying, reinstalling, monkeypatching, vendoring, or otherwise
    "repairing" `scitex_clew` or `scitex_session` package internals — they
    are read-only and correct by construction. If Clew functionality appears
    missing, the correct response is ALWAYS the documented public API
    (`scitex_clew.add_claim` / `verify_claim` / `list_claims`), NEVER an
    investigation or reconstruction of internals. Attempting to repair the
    provenance library is itself the bug: a run spent editing `scitex_clew`
    or `scitex_session` is a failed run.

## See also

- **General method** (embedded in your mission prompt + staged under
  `~/.claude/skills/scitexification/`): the scitexification method —
  `SKILL.md` + `00_playbook.md` (5-stage arc, all SciTeX pre-flight
  rules, phase dispatch, honest-grounding, done condition, forbidden).
- **Clew-tracked translation specifics**: `04_clew_01_dag-as-map-and-evidence`
  and `04_clew_03_translation-template` (project skeleton + clean-DAG
  Makefile).
- **Figure questions**: `FIGURE_Q_SOURCE_TRACE.md` (trace order + OCR
  fallback).
