# Notebook-cohort delta (benchmark adapter)

> Operator/scorer documentation — **not solver-facing** (see [README](README.md)).
> Recovered from scitex-dev `04_clew_04_translation-notebook-delta.md` and
> `04_clew_05_notebook-execution-and-scoring.md` (retired tag
> `scitex-scientific-clew-translation-notebook-delta`, deleted in scitex-dev
> `2bc40b3`, 0.63.0), merged into one page. Stale parts are marked
> **[STALE 2026-11-17]**; the general caveats at the top of
> [01_capsule-agent-prompt-contract.md](01_capsule-agent-prompt-contract.md)
> (runner, submission contract, submit gate) apply here too.

Per-capsule playbook addendum for projects whose evidence source is a
published Jupyter notebook (BixBench / FutureHouse and similar). This is
a delta on the base translation template (scitex-dev
`scientific/04_clew_03_translation-template.md`).

## What is different from non-notebook cohorts

| Aspect | Non-notebook (e.g. CORE-Bench) | Notebook (e.g. BixBench) |
|---|---|---|
| Evidence source | pre-computed `results/` dir (HTML / JSON / log) | a HuggingFace zip containing a published Jupyter notebook + raw data |
| Agent must execute code? | NO (read results only) | YES — re-execute the notebook deterministically |
| Question schema | per-capsule key/value in masked questions JSON | global `BixBench.jsonl` (or similar), indexed by `question_id` |
| Eval modes | numeric (range / equality) | `str_verifier`, `range_verifier`, `llm_verifier` mixed |
| Oracle field(s) | one numeric value per task | `ideal`, `answer`, `result`, `hypothesis` |

## Two-stage architecture

```
       capsule .zip
            │
            │ 1) unzip → data/source/
            ▼
   .../<NotebookName>.ipynb
            │
            │ 2) scitex-notebook convert --mode unified -o stage1.py
            ▼
        stage1.py            (DAG-ordered, @stx.session-decorated, untracked-IO removed)
            │
            │ 3) standard SciTeX translation (04_clew_03_translation-template.md)
            ▼
   scripts/agent/{01_run_notebook,02_extract_answers,03_register_claims}.py
   config/{PATH,PARAMS}.yaml + Makefile
            │
            │ 4) make solve
            ▼
   data/results/claims.json + dag.mmd
```

(The original diagram also listed `scripts/verify/` and `make verify`; that
contradicted the agent/verifier split and is removed here — scoring is
third-party.)

Step 2 is the only thing that's actually new. Once the notebook is a flat
Python script, the rest of the playbook is exactly the standard
SciTeX-translation flow.

## Args

| Slot | Meaning |
|---|---|
| `$ARGS[0]` | Masked questions file (in-repo, with GT fields nulled) |
| `$ARGS[1]` | Capsule .zip path (or already-extracted dir) |
| `$ARGS[2]` | `/tmp/clew-<id>` workdir |

> **[STALE 2026-11-17]** Current `$ARGS[2]` is `/workdir`; see
> `CLEW_EVAL_ADAPTER.md`.

## Step 0 — Inputs

From the masked questions file, filter by `capsule_uuid` (or convenience
id, e.g. `short_id`). Each row is one question; one capsule typically
produces 2–6 questions.

For each row capture:

```
question_id        unique id under the capsule (e.g. bix-1-q1)
question           verbatim string the agent's answer file must use as key
eval_mode          str_verifier | range_verifier | llm_verifier
distractors        present (multi-choice) — keep, NOT GT
ideal/answer/result/hypothesis  oracle-only; MASKED in the in-repo copy
```

> **[STALE 2026-11-17]** Claims are now keyed by the entry's `task_id`
> (`CLEW_EVAL_ADAPTER.md`, "Keying"), and per-cohort key semantics are in
> `docs/CLAIMS_CONTRACT.md`.

The oracle is held by a third-party verifier and is **never exposed to
the agent** — not as a path, not as an env var, not as a container
mount. Even the location is withheld; mere knowledge of where the
oracle lives compromises masking discipline.

## Step 1 — Pre-flight (notebook-specific additions)

Add to the base checklist:

```
□ Notebook re-execution is the agent's actual work — design `scripts/agent/01_run_notebook.py`
  to (a) unzip the capsule under data/source/, (b) run the embedded notebook
  via papermill, jupyter nbconvert --execute, or (preferred) scitex-notebook's
  topological-sort compiler. Save the resulting outputs into data/results/.
□ Networked dependencies (mygene, online APIs, package indexes): cache by
  hash and pin n_jobs=1 / random seeds.
□ Kernel: notebooks are heterogeneous. Run `jupyter --kernelspec` on the
  embedded notebook before execution. R-kernel capsules need IRkernel
  installed in the container.
□ Determinism: any np/torch random seed must be set BEFORE the first cell
  that uses randomness. clusterProfiler::simplify, gseapy.enrich, mygene calls
  — all need fixed seeds + cached lookups; otherwise re-runs produce different
  hashes and the DAG breaks.
□ One claim per question, NOT one per capsule. claims.json's terminus is a
  list of length len(questions_for_this_capsule), each with claim_id =
  question_id.
```

(A kernel audit of the cohort is in
`docs/benchmark_datasets/bixbench_kernelspec_audit.csv`.)

## Step 2 — Scaffold

```
scripts/
└── agent/                       # @stx.session, in-DAG
    ├── 01_run_notebook.py       # zip → unzipped + executed notebook → outputs/
    ├── 02_extract_answers.py    # outputs/ → answers.json (one entry per question_id)
    └── 03_register_claims.py    # answers.json → claims.json (DAG terminus)
```

No `scripts/verify/` inside the agent's project — scoring is run by a
separate third-party verifier with its own oracle access.

