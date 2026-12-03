# ADR-0009: Python env bootstrap convention (`/opt/venv-agent` + shared selector)

- **Status**: Accepted (2026-05-23)
- **Related PRs**: #34

## Context

A scout subagent on `bm043` (2026-05-23) found that `make data-b` and
`make data-c` failed in phase 1 with:

```
ModuleNotFoundError: No module named 'huggingface_hub'
```

Root cause: the old PY-selection chain in each cohort's `download.sh`
was `$HOME/.venv/bin/python` then `python3` — neither resolved to an
interpreter with HF deps on `bm043`. Data happened to already be on
disk from a prior `bm198` prep session, but the *recipe* didn't
reproduce. This is exactly the reproducibility gap the operator flagged.

`/work/.venv` on bm043 was additionally broken (missing
`libpython3.11.so.1.0`), making the existing fallback chain a dead
trap.

## Decision

Introduce a sourced helper at
`scripts/cohorts/shared/lib/python_pin.sh`:

**Priority chain** (first hit wins):

1. `$PY` (operator override)
2. `/opt/venv-agent/bin/python` (bm043 venv where deps are installed)
3. `$HOME/.venv/bin/python` (legacy fallback for other hosts)
4. `python3` (last resort)

**Preflight**: the helper imports every module listed in
`$REQUIRED_IMPORTS` (space-separated). If any fails, it aborts with a
pointer to `make env-bootstrap` rather than letting downstream phases
hit `ModuleNotFoundError` cryptically.

**`make env-bootstrap`**: new Makefile target that pip-installs
`huggingface_hub` + `datasets` into whichever Python the selector
picks. `make data` depends on `env-bootstrap` so a one-command
from-zero `make data` works on bm043.

**Wired into**: cohort A `setup.sh` (with `REQUIRED_IMPORTS=""` for
consistency), cohort B `setup.sh` + `download.sh` (`REQUIRED_IMPORTS="huggingface_hub datasets"`),
cohort C `setup.sh` + `download.sh` (`REQUIRED_IMPORTS="huggingface_hub"`).

## Alternatives considered

- **Bake deps into the SAC SIF**: rejected — heavyweight rebuild for
  every dep bump; the SIF should not need to know about host-side
  dataset-prep deps.
- **Document operator-time bootstrap** (run `pip install ...` first):
  rejected — fragile, easy to forget, undermines `make data`
  reproducibility.
- **Per-cohort env management** (each cohort has its own venv): rejected
  — drift; same HF / datasets versions across cohorts is preferable.
- **Fix `/work/.venv`**: rejected — it is broken for unrelated
  reasons; depending on it is brittle. `/opt/venv-agent` is the right
  Spartan-side answer.

## Consequences

**Positive.**

- One command from zero on bm043: `make data` end-to-end.
- Selector is shared → cohorts can't drift on which Python they use.
- Preflight gives a clear, actionable error (with a `make
  env-bootstrap` pointer) instead of a `ModuleNotFoundError` stack
  trace.

**Negative.**

- The `/opt/venv-agent` path is bm043-specific (other hosts will hit
  the `$HOME/.venv` or `python3` fallback). Acceptable — the chain
  degrades gracefully and the operator can always override with `$PY`.

**Neutral.**

- `make env-bootstrap` mutates the system venv. This is in-scope on a
  per-machine Spartan compute node; would not be acceptable on a
  shared multi-user host.

## Notes

- Test coverage: `tests/scripts/cohorts/shared/lib/test_python_pin.py`
  (11 cases) — exercises the priority chain, preflight, error mode.
- The complementary PR #33 (hardcoded `/home/ywatanabe/...` path
  cleanup) was authored in parallel by a sibling subagent; the two PRs
  fix complementary reproducibility regressions surfaced by the same
  scout audit.
- bm043-end-to-end smoke: `make env-bootstrap` then
  `bash scripts/cohorts/b_bixbench/dataset/setup.sh` ran green at #34
  time.
