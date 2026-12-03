# Ops agents: simple repository tasks on sealed SAC agents

Route a simple, single-repository task (an ignore-file line, a one-file lint
fix, a dependency floor, a small test-infrastructure migration with a model
fix to copy) to a Hermes agent on OpenCode Go instead of a Claude agent.
Routing rule: card `route-simple-tasks-to-opencode-sac-agents-20261127`.

```bash
python -m scripts._ops.launch_ops jobs.yaml --keys OPENCODE_GO_API_KEY_03,OPENCODE_GO_API_KEY_04 --parallel 4
python -m scripts._ops.publish OWNER/REPO develop chore/topic REVIEWED_ROOT msg.txt 'ops-oc-01|agent@scitex.ai' FILE... --expect-base SHA
```

`jobs.yaml` is a list of `{ident, project, task, out, budget_s}`. `project`
is an export of the base branch (`git archive BASE | tar -x`), `task` the task
text (state every rule the repository enforces, e.g. where a new test file
must live), `ident` the agent's scitex-cards identity.

## Seal (unchanged from the solver run)

Each job is `scripts._sac_runner._driver.run("A0", ..., prompt=, spec_patch=,
name_prefix=, model_key=)`. The patch (`_jobs.ops_patch`) only relabels the run
and adds identity env (`SCITEX_CARDS_AGENT_ID`, git author/committer); it can
change existing fields and merge into `apptainer.env`, nothing else. So every
ops run keeps `specs/solver.base.yaml`'s seal:

| property | value |
|---|---|
| egress | `spec.sandbox.egress.allow`: opencode.ai, pypi.org, files.pythonhosted.org (blocked attempts logged) |
| secrets | `secret_scope: capsule`, ONE model key (`--keys`, round-robin per job), no GitHub/cards credential |
| isolation | group `solver` (jail), fresh per-run home/overlay, comms and a2a denied, private SAC state store |
| authority | the agent commits only in its own linked worktree; nobody inside can push or merge |

## Review, then publish

Per job `out/` holds the driver's artifacts plus `changes.json` (change set
without caches and `DONE`), `changes.diff` and `ops_result.json` (time, tokens,
the agent's DONE report). Review the diff, fix what the task text got wrong,
then publish the reviewed tree with `scripts._ops.publish` (one commit on a new
branch, authored by the agent identity, refused if the base moved) and open the
PR. Merge only correct, CI-green, trivially safe changes.