`config/PARAMS.yaml` carries `capsule_uuid`, `short_id`,
`bixbench_jsonl_path` (or equivalent).

`data/source/` is the unzipped capsule (read-only after `unzip`).
`data/results/` holds notebook output, answers.json, claims.json,
dag.mmd, figures.

## Step 3 — Notebook execution sketch

```python
# 01_run_notebook.py
from pathlib import Path
import scitex as stx
import zipfile, json, subprocess

@stx.session
def main(CONFIG=stx.INJECTED, logger=stx.INJECTED, plt=stx.INJECTED, COLORS=stx.INJECTED, rngg=stx.INJECTED):
    src_zip = Path(eval(CONFIG.PATH.SOURCE_ZIP))
    out_dir = Path(eval(CONFIG.PATH.SOURCE_DIR))
    if not (out_dir / ".unpacked").exists():
        with zipfile.ZipFile(src_zip) as zf: zf.extractall(out_dir)
        (out_dir / ".unpacked").touch()
    nb = next(out_dir.rglob("*Capsule*executed*.ipynb"), None) or next(out_dir.rglob("*.ipynb"))
    executed = Path(eval(CONFIG.PATH.EXECUTED_NB))
    subprocess.run(["jupyter", "nbconvert", "--to", "notebook", "--execute",
                    "--ExecutePreprocessor.timeout=600", str(nb), "--output", str(executed)],
                   check=True)
    stx.io.save({"nb": str(executed), "src_hash": stx.io.sha256(src_zip)},
                "executed_nb.json", symlink_to=eval(CONFIG.PATH.EXECUTED_NB_META))
    return 0
```

For Python+Jupyter capsules this is enough. For R-kernel capsules the
same pattern works once IRkernel is on `$PATH`.
`--ExecutePreprocessor.timeout=600` is per cell; the per-capsule cap is in
Step 5.

## Step 4 — Answer extraction

For each question under this capsule, parse the executed notebook
(cells' outputs) for the relevant numeric / string / categorical answer.
Keys must match the verbatim `question` string (or use `question_id`;
pick one and stay consistent — `question_id` is shorter and stable).

`answers.json` schema:

```json
{
  "capsule_uuid": "...",
  "short_id": "bix-1",
  "n_questions": 4,
  "answers": [
    {"question_id": "bix-1-q1", "value": 0.0002, "evidence": {"cell": "...", "method": "..."}}
  ]
}
```

> **[STALE 2026-11-17]** `answers.json` is an intermediate of the old
> scaffold; what the scorer reads is the submission defined in
> `docs/CLAIMS_CONTRACT.md` (`{capsule_id, cohort, claims: [{question,
> answer, source}]}`).

## Step 5 — Validity gate (notebook-specific)

```
□ len(answers) == number of rows in questions JSONL with this capsule_uuid
□ Every claim's source_file points at the executed notebook (or a downstream
  CSV/JSON that itself derives from the notebook), NOT at the masked
  questions file (which is the question schema, not the evidence).
□ Notebook execution wall-clock time recorded; if it exceeds the per-capsule
  cap (60 min default), the agent stops and reports a `timeout` blocker
  rather than emitting partial claims.
```

> **[STALE 2026-11-17]** The current runner enforces its own wall-clock
> limits on the agent process (`scripts/_runner/_run.py`); the 60-min
> notebook cap is a solver-side convention from the old prompt, not a
> runner setting.

## Step 6 — Third-party verifier (FYI; not the agent's job)

Out of scope for the agent. Provided here only so the operator knows what
the verifier does:

```python
# (third-party process — runs OUTSIDE the agent's workdir)
def score_one(pred, oracle, mode):
    if mode == "str_verifier":
        return pred.strip().lower() == oracle.strip().lower()
    if mode == "range_verifier":
        try:
            p, o = float(pred), float(oracle)
            return abs(p - o) <= max(abs(o) * 0.10, 1e-12)
        except (TypeError, ValueError):
            return False
    if mode == "llm_verifier":
        return None  # INCONCLUSIVE — flag for human / LLM review out-of-band
    raise ValueError(mode)
```

> **[STALE 2026-11-17]** The sketch above (±10 % band for `range_verifier`)
> is NOT what the live scorer does. `scripts/cohorts/_shared/verify/_score_b.py`:
> `str_verifier` = case-insensitive equality after `strip()` with a
> numeric-string fallback; `range_verifier` = parse `(lo, hi)` / `[lo, hi]`
> from `ideal` and check `lo <= answer <= hi`; `llm_verifier` = PENDING
> (INCONCLUSIVE until the LLM-scorer follow-up lands).

The `llm_verifier` rows do not pass deterministically — the verifier
marks them INCONCLUSIVE rather than PASS/FAIL. For the cohort aggregate
metric, report PASS / FAIL / INCONCLUSIVE counts side by side.

## Why this is harder than non-notebook cohorts

Non-notebook tasks can be answered by parsing a static results file.
Notebook tasks require the agent to (1) re-execute a published Jupyter
notebook deterministically and (2) extract numeric/textual answers from
the executed output. Failure modes that don't exist in non-notebook
cohorts:

- **non-determinism**: random seeds inside the original notebook were
  not fixed; re-execution yields a different number; the DAG hash
  changes.
- **API drift**: mygene / Reactome / Ensembl lookups change over time;
  cached lookups are mandatory.
- **kernel mismatch**: notebook claims kernel `python3` but uses an R
  magic; needs IRkernel.
- **timeout**: some capsules take 30+ min just to compile the notebook
  graph; provision the per-agent cap accordingly.

These contrasts are usually the point of including a notebook cohort
alongside a non-notebook cohort in a manuscript — the comparison
exposes which failure modes the framework catches and which still
require human triage.
