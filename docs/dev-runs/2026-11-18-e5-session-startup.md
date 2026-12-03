# E5 follow-up: scitex-session start-up cost (2026-11-18) — DEVELOPMENT

**Status: DEVELOPMENT material, not a result.** Follow-up to finding 4 of
`2026-11-18-e5-cost.md` ("~6 s start-up per session without Clew"). Package
fixes are released; the solver image is NOT rebuilt here, so the E5 tables in
`2026-11-18-e5-cost.md` still describe the pinned image `solver-a881ba710932`.

## Root causes (profiled: `-X importtime` + cProfile of a do-nothing `@session` script)

Measured in the pinned solver SIF (clew stubbed with the E5 `noclew` shim) and
in a plain venv installed from the same `agent-lock.txt`.

| cause | cost | fix |
|---|---|---|
| `print_header` slept `sleep(1)` twice | 2.0 s | removed (scitex-session 0.5.1) |
| the image ships no `.pyc`; the SIF is read-only, so every process recompiles every module it imports | ~2.4 s in the image | `solver.def`: `uv pip install --compile-bytecode` (this PR) |
| `import scitex_str` imported pandas + xarray | 0.45 s (venv) – 1.6 s (image, uncompiled) | scitex-str 0.1.14 |
| env capture `getattr(module, "__file__")` and `inspect.getmodule` over `sys.modules` EXECUTED lazy modules and moved-module aliases (the `figrecipe ... has moved to` warnings in every step log; also playwright, python-docx) | ~0.6 s | read module `__dict__` without hooks (0.5.1) |
| `inspect.stack()`, distribution index + METADATA parsed at start and close, `Path.resolve()` per module | ~0.8 s | frame walk; index reused at close unless a `sys.path` dir changed; caches (0.5.1) |
| `--help` epilog built every run | ~0.4 s | built only when help is shown (0.5.1) |
| per-file stats of `package_provenance` (session 0.5.0) on squashfs/FUSE | 0.44 s | 8 threads (0.5.1) |

What is recorded is unchanged: the `_PROVENANCE` of a before/after run has the
same keys and an empty `capture_errors`; `packages` differs only by the
distributions that are no longer imported at all (pandas, xarray, pyarrow,
playwright, python-docx, ...).

## Timings (median of 7–9, same host, trivial `@session` script)

| where | condition | before | after |
|---|---|---|---|
| plain venv (lock) | clew stubbed | 3.44 s (session develop 204101b) | 0.82 s (0.5.1 + str 0.1.14) |
| plain venv (lock) | clew 0.26.0, private PG | 4.02 s | 1.87 s |
| solver SIF | clew stubbed, image as built | 6.89 s (session 0.4.0) | 2.56 s (0.5.1 + str 0.1.14 on `PYTHONPATH`) |
| solver SIF | clew stubbed, with `.pyc` (= `--compile-bytecode`) | 4.54 s | 1.67 s |

Floors: `python -c pass` 0.011 s (venv), 0.21 s (SIF incl. container start).
In the venv, Clew's own start/close adds ~1.0 s (`full` − stubbed); that is
scitex-clew's cost, not addressed here.

## What re-running E5 needs

The harness takes the image from `image.lock.json`; it has no per-run package
pinning. Re-measuring E5 overhead on the new versions needs a rebuilt image:

1. `scripts/solver_image/agent-requirements.in`: `scitex-session==0.5.1`;
   `agent-overrides.txt`: `scitex-session==0.5.1`, `scitex-str>=0.1.14`
   (this PR).
2. `solver.def`: `--compile-bytecode` (this PR).
3. `bash scripts/solver_image/build.sh --lock-only`, then the full build, and
   commit the new `agent-lock.txt` + `image.lock.json`.
4. `make e5-cost` (overhead) against the new image.

scitex-core 0.2.8's `dt/_normalize_timestamp.py` (finding 6) is a dead module
with a SyntaxError; `uv --compile-bytecode` skips it without failing. It
leaves the lock once scitex-db releases its develop branch, which already
dropped the unused `scitex-core` dependency (card
`scitex-db-release-drops-retired-scitex-core-20261118`; the scitex-core repo is
archived).
