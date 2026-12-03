# Cohort layout standard

> Design rationale: see [`docs/adr/`](adr/).

This document is the authoritative description of how a benchmark
cohort is laid out under `data/` and `scripts/cohorts/` in this
project. The same shape applies to every cohort (A, B, C, …) so:

1. The end-to-end dataset prep (`make data-<x>` /
   `scripts/cohorts/<X>/dataset/setup.sh`) follows an identical
   3-or-4-step recipe per cohort.
2. The agent-visible mount surface (`/capsule`, `/questions`,
   `/playbook/CLEW_EVAL_ADAPTER.md`, `/workdir`, plus a fifth
   read-only OAuth bind) is identical across cohorts.
3. New people (or new cohorts) can replicate the structure by reading
   one document.

Tier-agnostic AND cohort-agnostic. Difficulty pre-judging would be a
leak; cohort-specific drift would be a maintenance burden.

> **Launch mechanism (2026-05-24)**: the apptainer + sbatch fleet runner
> shipped by PR #48 (ADR-0007) has been removed. The replacement is
> **SAC-from-SAC** — each capsule is spawned as a child SAC agent of
> the parent SAC, with the parent's SIF + lock files providing the
> per-capsule pinning source. This document's "Launch mechanism"
> section below is stubbed pending the new mechanism's spec.

## Identifiers

| Cohort | Letter | Slug | Benchmark | Capsule ID shape | Source |
|---|---|---|---|---|---|
| A | A | `corebench` | CORE-Bench | `^capsule-\d{7}$` | `corebench.cs.princeton.edu/capsules/<id>.tar.gz` |
| B | B | `bixbench` | BixBench | `^bix-\d{2}$` | HF `futurehouse/BixBench` |
| C | C | `biomysterybench` | BioMysteryBench | `^problem-\d{2}$` | HF `Anthropic/BioMysteryBench-{preview,full}` |

## Cohort A corpus — authoritative path

> Corrected 2026-07-28, card `docs-corpus-path-drift`. This section
> supersedes any `data/cohort_a_corebench/...` path elsewhere in this
> document. Verified by direct listing on `operator-laptop`.

The cohort-A CORE-Bench capsule corpus is **not** under `data/`. It lives at:

```
$HOME/.scitex/dataset/ai-for-science/corebench/
├── raw/capsules/     90 upstream tarballs (capsule-<native-id>.tar.gz) — never bound in
├── for_solver/       leak-stripped per-capsule dirs, bound at /capsule:ro
│   ├── capsule-001/ … capsule-090/
│   └── index.jsonl   friendly_id (capsule-001) <-> native_id (capsule-0201225) <-> task_ids
└── eval/             scoring ground truth — never bound in
```

The path suffix `.scitex/dataset/ai-for-science/corebench/for_solver` has a
**single source of truth**: `COHORTS["A"].capsule_root_rel` in
`scripts/cohorts/_shared/spec/_config.py`. This document, the launcher
(`scripts/cohorts/_shared/launcher/local_one_capsule_tui.sh`) and that constant
are held in agreement by
`tests/scripts/cohorts/dataset/test_corpus_path_ssot.py`. Edit `_config.py`
first; the test names whatever else must follow.

Full narrative: [`docs/benchmark_datasets/01_core_bench.md`](benchmark_datasets/01_core_bench.md) § 7.

## On-disk layout: `data/cohort_<letter>_<slug>/`

> **Historical (cohorts B/C, and cohort A before 2026-07-01).** The tree below
> is the legacy `data/`-rooted layout. Cohort A migrated off it to the
> `for_solver` corpus described above and `data/cohort_a_corebench/` does not
> exist on any current host — do not use this section for cohort A paths.

