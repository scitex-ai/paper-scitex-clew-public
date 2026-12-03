# ADR-0002: Oracle directory convention (`$SCITEX_ORACLES_ROOT/<cohort>/`)

- **Status**: Accepted (2026-05-23)
- **Related PRs**: #41 (cohort A), #42 (cohort B), #43 (cohort C)
- **Supersedes**: —

## Context

The core thesis of the SciTeX+Clew paper is that requiring every claim to
back-propagate through a Clew DAG to source data prevents hallucination.
For the evaluation to mean anything, the agent must demonstrably not have
access to the oracle. Honor-system "the prompt told it not to read the
answer" — what the v0 fleet ran on — leaves the answer reachable at the
OS layer; suspect 45/46 and 21/23 numbers in earlier internal runs are
plausibly explained by exactly this leak.

Concretely, upstream-with-answers artifacts sat in
`/work/data/cohort_*/src/{benchmark,capsules}/`:

- Cohort A: `core_train.json` / `core_test.json` (with answer values),
  plus `benchmark.py`, `evaluations.py`, `benchmark_prompts.json`,
  notebooks — all on the project FS, all mountable by the SAC scaffold.
- Cohort B: `BixBench.jsonl` (205 records with `answer` / `ideal` /
  `result` / `distractors`).
- Cohort C: `problems.csv` / `problems.parquet` (with `answer_rubric`).

Commit `fb30022` had attempted to fix the cohort-A leak by mutating
answer values to `null` in-place inside the tracked JSONs. This violated
the "bytes are pristine vs. upstream" reproducibility guarantee and left
the scoring code and reference harness in the agent-visible mount.

## Decision

Adopt a single, project-wide convention:

```
${SCITEX_ORACLES_ROOT:-$HOME/.scitex/oracles}/<cohort_slug>/
```

- Directory permissions `0700` (owner-only).
- **Bytes are pristine** — no in-place mask modification. The mask
  scripts read from the oracle and write masked derivatives to
  `data/cohort_*/src/benchmark/`. PR #41 explicitly undid `fb30022`'s
  in-place mutation by relocating the originals.
- The SAC / runner mount set NEVER includes the oracle path; the
  mount-discipline guard rejects oracle-shaped paths (`FORBIDDEN_HOST_SUBSTRINGS`
  in `_shared/sac/generate_specs.py` and `_shared/runner/sbatch_wrapper.sh`).
- A regression test (`TestBenchmarkDirContainsOnlyMasked`,
  `TestCapsulesDirContainsNoOracleManifest`) fails the build if an
  oracle-shaped file re-appears under `data/`.

Per cohort, the oracle dir holds:

| Cohort | Oracle contents |
|---|---|
| A | `dataset/core_{train,test}.json`, `benchmark.py`, `evaluations.py`, `benchmark_prompts.json`, `*.ipynb` |
| B | `BixBench.jsonl` |
| C | `problems.csv`, `problems.parquet`, `README.md` |

## Alternatives considered

- **Prompt-only "don't read the answer"** (the v0 fleet's posture):
  rejected — the agent's filesystem view trivially exposes the answer;
  any model lapse leaks the eval.
- **In-place null-the-fields** (the `fb30022` posture for cohort A):
  rejected — violates byte-pristine reproducibility, leaves scoring code
  in the agent's mount, requires re-mutation every time upstream is
  re-fetched.
- **Per-cohort ad-hoc oracle paths**: rejected — drift; the
  mount-discipline guard would have to know N path patterns.

## Consequences

**Positive.**

- Structural isolation: the agent literally cannot reach the answer at
  the OS layer, regardless of model behavior. This is the foundation the
  paper's anti-hallucination claim rests on.
- Bytes are pristine — `md5` of the oracle copy matches a fresh upstream
  fetch, supporting auditability.
- Uniform mechanism across all 3 cohorts.

**Negative.**

- Operator now has a per-machine `$HOME/.scitex/oracles/` that must be
  populated on every new host. `make data` handles this end-to-end.
- The oracle path is per-host, which means runs are not strictly
  hermetic without the env var. Acceptable: oracle access is a
  privileged operator operation, not part of agent reproducibility.

## Notes

- See `docs/COHORT_LAYOUT.md` § "Oracle convention" for the operator-facing
  description.
- ADR-0007's `sbatch_wrapper.sh` re-enforces the same forbidden-host-substrings
  guard outside the SAC scaffold (since #48 bypasses SAC).
