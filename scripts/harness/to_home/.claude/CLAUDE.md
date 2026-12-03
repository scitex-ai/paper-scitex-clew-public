# Cohort solver — SciTeX method delivery (paper-side, via @-import)
#
# WHY THIS FILE EXISTS (2026-07-03 skill-delivery fix):
#   Claude Code does NOT auto-load skills materialized under
#   $HOME/.claude/skills in the cohort solver — a solver boot showed
#   skillCount=10 with `scitexification` absent. So staging the skill
#   files (PR #148) is necessary but not sufficient: the solver never
#   sees the method unless something pulls it into context.
#
#   DESIGN DECISION (operator): the PAPER side owns skill delivery. We
#   deliver the scitexification METHOD by @-importing the staged skill
#   files here, in the agent's own to_home/.claude/CLAUDE.md. Claude
#   Code inlines every `@`-import into the agent's context at load time.
#   SAC just materializes to_home verbatim (host / to_home/.claude/... ->
#   $HOME/.claude/...) — it carries NO skill logic. This CLAUDE.md lands
#   at $HOME/.claude/CLAUDE.md, so a relative `@skills/...` path resolves
#   to $HOME/.claude/skills/... — exactly where the files are staged.
#
# This file is purely ADDITIVE. It does not change existing to_home
# materialization (hooks/, settings.local.json, skills/).
#
# The skills/ dir is NOT tracked: scripts/harness/stage_skills.py copies
# each skill from its INSTALLED package at launch time (no stale copies).

## Scitexification — the method the solver must apply

You are a SciTeX cohort solver. When you translate existing code (a
script, notebook, small repo, or paper supplement) into SciTeX form,
follow the scitexification method inlined below. Read the SKILL.md
entry point first (5-stage translation arc), then the playbook for the
core method detail.

@skills/scitexification/SKILL.md
@skills/scitexification/00_playbook.md

The FULL scitexification skill — including its deeper numbered topic
chapters — is staged at `~/.claude/skills/scitexification/`. Read those
chapters from disk when you need per-topic depth; the SKILL.md above
points into them.

## Companion package skills (entry points only)

The four package companions supply the API knowledge scitexification
relies on. Their entry-point SKILL.md files are inlined below so you
know these tools exist; each one's full skill (deeper chapters) is
staged alongside it under `~/.claude/skills/<name>/` for on-demand
reading.

@skills/scitex-session/SKILL.md
@skills/scitex-io/SKILL.md
@skills/scitex-clew/SKILL.md
@skills/figrecipe/SKILL.md
