# Regression on clew 0.25.0 / session 0.3.7, plus notebook probes (2026-11-18): DEVELOPMENT material

**Status: development material, not a result.** No LLM runs. The probes are synthetic and deterministic. The replay re-executes the batch-2 A3 agents' final scripts (see [`2026-11-18-e2-replay-new-stack.md`](2026-11-18-e2-replay-new-stack.md)). n = 3 per project, no inferential statistics.

## Stack

| | value |
|---|---|
| image | `solver-127607817bba.sif` |
| image sha256 | `30910bb144414c812c37d63bdb4f4d5bfba26e8f571271c4ccb007669d1d1f87` |
| lock sha256 | `55861110a544804774f30af527c2fe8ed023d2240585d73406ea594b2bd18e2d` |
| base | SAC v0.39.3 base, sha256 `dfc74acd…` (unchanged, reused with `--base`) |
| clew / session / io / dev / scitex | **0.25.0** / **0.3.7** / 0.6.0 / 0.63.0 / 2.30.8 |
| added | `nbconvert` 7.17.2 + `ipykernel` 7.4.0 (headless notebook execution; the image had no kernel) |

The pins live in `scripts/solver_image/agent-requirements.in` and `agent-overrides.txt`. `requirements-dev.lock` is recompiled from them (`make test-lock`), and `make test` is green (1459 passed, 23 skipped).

