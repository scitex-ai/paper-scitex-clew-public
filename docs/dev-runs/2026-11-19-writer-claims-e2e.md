# Writer → clew → live-paper, end to end (2026-11-19): DEVELOPMENT

**Status: DEVELOPMENT material, not a result.** This is one small synthetic
study. It checks that a manuscript claim registered through scitex-writer is
stored and verified by scitex-clew, and rendered by scitex-live-paper through
its provider-neutral contract with the clew evidence provider. There is no
statistic and no estimate.

## Setup

- **Builder.** `scripts/clew_demos/exp_10_writer_claims/run.sh <out>`. The
  project template sits next to it: two `@session` steps, three data CSVs,
  and `results.tex`. `register_claims.py` registers through
  `scitex_writer.claim.add` (two claims) and through the `writer_claim_add`
  MCP tool on a real `scitex-writer mcp start` over stdio (one claim). Every
  number is read from the pipeline output, never typed by hand.
- **Store.** The private Postgres only (`/run/user/1000/stxpg`, port 55999),
  in a fresh database per run.
- **PDF.** `\vclaim` macros are rendered by scitex-writer from the clew
  store, then typeset with pdflatex in writer's own texlive image
  (`scitex-writer containers install texlive`).

## Story and author decisions

| claim | how registered | locator | what happens |
|---|---|---|---|
| `acc_mean` | `sw.claim.add` | `/accuracy/mean` in metrics.json | unchanged |
| `n_subjects` | MCP `writer_claim_add` | `/n_subjects` in cohort.json | a late-enrolled participant (S21) is appended to the cohort data and step 2 re-runs |
| `acc_sd` | `sw.claim.add` | none (cites the human-readable report.txt) | allowed by the author |
| "45 minutes" | not registered | – | untagged text |

## Run

- **Environment.** A fresh Python 3.12 venv, `/scratch/ywatanabe/e2e-final/venv`. Every SciTeX
  package comes from PyPI and none is editable:

  | package | version |
  |---|---|
  | scitex-writer | 2.44.1 |
  | scitex-clew | 0.35.0 |
  | scitex-live-paper | 0.5.0 |
  | scitex-session | 0.6.1 |
  | scitex-io | 0.6.2 |
  | fastmcp | 4.2.2 |

  The full list is in `versions.txt`.
- **Store.** A fresh `writer_e2e_final2` database on the private Postgres.
- **Command.**
  ```
  PYTHON=/scratch/ywatanabe/e2e-final/venv/bin/python \
  SCITEX_STORE_DSN='postgresql:///writer_e2e_final2?host=/run/user/1000/stxpg&port=55999&user=ywatanabe' \
  scripts/clew_demos/exp_10_writer_claims/run.sh /scratch/ywatanabe/e2e-final/out
  ```
  `run.sh` exited 0. The two template steps find the study root through its
  `pyproject.toml` marker with `scitex_clew.project_root_info()`, not by counting directory
  levels. This is the repo's path gate. A first run with the counted form gave the same
  verdicts.
- **Artefacts.** `/scratch/ywatanabe/paper-scitex-clew-runs/2026-11-19-writer-claims-e2e/`:
  - `out/`: the study, `clew_verify.txt`, `pdf/`, `bundle/` and `site/`;
  - `shots/claims.png` and `shots/paper.png`;
  - `run.log`;
  - `versions.txt`.

## Results

**Registration.** All three claims registered with `success=True`. `acc_mean` and `acc_sd` went
through `sw.claim.add`, and `n_subjects` through the MCP tool `writer_claim_add` on a stdio
`scitex-writer mcp start`. Each claim is anchored at its `results.tex` line (L6, L7, L8).

**`clew verify`** exited 12 (HASH_MISMATCH). The non-zero exit is the point of the story; the
script records the exit code rather than hiding it.

| claim | clew status | why |
|---|---|---|
| `acc_mean` | OK | stated 0.8065, located value 0.8065, source hashes unchanged |
| `n_subjects` | HASH_MISMATCH | `cohort.json` changed after registration (S21 enrolled) |
| `acc_sd` | VALUE_UNCHECKED (warning, tolerated) | no locator, so there is no value to compare |

**PDF.** The three `\vclaim` values come from the clew store, typeset in writer's texlive image:
"accuracy was 0.8065 … comprised 20 participants … (SD 0.043)". The PDF still says 20 because
that is the value the author registered. The live paper flags it.

**Live paper** (provider `clew` 0.35.0, review packet 1.2.0, evidence report 1.2.0):

| state | count | claim |
|---|---|---|
| ✗ Not supported | 1 | `n_subjects` "20": source changed after registration. The source value is reported as **21** (`source.value`, new in contract 1.2.0). The minimal graph marks `cohort.json` as CHANGED. |
| ? Registered, not checkable | 1 | `acc_sd` "0.043": no locator, so the value is not checked. The minimal graph still links it to `report.txt` ← `01_score_accuracy` ← `scores.csv`. |
| ∅ No evidence graph | 0 | – |
| ✓ Supported by evidence | 1 | `acc_mean` "0.8065": the stated and source values are both 0.8065, and the sources are unchanged. |

The untagged sentence "Recording sessions lasted 45 minutes" gets no mark and no verdict.
`claims.png` shows the needs-inspection list (n_subjects ✗, acc_sd ?) above the supported claim
(acc_mean ✓). `paper.png` shows the three marks in the manuscript text, with the untagged sentence
unmarked.

**Difference from the rehearsal.** The rehearsal used editable installs, and there `acc_mean` was
"not supported" with ENV_NOT_REPRODUCIBLE. With released wheels it is OK. That verdict was about
the environment, not the claim.

## What this exercised, and what broke on the way

These are fixed and released:
- **scitex-clew 0.35.0** (#228):
  - writer's fields map to native claim columns (`value`, `source_keys`, `tolerance`,
    `metadata`);
  - `project_root=` is accepted on every claim call, and `project_root_info()` is public;
  - `add_claim` after `remove_claim` brings the row back;
  - `<`, `>`, `≤`, `≥` and `\le` are read as bounds;
  - the evidence adapter reports `source.value` (contract 1.2.0);
  - the default runtime export directory is git-ignored.
- **scitex-writer 2.44.1** (#506, #509; promoted to main in #508 and #510):
  - claims use clew's native columns, and the old envelope is still read;
  - claims are scoped with `project_root=`, with no `chdir`. A `.scitex/writer` workspace now
    resolves to the research project, not the template's own `pyproject.toml`;
  - `\vclaim` works in a real compile (single `#`, an id alias, `\DeclareRobustCommand`). Before
    this, the macro broke on a real compile;
  - clew exit codes 14–24 are reported by name.

  The 2.44.0 tag failed its release test gate and was not published. A test's fake `clew` used
  `#!/usr/bin/env python3` under a minimal `PATH`, and the release SIF has Python only in a venv.
  2.44.1 fixes this.

## Open

- scitex-writer installs scitex-clew only through the `all` and `dev` extras. A bare
  `pip install scitex-writer` gets a loud `ClewUnavailableError` with an install hint on the first
  claim call. This is the design from #502, but it is a step users can miss.
- scitex-live-paper maps clew's ENV_NOT_REPRODUCIBLE to "not supported". An environment problem
  then reads like a problem with the claim.
- On a busy host, `@session` start-up blocks in `os.sync()` (scitex-session / scitex-io).
