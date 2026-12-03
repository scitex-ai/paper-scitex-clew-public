# Solver image on scitex-session 0.6.0 + scitex-clew 0.32.0: E2 probes, tests, storage (2026-11-19) — DEVELOPMENT

**Status: DEVELOPMENT material, not a result.** Continuation of
[`2026-11-19-rebuild-clew031.md`](2026-11-19-rebuild-clew031.md).

## What changed

Both releases stop repeating the per-run package provenance. That is the install source,
fingerprint and edited files of every imported distribution, and it is identical for every run in
one environment.

- **scitex-session 0.6.0** writes it once per environment to
  `<project>/.scitex/session/environments/<sha256>.json`. The run record holds
  `package_provenance_ref` instead.
- **scitex-clew 0.32.0** (scitex-clew#220, release #221, promote #222, tag `v0.32.0`) does the
  same in the store. It keeps one `environments` row per provenance set, keyed by the SHA-256 of
  the canonical JSON (the same scheme and hash as the session). Run rows reference that row.
  - Reads resolve the reference, so slices and the `ENV_NOT_REPRODUCIBLE` check are unchanged.
  - Rows written before the change still read.
  - The schema change is additive.

## Image

| | 0.31.0 image | session 0.6.0 + clew 0.32.0 image (`image.lock.json`) |
|---|---|---|
| image | `solver-676c59930cc5.sif` | **`solver-34d44d1f7ce4.sif`** |
| image sha256 | `fe6c2bf0e53f26b3…` | **`84d7ff8d3702680a11aa8de4d13dc21908f1a609012631cd543d1879bd825805`** |
| lock sha256 | `c8ef50436b07bbd0…` | `b456766787205cd4cf94dd0aad9ce6404f27be27c458c8ae45697433d3a841d2` |
| base | SAC v0.39.3 `dfc74acd…` | same base, reused with `--base` |
| scitex-clew / scitex-session | 0.31.0 / 0.5.1 | **0.32.0 / 0.6.0** |
| scitex / io / dev / logging / sdk / ui | 2.30.8 / 0.6.2 / 0.63.0 / 0.2.5 / 0.3.24 / 0.23.1 | unchanged |
| launch-time `assert_env` | PASS | **PASS**, all 7 checks (driver's own `probe_image` + `assert_env`) |
| `.pyc` in site-packages | 29 312 / 29 563 `.py` | 29 319 / 29 570 `.py`. The 251 without `.pyc` are 250 in `pip/` plus the known dead `scitex_core` module, as before |

- **Lock diff.** `agent-lock.txt` and `requirements-dev.lock` each change only the two pins
  (`scitex-clew` 0.31.0 → 0.32.0, `scitex-session` 0.5.1 → 0.6.0). The only other line is a
  `# via scitex-session` annotation under `pyyaml==6.0.3`, a dependency session 0.6.0 adds and
  the lock already pinned.
- **Versions inside the SIF.** `clew --version` gives 0.32.0; `scitex_session.__version__` gives
  0.6.0.
- **Pinned test venv.** `/scratch/ywatanabe/paper-scitex-clew-runs/test-venv/3fcc577acb03`
  (keyed by the new `requirements-dev.lock`) has clew 0.32.0 and session 0.6.0.

## Probes (`make e2-probes`)

Out-root: `/scratch/ywatanabe/paper-scitex-clew-runs/e2-probes-session060-clew032/`.

- **All 15 probes PASS.** E1 pooled R / P is 1.00 / 1.00 on every probe.
  - `verify --strict` exits 0, except `external_missing` (22) and `killed_run` (18). Both are
    the expected exit codes.
  - E2 is sufficient on every probe except those two, which are insufficient by design.
- **Minimality** `all` is 40/41 = 0.98 on L0, L1 and L2, the same as on 0.31.0.
- **Slice/raw bytes rose (median 0.0284 → 0.115).** The slices did not change; the raw
  denominator shrank, because session run directories no longer carry the provenance inline
  (below). The "no inputs" column moves for the same reason (0.0272 → 0.111). The two
  columns that exclude run directories ("no run dirs", "neither") stay at 1. Files ratios are
  unchanged (0.5 / 1 / 0.333 / 1).

## Storage

**Run directories (scitex-session), per session, measured in the probe workdirs.**

| | 0.31.0 image | new image |
|---|---|---|
| script probes (one run dir) | 35.5–36.8 KB | 7.9–9.3 KB |
| notebook probes | 45.0–45.7 KB | 10.0–10.8 KB |
| environment file, once per project | — | 14.2 KB (script probes) / 17.2 KB (notebook probes) |

**Store (scitex-clew), per extra session.** Measured inside each image with the image's own
stack:
- the real `collect_run_metadata` record (74 distributions, 16.9 KB of provenance JSON);
- driven through `on_session_start` / `on_session_close`;
- 1 vs 11 sessions, each in a fresh private database (port 55999);
- script: the scratch `measure_store.py`, run via `measure_in_sif.sh`.

| per extra session | 0.31.0 image | new image |
|---|---|---|
| `runs_rows.metadata` | 19.7 KB | 3.0 KB |
| `runs_oplog.payload` | 44.1 KB | 7.1 KB |
| total relation size, all tables (8 KB page granular) | ~48 KB | ~22 KB |
| once per environment | — | 15.9 KB row + 17.9 KB oplog |

0.31.0 wrote the provenance three times per session: in the row, in the opening put's oplog
entry, and in the close-time merge's oplog entry.

## Tests

- `make test` (pinned venv, `TMPDIR=/scratch/ywatanabe/paper-scitex-clew-runs/t`): **1623
  passed, 23 skipped**.
- The one test that pins the stack (`test_lock_pins_current_clew_postgres_stack`) was updated to
  0.32.0 / 0.6.0. It was the only failure before that update.

## clew 0.32.0 release checks

- **clew suite** on the branch, against private PostgreSQL: 2686 passed and 3 failed before the
  fix. The fix kept `add_run`'s strict JSON, so non-serialisable start metadata still raises.
  After it, the affected observer, db and env-requirements tests pass (334/334). CI on all three
  PRs is green on the head commits.
- **PyPI smoke.** A fresh venv with `scitex-clew==0.32.0` + `scitex-session==0.6.0` installed
  from the index (site-packages, not source). 36/36 env tests pass with no skips, covering:
  - `not_from_index`;
  - `content_differs` (the E2 patched-rebuild case);
  - `edited_after_install` / `edited_here`;
  - `verify --strict` → 23 `ENV_NOT_REPRODUCIBLE` through the store;
  - the new environment-store tests.
