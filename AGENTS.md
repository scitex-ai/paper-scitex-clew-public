# AGENTS.md — paper-scitex-clew

Read this before working on this repository. It records the project's direction so it is not lost
between sessions. It is for agents working ON the project; it is never given to solver agents
(solver-facing material lives under `scripts/harness/` and must stay general — see "Leak hygiene").

## What the paper contributes

SciTeX records **input → executable → output triplets unconsciously**, as a side effect of tools
researchers already use (`@stx.session`, `stx.io`, figrecipe, stats, scholar, writer), and
**scitex-clew traces a manuscript claim back to a minimal DAG** instead of piles of logs.
Generation is now cheap; verification is the bottleneck. Clew establishes provenance (this result
came from this code and data, unchanged), not correctness.

Benchmark task performance (capsule accuracy) is NOT the contribution — it is only a no-harm check.

## Primary experiments

| ID | Question | Measure |
|---|---|---|
| E1 | Are triplets captured without extra effort? | recall / precision of Clew records vs an independent syscall trace (strace); explicit Clew calls = 0 |
| E2 | Is the claim back-trace a minimal DAG? | sufficiency (re-running only the slice reproduces the claim), minimality (node ablation), size vs full logs |
| E3 | Is the trace faithful under faults? | detection/localisation of planted faults (altered input, stale output, wrong-script binding) |
| E4 | Is the minimal DAG readable? | fault-finding time/accuracy, minimal DAG vs raw logs (humans and agents) |
| E5 | Is it cheap? | runtime/storage overhead; verification cost scales with the slice, not the project |

Every agent-arm comparison needs a **manipulation check**: did the arm actually write SciTeX-form
code (sessions, stx.io, registered claims, `clew verify --strict`)? Passive skills alone have been
observed to change nothing; a general project rule plus preloaded skills does.

## Direction: co-develop the tools and the experiments, then prove generalization by time-split

We deliberately improve the SciTeX packages AND run experiments at the same time. This is not the
textbook ML protocol, but it is necessary to push the scientific boundary in the AI era. Validity is
decided at the end by a **time-split** test:

1. **Develop freely.** Capsules, toy projects and real projects are development material for finding
   failures. Many similar capsules exist, so consuming them for development is fine.
2. **Every fix is general and dataset-blind.** A fix must be justified by a real-world use case and
   tested in its own package without benchmark data. Never tune packages, skills, prompts or
   AGENTS.md to a particular task. Whoever writes a fix should not see task ids or answers.
3. **Freeze at a date T.** Release and pin every SciTeX package version, skill, AGENTS.md, runner,
   metric and threshold, timestamped. The freeze is the pre-registration.
4. **Test only on post-T material.** Papers, capsules and datasets published after T, and real
   projects started after T. Nothing tuned before T can have seen them.
5. **Report the gap** between development material and post-T material, and keep the release
   trajectory (version → failure class fixed) as data.

## Working rules

- **SciTeX is under active development.** Treat earlier notes, docs, skills and card comments as
  hints; verify against `origin/develop` (the most advanced branch) and live commands.
- **Fixes go into the owning package and are released**, never as per-task patches in this repo's
  harness. Lint rules belong to the package whose API they enforce (e.g. raw file I/O → scitex-io's
  plugin; the scitex-dev linter is the dispatcher).
- **Agent runs (any arm, any harness) run inside a container** with their own interpreter; never run
  auto-approving agents on the host. Record the agent-side `which python` and package versions per run.
- **Use a private store for experiments**, never the fleet store.
- **Leak hygiene:** nothing given to the solver may contain benchmark names, capsule ids,
  dataset-specific paths, or answer-shaped text (`make check-leaks`).
- **Track work in scitex-cards** (project `paper-scitex-clew`).
- **Mechanical rules:** [docs/ENFORCEMENT.md](docs/ENFORCEMENT.md) maps each rule to its check and level.
  Run `make check` before opening a PR. Store-touching make targets refuse the fleet store, and
  held-out paths are in `config/heldout_paths.txt`.