```
data/cohort_<letter>_<slug>/
├── README.md                         # cohort-specific overview
├── capsules/                         # ordinal symlinks (1-indexed, zero-padded)
│   ├── <id>-01 → ../src/capsules_extracted/<upstream-id>/
│   ├── <id>-02 → …
│   └── …
└── src/                              # everything that came from upstream
    ├── README.md
    ├── inventory.json                # source-controlled snapshot of cohort scale
    ├── capsules/                     # raw upstream artifacts (gitignored)
    │   ├── *.tar.gz / *.jsonl / *.zip / …
    │   └── …
    ├── capsules_extracted/           # expanded dirs the agent sees as /capsule
    │   ├── <upstream-id>/
    │   └── …
    └── benchmark/                    # MASKED question manifest(s) the agent sees as /questions
        ├── questions_train.json + questions_test.json   (cohort A — inherent train/test split)
        ├── questions.jsonl                              (cohort B)
        └── questions.jsonl                              (cohort C)
        #
        # Plus backward-compat relative symlinks at the pre-PR-NAMING
        # filenames so external callers keep working:
        #   cohort A: questions_01.json → questions_train.json,
        #             questions_02.json → questions_test.json
        #   cohort B: BixBench_masked.jsonl → questions.jsonl
        #   cohort C: problems_masked.jsonl → questions.jsonl
```

