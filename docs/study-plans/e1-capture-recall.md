# E1 — capture recall/precision of Clew against an OS trace (PLANNED)

Status of this document: **planned method plus instrument**. The instrument
(`scripts/_capture_recall/`) and its tests exist; no paper-grade E1
measurement has been run yet. Toy numbers in the PR are instrument
validation, not a result.

## Question

SciTeX claims to record input → executable → output triplets without the
researcher asking. How much of what a run *actually* touched does Clew
record (recall), and how much of what Clew records did the run actually
touch in that role (precision)?

## Truth set

The truth set comes from the OS, not from SciTeX: the same run executed
under `strace -f -y` (syscalls `open[at[2]]`, `creat`, `rename[at[2]]`,
`unlink[at]`, `execve[at]`, `chdir`, `fchdir`, `clone[3]`, `[v]fork`). An item
is `(unit, path, role)`:

- **unit** — the project program a process subtree executed, read off the
  `execve` command line (`scripts/_capture_recall/_launch.py`): an
  interpreter's script argument, a `-m` module that resolves inside the
  project, or a project binary. A process outside any project run that
  executes out-of-project code (`python -m nbconvert --execute nb.ipynb`,
  `papermill`, a `#!python` console script) and hands code to a *worker* (a
  non-shell interpreter below it naming no project program, e.g. the Jupyter
  kernel) runs the *project document it was given*: the first command-line
  operand that is a project file the same process read before writing it.
  Tools that only read a project file and spawn no worker (`scitex-dev lint
  s.py`, `pip install -r requirements.txt`) stay outside any run. Children
  inherit their parent's unit, so a pipeline traced as one command still
  yields per-step sets that line up with Clew sessions, and a Jupyter
  kernel's accesses belong to the notebook it executes. Inside a project
  run, a launcher stays part of that run.
- **path** — `realpath`, so symlinks (e.g. `symlink_from_cwd=True`) compare
  equal to their targets.
- **role** — `script` for the unit's own script; `output` for any open with
  `O_WRONLY|O_RDWR|O_CREAT|O_TRUNC` or `creat`, moved to its final name by
  `rename` (atomic tmp+rename) and dropped by `unlink` (temporary file);
  `input` for a read-only open that happens *before* the unit's first write
  of that path (the io layer reads its own outputs back to hash them; those
  read-backs are not inputs).

Relative paths resolve against per-pid cwd (`chdir`/`fchdir`, inherited over
`clone`); `-y` fd annotations are used when present. Failed syscalls,
`O_DIRECTORY`/`O_PATH` opens and directories are dropped.

## Exclusion rules

Outside the project root only a READ can be a truth item: an *external
input*, which scitex-clew records since 0.24.0. Writes there are never
outputs (`outside-project-output`) and scripts there never units. An outside
read counts unless the external-input boundary clew documents (skill
`16_unconscious-capture`) excludes it; the instrument re-implements that
boundary from the documentation in `scripts/_capture_recall/_external.py`
(clew is not imported, so the check stays independent): the interpreter
prefix of every executed Python, `site-/dist-packages`, `__pycache__`,
`*.py`/`*.pyc`, directories of imported packages (an `__init__` read in the
trace), `/proc /sys /dev /etc /usr /lib* /bin /sbin /boot /run /var /snap
/nix /opt` (+ macOS `/System /Library /private`), the temp dir,
`$SCITEX_DIR`, hidden dot-paths not on the project's own path, and
directories/non-regular files (a path missing at scoring time is kept: the
kernel let the run open it). `SCITEX_CLEW_EXTERNAL_INCLUDE` lifts the built-in
exclusions under its prefixes, `SCITEX_CLEW_EXTERNAL_EXCLUDE` always wins,
`SCITEX_CLEW_EXTERNAL_CAPTURE=0` drops all external items. Each exclusion is
reported as `external-<rule>`.

Applied after classification, each reported with its rule in the JSON:
`/proc`, `/dev`, `/sys`; `__pycache__`, `*.pyc`;
`site-packages`, `dist-packages`, `.venv`; `.git`; `.scitex/` (tool state,
including Clew's project id); session bookkeeping
the session directory `*_out/{RUNNING,FINISHED_*}/<sid>` itself and its
`CONFIGS/` and `logs/` subtrees. Extra fnmatch patterns
via `--ignore` must be prespecified before a measurement is scored.

## Metrics

`recall = |T ∩ R| / |T|`, `precision = |T ∩ R| / |R|`, with T the truth set
and R Clew's records (`clew.run(sid).files` for the sessions created during
the traced run). A hit requires unit, path and role to agree. Reported overall,
per role and per scope (`project`: under the root; `external`: outside it),
with a per-item table (`RECORDED` / `MISSED` / `EXTRA`) and a
reason for every miss and extra (role mismatch, recorded under another run,
excluded from truth, not accessed). Every report carries the versions, the
strace version, the Clew project scope and the store DSN.

## Known limitations

- **mmap / memory-mapped reads** after an `open` are seen as the open only;
  reads through an fd inherited from elsewhere are not attributed.
- **Network I/O** (HTTP downloads, database rows) is invisible to a file
  trace and is not in T.
- **Writes by subprocesses** are attributed to the parent's unit; if a
  subprocess runs a *project* script it opens its own unit, which Clew may
  not model as a session (counted as that unit's misses).
- **In-memory only** data flow (objects passed in a notebook kernel, caches)
  has no file event and is not in T; nor are `stat`/`access`-only checks.
- O_RDWR opens are counted as writes, not as read+write.
- The same script run twice inside one trace merges into one unit.
- `python -c` and shell commands have no program unit
  (`<no-project-script>`); a top-level out-of-project tool that is given a
  project *data* file AND spawns a Python worker names its run after that
  file, which a command line cannot tell from a program document.
- **In-process nested runs** (`%run script.py` in a kernel, `runpy`,
  `exec(open(...).read())`) have no exec boundary: the OS sees them as part
  of the launching run, while Clew may record a session of the inner
  script. Per-unit scores then disagree on the run's name; the pooled
  (path, role) score is the comparable measure for them.

## Running inside apptainer capsule runs

strace must be the **tracer-parent** of the measured process, so the wrapper
runs *inside* the container: `apptainer exec <sif> python -m
scripts._capture_recall --project /work --cmd "python scripts/x.py" --out
/work/e1/report.json`, not `strace apptainer exec …` (which would trace the
runtime's setuid/namespace helpers and lose children across the
user-namespace boundary). strace is present in the SAC base SIF; `ptrace`
must be permitted (default for unprivileged apptainer; check
`kernel.yama.ptrace_scope` ≤ 1 on the host). The capsule's store DSN is
passed via `--dsn`/`SCITEX_STORE_DSN`, and the instrument only reads it.

When the run already recorded its own log (the containerised runner,
`scripts/_runner --trace`, writes `strace.log` with the same flags and
syscall set), score it on the host instead of re-tracing:
`python -m scripts._capture_recall --project <out>/workdir --strace-log
<out>/strace.log --path-map /work/project=<out>/workdir --out report.json
--dsn <run store>`. The log and the Clew store both hold in-container paths;
`--path-map` rewrites them (longest prefix, per path component) before
canonicalisation, and every other parsing rule is unchanged. With
`--strace-log` the scored sessions are all sessions of the project's Clew
scope (a run store holds one run) or those named by `--session`.
