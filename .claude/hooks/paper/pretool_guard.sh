#!/bin/bash
# Claude Code PreToolUse wrapper for this repository's agent-runtime guards.
#
#   pretool_guard.sh heldout   block access to held-out cohort material
#   pretool_guard.sh store     block store-opening Bash commands on a non-private DSN
#
# The decision logic and its tests live in scripts/_enforce/_hook.py
# (tests/scripts/test_enforcement.py); this file only locates the repo and
# forwards the event on stdin. Exit 2 = block (stderr is shown to the agent).
# Registered in .claude/settings.json. Rule map: docs/ENFORCEMENT.md.
set -u
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$REPO" || exit 0
exec python3 -m scripts._enforce hook "$1"