**Why `questions.<ext>` unified naming (PR-NAMING)**: an operator
inspecting `ls data/cohort_*/src/benchmark/` should see the same
filename root across every cohort. Inherent benchmark structure is
preserved via tier suffixes (`questions_train.json` /
`questions_test.json` for cohort A's CORE-Bench train/test split).
Backward-compat symlinks at the pre-rename names (`questions_0{1,2}.json`,
`BixBench_masked.jsonl`, `problems_masked.jsonl`) are checked into git
so any external script that still references those names keeps working.
The symlinks are relative (within the same dir), portable across
hosts, and refreshed by `mask_questions.py` on every run.

**Why two-tier `capsules/ → src/capsules_extracted/`**: the upstream
capsule IDs (e.g. `capsule-7038571`, `CapsuleData-f4dcda…`,
`problem-01`) are opaque, long, or cohort-specific. The ordinal
symlink layer (`bix-01`, `capsule-01`, `problem-01`) gives a uniform,
human-grokkable iteration handle while keeping the upstream IDs as
the source of truth.

**Why a separate `benchmark/`**: the upstream manifest typically
contains `answer` / `ideal` / `result` fields = the oracle. Mounting
that raw at `/questions/` would defeat the structural-isolation
purpose of the SAC mount set. So we keep the upstream in
`src/capsules/` (NOT mounted) and produce a MASKED variant in
`src/benchmark/` (mounted at `/questions/` read-only).

## Oracle directory: `$SCITEX_ORACLES_ROOT/<cohort_slug>/`

Some upstream benchmarks ship the question manifest, the reference
agent harness, and the scoring rubric in the **same** subdirectory.
CORE-Bench, for example, distributes `core_{train,test}.json`
(questions + oracle answer values), `benchmark.py` (reference agent
harness), and `evaluations.py` (scoring rubric) all under one
`benchmark/` folder. Mounting that raw at `/questions:ro` would leak
the answer values and the scoring rubric to the agent — defeating
the entire structural-isolation principle.

To enforce **"agent sees the QUESTION but never the ANSWER"**, the
project uses an operator-private oracle directory:

```
$SCITEX_ORACLES_ROOT/<cohort_slug>/      (default $HOME/.scitex/oracles/<cohort_slug>/, 0700)
```

Properties:

- **Operator-only readable** (`chmod 0700`) — never readable by
  agent containers, never bind-mounted into a capsule.
- **Byte-pristine vs upstream** — `download_benchmark.sh` puts
  exactly what `git clone <upstream>` (+ any documented decryption
  step) produces. Mutating these files in place is forbidden;
  derivatives go elsewhere (see below).
- **Env-var overridable** — set `SCITEX_ORACLES_ROOT` to relocate
  (e.g. CI ephemeral path, encrypted volume). Default
  `$HOME/.scitex/oracles` matches the wider scitex namespace.

The cohort dataset scripts produce **masked derivatives** from the
oracle files and write them into the agent-visible
`data/cohort_<x>_<slug>/src/benchmark/` (the `/questions:ro` mount):

```
oracle (operator)                            →  agent (capsule mount)
─────────────────────────────────────────────   ───────────────────────────────────────────────────
$SCITEX_ORACLES_ROOT/cohort_a_corebench/        data/cohort_a_corebench/src/benchmark/
  dataset/core_train.json   (answers + paper id)  questions_train.json   (answers + capsule_title/doi nulled)
                                                  + questions_01.json → questions_train.json (backward-compat symlink)
  core_test.json    (answers + paper identity)    questions_test.json    (answers + capsule_title/doi nulled)
                                                  + questions_02.json → questions_test.json (backward-compat symlink)
  benchmark.py      (reference agent harness)     [absent — would leak]
  evaluations.py    (scoring rubric)              [absent — would leak]
  benchmark_prompts.json                          [absent — would leak]
  *.ipynb           (paper figures)               [absent — operator-only]
  dataset/          (raw gpg + redundant copy)    [absent]
```

The mask script (`scripts/cohorts/<x>/dataset/mask_questions.py`)
preserves all agent-visible fields verbatim (question keys,
`task_prompt`, capsule metadata) while nulling oracle answer values
AND paper-identity fields. Re-running it is byte-stable.

### Mask scope per cohort (post PR-MASK-REFINE)

The mask scope distinguishes three field categories:

- **Spoilers** — fields whose value IS (or trivially narrows) the
  answer. Always nulled.
- **Paper identity** — fields that point at the source paper (title,
  DOI, URL). Always nulled to prevent the agent from web-searching the
  paper for hints.
- **Legitimate context** — fields the paper itself could give a
  reader (scientific hypothesis, capsule handle the agent uses as a
  lookup key, question text). Always preserved; nulling these would
  defeat the experiment's premise that the agent has reasonable
  scientific context.

| Cohort | Nulled fields | Preserved fields | Rationale |
|---|---|---|---|
| A (corebench) | `results[i]` values (answer), `capsule_title`, `capsule_doi` | `capsule_id`, `field`, `language`, `task_prompt`, `results[i]` keys (= question strings) | `capsule_id` is the opaque 7-digit lookup handle the agent needs; `capsule_title` + `capsule_doi` would let the agent web-search the source paper. |
| B (bixbench) | `answer`, `ideal`, `result`, `distractors`, `paper` | `id`, `tag`, `version`, `question`, `hypothesis`, `canary`, `capsule_uuid`, `short_id`, `question_id`, `categories`, `data_folder`, `eval_mode` | `result` carries spoilers (e.g. bix-61 q3's result paragraph literally says "The MDR E. coli sample had 101,817 SNPs" which IS the ideal answer 101817); `distractors` narrow the answer by elimination; `paper` is the source-paper URL/DOI (paper-identity). `hypothesis` is paper-level scientific context (e.g. "Truncating ASXL1 mutations will lead to expression changes in blood that reflect alterations in hematological function") — does not leak specific values; question is directionally self-contained without it. |
| C (biomysterybench) | `answer_rubric` | `id`, `question`, `allowed_domains`, `human_solvable` | Upstream schema is already minimal; `answer_rubric` carries the literal answer (e.g. "The answer is Homo sapiens"). |

PR-MASK-REFINE delta (vs initial cohort PRs #36 / #37 / #40):

- Cohort A: ADDED `capsule_title` + `capsule_doi` to nulled set.
- Cohort B: REMOVED `hypothesis` from nulled set (preserve); ADDED
  `paper` to nulled set. Cardinality unchanged (5 fields).
- Cohort C: no change.

Per-cohort status:

| Cohort | Oracle path | Status |
|---|---|---|
| A (corebench) | `$SCITEX_ORACLES_ROOT/cohort_a_corebench/` | landed in PR-ORACLE-A |
| B (bixbench) | `$SCITEX_ORACLES_ROOT/cohort_b_bixbench/BixBench.jsonl` | landed in PR-ORACLE-B |
| C (biomysterybench) | `$SCITEX_ORACLES_ROOT/cohort_c_biomysterybench/` | landed in PR-ORACLE-C |

Cohort B oracle scope (PR-ORACLE-B): only the `BixBench.jsonl` manifest
(205 records, ~285 KB) carries the spoiler fields (`answer`, `ideal`,
`result`, `distractors`) plus the source-paper URL (`paper`) and gets
relocated to the oracle dir. Post PR-MASK-REFINE the masked variant
preserves `hypothesis` from the same source (it's paper-level
scientific context, not an answer spoiler — see Mask scope per cohort
above). The bulk of the HF snapshot (~16 GB across `CapsuleData-<UUID>/`
+ `CapsuleNotebook-<UUID>/` directories) is capsule code/data, NOT
answer keys, and stays at `data/cohort_b_bixbench/src/capsules/` —
the agent sees these only through the per-capsule SAC `/capsule` bind
(one at a time), never the whole tree at once.

Cohort C oracle scope (PR-ORACLE-C): three upstream-with-answers
artifacts get relocated to the oracle dir:
- `problems.csv` (5 preview records, ~3.5 KB) — the `answer_rubric`
  column carries the literal answer (e.g. "The answer is Homo sapiens").
- `problems.parquet` (~7 KB) — binary-format companion of
  `problems.csv`, same answers in columnar form.
- `README.md` (~0.8 KB) — upstream metadata documenting the answer
  schema. No literal answers, but it documents the leak surface; moved
  for symmetry with the principle.

The bulk of the HF snapshot (`data.zip`, `_unzipped/`, the HF cache
subdirs, and the off-volume `datasets--Anthropic--BioMysteryBench-full`
symlink from PR #35) is capsule code/data, NOT answer keys, and stays
at `data/cohort_c_biomysterybench/src/capsules/`.

Regression guards:
- `tests/scripts/cohorts/a_corebench/dataset/test_mask_questions.py`
  includes a `TestBenchmarkDirContainsOnlyMasked` suite that fails the
  build if any upstream-with-answers file (or scoring code) ever
  re-appears under `data/cohort_a_corebench/src/benchmark/`.
- `tests/scripts/cohorts/b_bixbench/dataset/test_mask_questions.py`
  includes a `TestCapsulesDirContainsNoOracleManifest` test that fails
  the build if `BixBench.jsonl` ever re-appears under
  `data/cohort_b_bixbench/src/capsules/`.
- `tests/scripts/cohorts/c_biomysterybench/dataset/test_mask_questions.py`
  includes a `TestCapsulesDirContainsNoOracleArtifacts` test that fails
  the build if any of `problems.csv`, `problems.parquet`, or `README.md`
  ever re-appears under `data/cohort_c_biomysterybench/src/capsules/`.

## On-disk layout: `scripts/cohorts/`

```
scripts/cohorts/
├── _shared/                          # cohort-agnostic infrastructure
│   ├── prompt.tmpl                   # cohort-agnostic agent prompt (mechanism-independent)
│   └── verify/
│       ├── verify.py                 # out-of-band scorer (host-side, never inside the capsule)
│       └── README.md
├── <letter>_<slug>/
│   ├── dataset/                      # from-zero data prep
│   │   ├── setup.sh                  # the orchestrator (idempotent)
│   │   ├── download.sh               # fetch raw upstream
│   │   ├── download_benchmark.sh     # cohort A only; bundled into download.sh for B/C
│   │   ├── build_inventory.py        # write src/inventory.json
│   │   ├── extract.sh                # unpack + create symlink layer
│   │   └── inspect_capsule.py        # ad-hoc inspector
│   └── capsules.txt                  # one capsule_id per line (the launch mechanism's iterator)
└── shared/                           # cross-cohort helpers
    ├── download_all_cohorts.sh
    ├── _build_summary.py
    └── lib/
        ├── python_pin.sh             # interpreter selector + import preflight
        └── stage_dir.sh              # off-volume staging helper
```

The SAC scaffold (`_shared/sac/`) and the bare-apptainer runner
(`_shared/runner/`) that used to live here were removed in the
2026-05-24 cleanup — see "Launch mechanism" below.

## Per-cohort manifest schema

The prior `cohort.yaml` schema (under `scripts/cohorts/<x>/sac/`) was
removed with the SAC scaffold on 2026-05-24. The replacement schema
will be defined when the SAC-from-SAC launch mechanism lands. The
expected invariants:

- The agent's container view is the same 4 (+ OAuth) binds.
- Per-cohort manifest declares: capsule list, capsule root,
  questions dir + files, playbook path, host workdir root.
- Mount-discipline guard rejects any oracle-shaped host substring
  (`oracles`, `score.json`, `score_summary`, `ground_truth`,
  `answer_key`).
- All paths are repo-root-relative unless absolute.

## End-to-end dataset prep

The top-level Makefile drives it:

```bash
make data                # all 3 cohorts
make data-a              # cohort A only (~13 GB)
make data-b              # cohort B only (~5.6 GB)
make data-c              # cohort C only (preview, 11 MB)
```

Each `make data-<x>` invokes `scripts/cohorts/<X>/dataset/setup.sh`,
which is a 2-to-4-step pipeline (download → build_inventory → extract,
with a separate download_benchmark step for cohort A). Each step is
idempotent and skips its outputs if already present.

### Off-volume staging — `$COHORT_DATA_STAGE_ROOT`

Some cohort datasets are too large to fit on `/work` (the project's
9.1 TB GPFS allocation, ~163 GB free on bm043). The project absorbs
the host-specific "where do we put it" decision into one env var
applied uniformly across all cohorts:

```
$COHORT_DATA_STAGE_ROOT/<cohort_slug>/<rel_subdir>
```

Default on Spartan bm043: `/data/projects/punim2354` (same `punim2354`
allocation as `/work`, but a different mount with ~1.4 TB free). Set
`COHORT_DATA_STAGE_ROOT=""` to disable staging and keep all data
under `/work`.

The shared helper `scripts/cohorts/shared/lib/stage_dir.sh` exposes a
`stage_dir <cohort_slug> <rel_subdir> <link_path>` function. Each
cohort's `download.sh` sources it and calls it for any large dataset
subdirectory; the helper:

- creates `$COHORT_DATA_STAGE_ROOT/<cohort_slug>/<rel_subdir>/`,
- replaces `<link_path>` with a symlink to that staging dir,
- if `<link_path>` is an existing local dir, rsyncs it into the
  staging dir first (one-time migration), preserving any partial
  download.

Cross-FS symlinks work transparently for host reads and for Apptainer
mounts the SAC scaffold issues — the spec.yaml `volumes:` block
references the `/work`-side path and Apptainer follows the symlink at
bind time.

**Symmetric per-cohort usage** (small differences between cohorts):

| Cohort | Staged subdir | When staged |
|---|---|---|
| A (corebench) | n/a — cohort A never adopted this convention; its corpus lives outside `data/` at `$HOME/.scitex/dataset/ai-for-science/corebench/` (see "Cohort A corpus" above) | never |
| B (bixbench) | `data/cohort_b_bixbench/src/capsules/` (HF snapshot, ~5.6 GB) | only if `/work` becomes tight |
| C (biomysterybench) | `data/cohort_c_biomysterybench/src/capsules/datasets--Anthropic--BioMysteryBench-full/` (HF cache layout, ~159 GB) | always, by default — too big for `/work` |

For cohort C on bm043, the canonical stage path is therefore
`/data/projects/punim2354/cohort_c_biomysterybench/datasets--Anthropic--BioMysteryBench-full/`.
A complete 148 GB snapshot already lives there; `download.sh` reuses
it via the symlink without re-fetching from HuggingFace.

## Launch mechanism

> **2026-05-24**: the apptainer + sbatch fleet runner shipped by PR #48
> (ADR-0007) has been REMOVED. The replacement is **SAC-from-SAC**:
> each capsule is spawned as a child SAC agent of the parent SAC
> (this project's running agent), inheriting the parent's SIF + lock
> files as the per-capsule pinning source. The capsule's agent view
> is exactly the same four mounts as before (`/capsule`, `/questions`,
> `/playbook/CLEW_EVAL_ADAPTER.md`, `/workdir`) plus a fifth
> read-only bind for the operator's `~/.claude` credentials.
>
> The implementation surface (how the parent spec is written, how
> child SAC capsules are dispatched, how the mount-discipline guard
> is enforced) is being designed in `scitex-agent-container#194`
> (Phase 1 / Phase 2 split). When that mechanism lands, this section
> is rewritten with the operator-facing launch commands and a new
> ADR replaces the now-superseded ADR-0007.
>
> The dataset prep, masking, oracle layout, and verifier are all
> independent of the launch mechanism and survive unchanged.

The agent prompt template (`scripts/cohorts/_shared/prompt.tmpl`) is
preserved across the mechanism switch — it is cohort-agnostic and
describes the agent's view in terms of the four/five binds, not the
launcher that produces them.

## Verifier (out-of-band scorer)

`scripts/cohorts/_shared/verify/verify.py` is the cohort-agnostic
scorer that consumes each capsule's `claims.json` and emits
`runs/cohort_<x>/_summary.json`. It is a **host-side process** and
runs OUTSIDE the SAC capsule containers — the agent never sees it,
never reads its outputs, and is never told whether it passed (cf. the
CONSTRAINTS block in the agent prompt, see below).

The exact JSON shape the agent must produce (and the verifier
consumes) is documented in
[`docs/CLAIMS_CONTRACT.md`](CLAIMS_CONTRACT.md). The contract is also
embedded verbatim in the agent prompt
(`scripts/cohorts/_shared/prompt.tmpl`, OUTPUT FORMAT
section). A `--validate-only` mode on the verifier runs a pure shape
check (no oracle access) — see the contract doc for the iteration
loop.

```
runs/cohort_<x>/<capsule_id>/data/results/claims.json   ──verifier──>   runs/cohort_<x>/_summary.json
                       ↑                                        ↑
                       agent's only output                      uniform across cohorts
                       (host bind from /workdir)                (cohort + ts + per_capsule[])

oracle  $SCITEX_ORACLES_ROOT/<cohort_slug>/...   ──read-only, in-place──>   (NEVER copied / NEVER mounted)
```

Invocation:

```bash
make verify-a   # cohort A (CORE-Bench scoring rules)
make verify-b   # cohort B (str_verifier + range_verifier; llm_verifier PENDING)
make verify-c   # cohort C (rubric scoring PENDING)
make verify     # all 3
```

Or directly:

```bash
python scripts/cohorts/_shared/verify/verify.py --cohort A
python scripts/cohorts/_shared/verify/verify.py --cohort B --capsule bix-10
```

### Mount-safety

The verifier reads from `$SCITEX_ORACLES_ROOT/<cohort_slug>/`
**in-place** (never bind-mounts, never copies) and writes only to
`runs/...`. A `_assert_safe_out_path()` guard explicitly refuses to
write into any path containing `/data/cohort_<x>_*/src/benchmark/` (=
the agent-visible `/questions:ro` mount). This makes oracle-leakage
into the SAC mount set structurally impossible regardless of how the
operator passes `--out`.

### Per-cohort scoring (this PR)

| Cohort | Scoring | Status |
|---|---|---|
| A (corebench) | 95% prediction interval (numeric), case-insensitive (string), set-equality (list) — mirrors upstream `evaluations.py` in stdlib | landed |
| B (bixbench) | `str_verifier` (case-insensitive + numeric-string normalization), `range_verifier` (parse `(lo,hi)`); `llm_verifier` PENDING | landed (modulo LLM hook) |
| C (biomysterybench) | `answer_rubric` is free-text → PENDING (needs LLM interpretation) | landed (PENDING-only) |

Cohort B's 83 `llm_verifier` records and cohort C's 5 `answer_rubric`
records emit `STATUS_PENDING` entries that already carry the agent's
answer + the oracle's rubric/ideal. A follow-up PR adds an LLM scorer
that backfills those records in-place; the summary aggregator works
unchanged. The exact insertion points are tagged with
`# FOLLOW-UP PR (LLM-scorer) hook:` in `verify.py`.

## Node rotation

The project's Spartan compute allocation rotates over time (`bm198` →
`bm043` → `bm001`). Past pinning lived in `runtime/spartan/*` and
`containers/build.sh`, both of which have been removed in the
2026-05-24 cleanup. Once the SAC-from-SAC launch mechanism is
specified, this section is rewritten with its node-resolver
convention.

## Adding a new cohort

1. Pick a letter (next free A-Z) and a slug.
2. Land the upstream data via `scripts/cohorts/<letter>_<slug>/dataset/`
   (mirror cohort A or B as the closest analog).
3. Build the masked benchmark variant under
   `data/cohort_<letter>_<slug>/src/benchmark/` (do NOT mount the
   raw upstream that carries the answer field).
4. Drop the capsule list at `scripts/cohorts/<letter>_<slug>/capsules.txt`.
5. The launch wiring (which manifest format, which script generates
   per-capsule SAC specs from the cohort layout) is pending the
   SAC-from-SAC mechanism — see "Launch mechanism" above. Cohort
   A/B/C are end-to-end-runnable on the dataset / mask / verifier
   axes today; the launch axis is being rewritten.