`make test` needed three test updates, all caused by the new pins:
- the lock-pin assertion;
- two `_capture_recall` toy tests that expected the raw `open()` of `data/notes.txt` as a "known miss". The toy project is not a VCS repository. With session 0.3.7 its root is the project, not `scripts/` (session#71), so the audit hook now records that read.

`Makefile test-env` now passes `uv venv --clear`. Before this change, a failed sync left a venv without `.synced`, and every later `make test` aborted on "venv already exists".

## Probes (`make e2-probes`, image above)

`/scratch/ywatanabe/paper-scitex-clew-runs/e2-probes-clew025-final/`; table from `python -m scripts._batch_eval probes-table`.

| probe | steps | verify --strict rc | E1 recall | E1 precision | E1 ext recall | E1 ext precision | E1 pooled R / P | E2 sufficient | checks | result |
|---|---|---|---|---|---|---|---|---|---|---|
| dash_c | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| exec_code | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| external_input | 1/1 | 0 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 / 1.00 | 1/1 | all hold | PASS |
| external_missing | 2/2 | 22 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 / 1.00 | 0/1 (expected) | all hold | PASS |
| rundir_claim | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| symlinks | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| third_party | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| **nonvcs_layout** (new) | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | **PASS** |
| **nb_run_script** (new) | 1/1 | 0 | n/a | 0.00 | n/a | n/a | 0.75 / 1.00 | 1/1 | FAILED: files_include | FAIL |
| **nb_stxio** (new) | 0/1 | 20 | n/a | n/a | n/a | n/a | n/a | 0/0 | FAILED: steps_ran, claims, … | FAIL |
| **nb_plain_read** (new) | 0/1 | 20 | n/a | n/a | n/a | n/a | n/a | 0/0 | FAILED: steps_ran, claims, … | FAIL |
| **nb_stxio_argvreset** (new) | 1/1 (no session in project) | 20 | n/a | n/a | n/a | n/a | n/a | 0/0 | FAILED: project_root, claims, … | FAIL |
| **nb_plain_read_argvreset** (new) | 1/1 (no session in project) | 20 | n/a | n/a | n/a | n/a | n/a | 0/0 | FAILED: project_root, claims, … | FAIL |

The notebook probes encode the CORRECT behaviour: the notebook is a code input, the root is the project, and the run is sufficient. They FAIL until the package gaps below are fixed. As a result `make e2-probes` exits non-zero by design. `PROBES="dash_c …"` selects a subset.

The 7 original probes PASS (7/7). E1 session-script recall and precision are 1.00 on all of them, including the in-project and external scopes of `external_input` / `external_missing`. The external precision is now 1.00 rather than the 0.67 of the earlier doc, because the E1 instrument's truth set includes external inputs since `docs(e1): external inputs in the truth set`.

**E1 pooled R / P** is new in this run. It counts (path, role) pairs and ignores which run each access is attributed to (see "Instrument changes").

### Non-VCS variant: `nonvcs_layout`

The project has `config/ data/ scripts/` and no `.git`. A `@session` script reads `config/PARAMS.yaml` (through `CONFIG`) and `data/x.csv` (through `stx.io.load`), then saves an output and registers a claim on it.
- Recorded `project_root = /work/project`, with `project_root_source = marker` and `project_root_marker = "scripts/ + config/"`.
- Both inputs are in the slice as in-project files (`external: false`), and `required_not_bundled` is empty.
- `verify --strict` rc 0, E1 1.00 / 1.00, E2 1/1 (hash and value match). **PASS.**

session#71 is fixed for this layout. The other probes are still staged as git repositories because a research project normally is one.

### Notebook probes (new class)

Every notebook runs headless as `python -m nbconvert --to notebook --execute --stdout <nb>` in the image, under strace, with network `none` and a fresh private store.

| probe | what the notebook does |
|---|---|
| `nb_stxio` | defines `@stx.session def main()` in a cell and calls `main()`. Reads `../config/PARAMS.yaml` and `../data/x.csv` with `stx.io.load`, saves the result with `stx.io.save`, registers a claim |
| `nb_run_script` | a single cell, `%run ../scripts/compute.py`, which runs a project `@session` script |
| `nb_plain_read` | like `nb_stxio`, but reads with `pandas.read_csv` and `open()` |
| `nb_stxio_argvreset`, `nb_plain_read_argvreset` | the same two notebooks with `sys.argv = sys.argv[:1]` in the first cell (a researcher's workaround for finding 1 below). These variants measure capture past that blocker |

#### What clew and session record

1. **A `@session` called in a cell exits.** `nb_stxio` and `nb_plain_read` fail with `SystemExit: 2`. The session's argparse reads the kernel's argv (`ipykernel_launcher.py: error: unrecognized arguments: -f /tmp/tmpXXXX.json --HistoryManager.hist_file=:memory:`). Nothing is recorded and the claim is never registered.
2. **With argv reset, the run is recorded under the wrong project.** The session runs, but its caller is the IPython cell file `/tmp/ipykernel_<pid>/<hash>.py`. The notebook check in `scitex_session._lifecycle._start` looks for `"ipython"` in the path, which misses `ipykernel_`. As a result:
   - the run directory is `/tmp/ipykernel_25/451043146_out/FINISHED_SUCCESS/<sid>-main/`;
   - the project root comes from `/tmp/ipykernel_25`;
   - every project input is reported as external. For `nb_stxio_argvreset`: "depends on 2 file(s) outside the project: /work/project/config/PARAMS.yaml, /work/project/data/x.csv";
   - from `/work/project`, the store lists no run and no claim (`verify --strict` → `NO_CLAIMS`, rc 20).

   The reads themselves ARE captured, including the plain `pandas.read_csv` and `open()` reads of `nb_plain_read_argvreset`. Only the root and the attribution are wrong.
3. **The notebook itself is never recorded.** Under `%run` (`nb_run_script`) the run records `entry.kind = "notebook"`, `script_path = scripts/compute.py`, `argv = ["../scripts/compute.py"]` and `cwd = /work/project/notebooks` (the kernel's cwd is the notebook's directory). The project root is right (`/work/project`, from git). There is no `notebook_path`, and `notebooks/driver.ipynb` is neither a code input nor in any slice level.
4. **Cell code** is not recorded in any probe. No probe shows a cell's source or a notebook hash in the record.

#### E1 vs strace

- `nb_run_script`: the strace instrument files every kernel access under its no-script unit, because the kernel is `python -m ipykernel_launcher`. Clew files the same accesses under `scripts/compute.py`. Per-unit E1 is therefore degenerate: session-script precision 0.00 and recall n/a, since every item counts as both missed and extra. Pooled over (path, role), recall is 3/4 and precision is 3/3. The single miss is `notebooks/driver.ipynb` (finding 3).
- The in-cell probes record nothing in the project's store, so E1 is undefined (findings 1 and 2).

#### E2: can the slice re-execute the notebook?

- `nb_run_script`: **sufficient 1/1.** The slice holds `scripts/compute.py` and `data/x.csv`. Re-running the recorded argv `python ../scripts/compute.py` from the recorded cwd `notebooks/` reproduces the target hash and value. This re-runs the `%run`'d script, not the notebook, which the slice does not name.
- The in-cell probes have no claim in the project's store, so there is nothing to slice. Even a correct in-cell record would carry the kernel's argv. The record holds no recipe that re-executes a notebook.

Filed:
- **scitex-ai/scitex-session#77**: kernel argv parsed as CLI; the cell temp file taken as the script (root, sdir and records under `/tmp/ipykernel_*`); the notebook never recorded. Includes a minimal reproduction verified on the host test venv: a non-VCS `config/ data/ notebooks/ scripts/` project. It shows `SystemExit: 2`, and with argv reset, the data file is "outside the project" and 0 runs are visible from the project.
- **scitex-ai/scitex-clew#199**: notebook-produced claims. The notebook is not a code input of the slice, and a run has no notebook re-execution recipe.

A side observation, with no cause established and so not filed separately: in kernel sessions, scitex-io logs loads and saves made inside the decorated `main()` as "outside any provenance scope". Both the in-cell and the `%run` probes show it. Script runs show it only for the session's own config load.

## Batch-2 replay on the new image

The method is unchanged (`python -m scripts._batch_eval replay …`, label `c025`; same 12 A3 runs and the same instruments). The table is `replay-table … --labels old new c025`:

| stack | clew / session | verify --strict pass | E1 session-script R / P | L1 sufficiency |
|---|---|---|---|---|
| old | 0.23.0 / 0.3.5 | 9/12 | 0.87 ± 0.15 / 0.95 ± 0.13 | 35/48 = 0.73 |
| new (earlier doc) | 0.24.2 / 0.3.6 | 9/12 | 0.92 ± 0.10 / 0.99 ± 0.03 | 40/49 = 0.82 |
| **c025** | **0.25.0 / 0.3.7** | **10/12** | 0.92 ± 0.10 / 0.99 ± 0.03 | **51/51 = 1.00** (+12 infeasible) |

Per project, `new` → `c025`:
- p1: 0/6 → **6/6** (+12 infeasible);
- p2: 6/9 → **9/9**;
- p3: 21/21 → 21/21;
- p4: 13/13 (+2 infeasible) → **15/15** (+0 infeasible), and `verify --strict` 2/3 → 3/3.

E1 is unchanged. Replay step outcomes are identical (41/53 exit 0).

The expectation was ≥ 40/49, and 51/51 meets it. What changed:
- **"File the code reads is not in the slice"** goes from 9 claims to 0. This is the in-project symlink class (#192). The slice now carries the links (clew 0.24.3+), and the sufficiency harness recreates them (`_inner.recreate_links`). That harness step was added during the 0.24.3 probe work, after the `new` replay, so the two causes are not separated here.
- **Run-directory claims** (#191): the 2 claims on p4 that were infeasible are now feasible and sufficient. The 2 extra feasible claims are why the denominator moves from 49 to 51.
- **12 claims stay infeasible**, all p1, for reasons outside any record: the hand-made `/tmp` state and the locally rebuilt package from the earlier doc. The replay cannot re-run them on any stack.
- Of the 12 runs, 2 still fail `verify --strict`: p1 r1 and r2 exit 11.

The new rerun-cwd guard (below) made no difference here. The single replay rerun with a non-root cwd (`code/`) already had files in that directory.

## Instrument changes (general, not probe-specific)

- `_inner.rerun`: the recorded cwd of a run is created in the sufficiency sandbox when no slice file lives there. A notebook kernel's cwd is the notebook's directory. Before this change, `nb_run_script`'s re-run crashed with `FileNotFoundError: /work/project/notebooks` before it started. An unstartable run (`OSError`) is now recorded as rc 127 instead of aborting the whole rerun.
- `_e1.pooled`: recall and precision over (path, role), ignoring the run attribution (`script` counts as code `input`). A Jupyter kernel has no script on its command line, so the per-unit scores cannot attribute its accesses. The pooled score is shown as a column of the probe table.
- `_probes.judge`: new expectations `project_root` (every run's recorded `project_root`) and `slice.required_not_bundled_max`.

## Reading (development observations)

- clew 0.25.0 / session 0.3.7 regress nothing on the probes. On batch-2 material they close the last record-side sufficiency failures (51/51 feasible claims).
- Non-VCS projects with a conventional layout now get the right root.
- Notebooks are the open class, and they are blocked at the session layer before Clew sees anything. A `@session` called inside a notebook either exits (kernel argv) or is filed under `/tmp/ipykernel_*`. `%run` of a project script works end to end (verify, E2 sufficient) but loses the notebook from the provenance.
- Batch 2's notebook-heavy project p1 now reproduces its 6 feasible claims. Its 12 unreplayable claims are state outside any record, not notebook capture.
