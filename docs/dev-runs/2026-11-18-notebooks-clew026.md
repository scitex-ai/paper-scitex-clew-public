# Notebook provenance: clew 0.26.0 / session 0.4.0 / io 0.6.2 (2026-11-18): DEVELOPMENT material

**Status: development material, not a result.** No LLM runs. The probes are synthetic and deterministic and have n = 1 per probe. They are the same probes as in [`2026-11-18-regress-clew025-notebooks.md`](2026-11-18-regress-clew025-notebooks.md). Benchmark run data was not read.

## Stack

| | value |
|---|---|
| image | `solver-a881ba710932.sif` |
| image sha256 | `995f530fe9a01e5ea475747f1cc7da3cf4e2168dad1917814f1e8f51c8a03695` |
| lock sha256 | `7ca8f1f88eeb6703b047ff3859fe0313df219a13cb3190dace272d4ca8f1b663` |
| base | SAC v0.39.3 base, sha256 `dfc74acd…` (unchanged, reused with `--base`) |
| clew / session / io / dev / scitex | **0.26.0** / **0.4.0** / **0.6.2** / 0.63.0 / 2.30.8 |
| new transitive | scitex-context 0.1.5 (io 0.6.2), nbclient 0.11.0 |

What changed in the packages:

- **scitex-session 0.4.0** (session#77, PR #78) makes `@session` work inside a Jupyter kernel.
  - The kernel's own argv is not parsed as the analysis CLI. Under `%run`, the script's argv is.
  - Cells and `%run` scripts are told apart.
  - The notebook is resolved in this order: `$SCITEX_NOTEBOOK_PATH`, then VS Code / Jupyter globals, then the launcher's command line (accepted only if it contains the executing cell), then a Jupyter-server query.
  - An in-cell session uses the notebook as its script, which sets the project root and `<notebook>_out/`.
  - `entry` records the path, how it was found, the invocation, a code-cell hash (`ipynb-code-v1`), and the executed-cell history.
  - Two further fixes:
    - after a session closes in a kernel, the original streams are restored;
    - session ids no longer depend on the seeded global RNG.
- **scitex-clew 0.26.0** (clew#199, PR #200):
  - The notebook is recorded as a code input of the run, identified by its code cells. A `%run` script is also recorded as an input.
  - Slices carry a re-execution recipe (`reruns`), which is `python -m scitex_clew execute-notebook <nb> --cwd <recorded cwd>`.
  - `clew rerun` replays in-cell notebook runs.
- **scitex-io 0.6.2** (io#197): headless kernels save to `<notebook>_out/`, using the same resolution order as the session.

Instrument change (general, not specific to any probe): `_e2.run_step` makes the sufficiency re-execution run a slice run's recipe when it has one. Otherwise it replays the recorded argv as before. A kernel's argv is not a command line.

`make test` gives 1461 passed and 23 skipped, after updating the lock-pin assertion to the new pins.

## Probes (`make e2-probes`, image above)

`/scratch/ywatanabe/paper-scitex-clew-runs/e2-probes-clew026/`. The table comes from `python -m scripts._batch_eval probes-table`.

| probe | steps | verify --strict rc | E1 recall | E1 precision | E1 ext recall | E1 ext precision | E1 pooled R / P | E2 sufficient | checks | result |
|---|---|---|---|---|---|---|---|---|---|---|
| dash_c | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| exec_code | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| external_input | 1/1 | 0 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 / 1.00 | 1/1 | all hold | PASS |
| external_missing | 2/2 | 22 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 / 1.00 | 0/1 (expected) | all hold | PASS |
| **nb_plain_read** | 1/1 | 0 | 0.00 | 0.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | **PASS** |
| **nb_plain_read_argvreset** | 1/1 | 0 | 0.00 | 0.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | **PASS** |
| **nb_run_script** | 1/1 | 0 | n/a | 0.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | **PASS** |
| **nb_stxio** | 1/1 | 0 | 0.00 | 0.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | **PASS** |
| **nb_stxio_argvreset** | 1/1 | 0 | 0.00 | 0.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | **PASS** |
| nonvcs_layout | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| rundir_claim | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| symlinks | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |
| third_party | 1/1 | 0 | 1.00 | 1.00 | n/a | n/a | 1.00 / 1.00 | 1/1 | all hold | PASS |

All 13 probes PASS. In clew 0.25.0 the five notebook probes failed.

### Notebook probes

- **Recorded:** for `nb_stxio` and `nb_plain_read`, a `@session` called in a cell now runs (no `SystemExit`). The run's root is `/work/project`, and the store has its run and claim (`verify --strict` returns 0).
- **Slice contents:** every notebook probe's level-1 slice holds the notebook (`ipynb-code-v1:` hash) and its inputs. `nb_run_script` also holds the `%run` script, which was the gap in the earlier run.
- **E2:** the slices are sufficient (1/1). The harness re-executes the notebook through the slice's recipe, reproduces the target hash and the claim value, and does not touch the kernel's argv.
- **Per-unit E1 scores:** the 0.00 entries in the table above came from how the instrument named runs, not from clew. They are fixed in the follow-up below. The pooled (path, role) score is **1.00 / 1.00** on all five notebook probes. In clew 0.25.0 it was 0.75 / 1.00 on `nb_run_script` and undefined on the others.

## Follow-up: per-run E1 attribution for kernels (instrument fix)

**Root cause.** The kernel was never in a separate process tree. `strace -f` follows it: `python -m nbconvert` (pid 24) vforks the kernel `python -m ipykernel_launcher` (pid 25), and the parser already gives a child its parent's unit. The real problem was naming. The truth set named a unit only after a *project script on the command line*. `python -m nbconvert … notebooks/plain.ipynb` has none (`-m`), so the whole tree, kernel included, fell under `<no-project-script>`. Clew filed the same accesses under the notebook. Every item was therefore counted as both missed and extra.

**Fix** (`scripts/_capture_recall/_launch.py`). The rule reads only the command line and the trace, never clew's store:

1. A project program opens its own unit, as before. This now includes a `-m` module that resolves inside the project.
2. A *project document executed by an out-of-project launcher* opens a unit for that document. Three conditions must all hold:
   - the process is not already inside a project run;
   - it runs out-of-project code (`-m nbconvert`, `papermill`, a `#!python` console script);
   - it hands code to a *worker*, meaning a non-shell interpreter below it that names no project program (the kernel).

   The unit is the first command-line operand that is a project file this same process *read* before writing it. The kernel inherits that unit.

   The worker condition keeps tools that only read a project file outside any run, so they cannot merge their reads into a real session unit. Examples are `scitex-dev lint s.py` and `pip install -r requirements.txt`.

`_batch_eval._e1` now also treats a notebook unit whose code cells use `@session` as a session unit. The tests in `tests/scripts/test_capture_recall_launch.py` are all real strace runs:
- a project script whose child process does the reads;
- an out-of-project launcher plus worker given a document;
- the same launcher called inside a project run;
- a reader with no worker;
- `-m` and `-c`;
- a real `nbconvert --execute` kernel.

**Per-run E1 before and after** (same image and stack). Before: `e2-probes-clew026/`. After: `/scratch/ywatanabe/paper-scitex-clew-runs/e2-probes-e1launch/`. All 13 probes PASS in both runs.

| probe | before R / P | after R / P | pooled R / P (both) |
|---|---|---|---|
| dash_c | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| exec_code | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| external_input | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| external_missing | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| nb_plain_read | 0.00 / 0.00 | **1.00 / 0.80** | 1.00 / 1.00 |
| nb_plain_read_argvreset | 0.00 / 0.00 | **1.00 / 0.80** | 1.00 / 1.00 |
| nb_run_script | n/a / 0.00 | n/a / 0.00 | 1.00 / 1.00 |
| nb_stxio | 0.00 / 0.00 | **1.00 / 0.80** | 1.00 / 1.00 |
| nb_stxio_argvreset | 0.00 / 0.00 | **1.00 / 0.80** | 1.00 / 1.00 |
| nonvcs_layout | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| rundir_claim | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| symlinks | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| third_party | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |

What the remaining gaps are (development observations):

- **Precision 0.80 on the four in-cell notebook probes.** Each has one extra item: clew records the notebook under *both* `script` and `input` roles. The OS sees the notebook as the program, so its role is `script`, the same rule that applies to a `.py` script. For `.py` scripts clew records `script` only. This double role is a genuine clew-side inconsistency, and the instrument now exposes it. Recall is 1.00.
- **`nb_run_script` stays 0.00.** The probe runs `%run scripts/compute.py` inside the kernel, which is in-process with no exec boundary. The OS sees one run, `driver.ipynb`. Clew records a session of `compute.py` with the driver as an input. Both sides hold the same four (path, role) facts, so pooled is 1.00 / 1.00. They disagree only on the run's name, and strace cannot split an in-process nested run. This is listed as a known limitation in `docs/study-plans/e1-capture-recall.md`.

## Reading (development observations)

- Notebooks move from the open class to PASS on the probes. Both the in-cell and the `%run` cases record the notebook as code and re-execute from the slice.
- The seven non-notebook probes and `nonvcs_layout` show no regression.
- Not covered by these probes: interactive JupyterLab sessions, where the notebook is resolved from `$JPY_SESSION_NAME` / `__session__`. The scitex-session tests exercise that path with a real kernel, but these probes do not. Out-of-order execution is recorded in `entry.executed_in_order` but is not replayed. The recipe executes the notebook top to bottom.
