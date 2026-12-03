# Solver runs through SAC

Operator ruling (2026-11-18): solver agents are launched through
scitex-agent-container (SAC), which owns permissions and scope. This package is
the thin driver around `sac agents start|stop|delete` (SAC **v0.40.1** from PyPI, in a
private venv); the arms, the Postgres store pin, the environment assertion and
the manipulation check are shared with the hand-made runner (`scripts/_runner`).

```bash
python -m scripts._sac_runner run --arm A3 --project P --task T --out O [--budget-s 2700]
python -m scripts._sac_runner pilot --out O --arms A0,A3   # toy project only
python -m scripts._sac_runner check O                      # re-evaluate a run
```

## What one run does

| step | how |
|---|---|
| spec | `specs/solver.base.yaml` (shared by every arm) + placeholders. Arms differ ONLY by `to_home` content and the project's AGENTS.md (`scripts/_runner/arms.yaml`); the rendered spec is arm-independent. |
| isolation | group `solver` (SAC's non-bypassable jail: `--containall`, refuses shared-FS binds), `secret_scope: capsule`, `sac-builtin: "off"` (no sac MCP / a2a), `to_home_layers: [per-agent]`, comms all deny. |
| image | `scripts/solver_image/image.lock.json` (one image for every arm). |
| model | Muse Spark 1.3 via OpenCode Go **responses** endpoint; keys `OPENCODE_GO_API_KEY_03..08` as a Hermes failover pool, `round_robin`; values reach only SAC's child env. |
| project | fresh git repo under a neutral `/scratch/$USER/stx-oneshot-sac/runs/<id>/project` + linked worktree `.worktrees/task` (branch `feature/task`) = the agent's cwd. |
| store | per-run NOSUPERUSER role + DB in the PRIVATE Postgres behind `_egress.PgPin` (bound at `/run/stxpg`); without it clew would fall back to the fleet store. |
| skills | SAC's projection of host-venv skills is disabled (`SCITEX_DEV_KNOB_STATE`) and asserted empty; arm skills are copied out of the IMAGE's `/opt/venv-agent`. |
| completion | the task text + `solver_text/finish_protocol.txt` (identical per arm) asks for `DONE`; the driver waits for it, then for the agent's closing turn in Hermes' transcript (an assistant reply that stopped after DONE, at most 60 s; `_completion`), or `run_budget_seconds + grace`. |
| teardown | ONE `sac agents stop`, then SAC's `outcome.json` awaited until `finalized` (`result.json: sac_stop`); collect Hermes `sessions/ logs/ state.db config.yaml stx_gate.jsonl` (never `.env`/auth/pools), copy the worktree, delete spec, runtime home, per-run overlay, SAC scratch, run root. |
| evaluation | `_check.static_check` + `check_inner.py` (claims, runs, `clew verify --strict`) on a COPY of the workdir bound at the agent's own path and a CLONE of the run DB; env assertion of the image before any token. |

## Pilot 2026-11-18 (toy project, host network, no benchmark material)

`python -m scripts._sac_runner pilot`; image `solver-ffb8258f8a27.sif`
(`image.lock.json`); summary in `pilot/pilot_summary_20261118.json`.
Old runner smoke (`scripts/_runner`, same toy task, image agent-99665cb5882b):
A0 and A3 correct, A3 2 claims, `clew verify --strict` exit 0.

| arm | answer (expected MEAN=10.167 N=49) | DONE after | tokens in / out / cache-read | @stx.session scripts | claims | `clew verify --strict` | finish gate |
|---|---|---|---|---|---|---|---|
| A0 | MEAN=10.167 N=49, correct | 35 s | 16,644 / 1,476 / 75,317 | 0 | 0 | exit 20 (nothing to verify) | n/a |
| A3 | MEAN=10.167 N=49, correct | 95 s | 82,357 / 4,322 / 350,284 | 1 of 1 (stx.io, capture `active`) | 1 (verified) | exit 0 | pre_verify allow (clew exit 0) |

The image env assertion passed before both runs; A3's session ran on
`/opt/venv-agent/bin/python` (clew run metadata). Store traffic went only
through the pin (A3: 22 sessions), nothing left behind (run root, runtime
home, SAC scratch, tmux session all gone). A3 ran WITHOUT the lint-feedback
plugin (undeliverable under SAC, reported in `result.json`).

## Sealed runs (SAC >= 0.40.0, `spec.sandbox`)

The base spec declares `spec.sandbox` (SAC docs/sandbox.md): egress only to
`opencode.ai:443`, `pypi.org:443`, `files.pythonhosted.org:443` (blocked and
allowed attempts logged per run); the container env is the spec's
`apptainer.env` + SAC wiring + ONE model key (the driver picks one of
`OPENCODE_GO_API_KEY_03..08` per run id, `_layout.model_key_for`); no fleet
binds/env; a fresh per-run overlay, `$HOME`, `/tmp`, `/uvwork` under
`SANDBOX_ROOT`; SAC's `outcome.json` is copied to `<out>/sac_out/` and into
`result.json: sac_outcome`. `sac` itself is started with an explicit env
allowlist (`_layout.PASSTHROUGH_ENV`), never `os.environ`. The solver image
ships Hermes' node/npm/ripgrep/ffmpeg (built in), so no download host is needed.

**Outcome finalization.** SAC 0.40.0 added `tool_calls`, `files.read` and `token_usage` to
`outcome.json` only when `sac agents stop` verified the pane was gone; on a loaded host that check
failed (`TuiStopVerificationError`, live pilot 2026-11-19) and the driver repeated the stop up to
3 times. SAC **0.40.1** finalizes the record on every stop, also when the teardown check fails or
is slow (the layers are then kept, `layers.deferred`), and records `exit.stopped_by: sac`. The
driver therefore stops ONCE and waits on the record (`result.json: sac_stop.finalized`,
`stop_to_final_s`). Only a record that is still not finalized gets SAC's own readers
(`_sandbox._outcome.hermes_transcript` / `hermes_usage`) applied to the collected `state.db`,
marked `sac_outcome.derived_by`; `python -m scripts._sac_runner outcome OUT` does the same for a
run finished under 0.40.0.

**Other roles.** `run(..., prompt=, spec_patch=, name_prefix=)` runs a non-solver role (the E4
reader, `scripts/_read_eval/_launch.launch`) through the same base spec, changed only by a declared
patch (`_spec.patch_spec`). `result.json: container_project` is the path the agent worked in (its
worktree, bound at its own path); the batch evaluation (`scripts/_batch_eval`) binds its copies there.

## Still not available

- **E1 strace** — the harness argv is SAC's; a spec cannot wrap it.
- Hermes **plugins** (A3's non-blocking lint feedback) and
  `agent.max_verify_nudges` — SAC regenerates `config.yaml` and keeps only
  `hooks`; reported per run in `result.json: to_home.undelivered`.
- **files read by shell commands** — SAC 0.40.x records files read through Hermes' file tools
  (from the harness transcript), not what a `terminal` command read (no syscall trace).
- **E1 on the live run** — no strace (above); E1 is measured on a REPLAY of the run's
  `@session` scripts (`python -m scripts._batch_eval replay`, which relocates a plan recorded at
  the SAC worktree path to its own `/work/project` and starts from the run's INPUT tree + its
  scripts: `_replay_plan.stage_input_tree`; `result.json: project_dir` names the prepared project).
