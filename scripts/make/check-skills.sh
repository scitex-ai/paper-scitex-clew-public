#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/make/check-skills.sh
#
# Cohort-A experiment runbook helper — CHECK the boot-log skill set.
#
# Thin wrapper for `make check-skills`. Parses a scitex-arm capsule's
# newest Claude Code session transcript and reports whether the
# `scitexification` skill made it into the EFFECTIVE loaded-skill set
# at session boot (the `isInitial` `skill_listing` attachment, which
# carries `skillCount` + a `names` array of the skills actually loaded).
#
# This catches the silent failure mode where the scitex arm runs but
# the scitexification skill never loaded, so it behaves like the plain
# baseline and the paired comparison is invalid.
#
# It reads the session jsonl only (host-side, read-only) — nothing is
# submitted or mutated.
#
# Usage:
#   bash scripts/make/check-skills.sh [CAPSULE_ID]
#     CAPSULE_ID   optional; default = newest capsule dir under
#                  runs/<ARM>/ that has a session transcript.
#
# Env overrides:
#   RUNS_ROOT   default: runs
#   ARM         default: cohort_a_scitex
#   SKILL       default: scitexification

set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-$(cd "${SELF_DIR}/../.." && pwd)}"

RUNS_ROOT="${RUNS_ROOT:-runs}"
ARM="${ARM:-cohort_a_scitex}"
SKILL="${SKILL:-scitexification}"
CAPSULE="${1:-}"

ARM_DIR="${ROOT}/${RUNS_ROOT}/${ARM}"
if [ ! -d "${ARM_DIR}" ]; then
    echo "[check-skills] FATAL: arm dir not found: ${ARM_DIR}" >&2
    exit 1
fi

# Resolve the newest session transcript. If a capsule id was given,
# scope to it; otherwise scan every capsule under the arm and pick the
# most-recently-modified *.jsonl under */sessions/*/.
if [ -n "${CAPSULE}" ]; then
    GLOB_ROOT="${ARM_DIR}/${CAPSULE}"
else
    GLOB_ROOT="${ARM_DIR}"
fi

JSONL="$(find "${GLOB_ROOT}" -type f -name '*.jsonl' -path '*/sessions/*' \
    -printf '%T@ %p\n' 2>/dev/null | sort -nr | head -1 | cut -d' ' -f2-)"

if [ -z "${JSONL}" ]; then
    echo "[check-skills] FATAL: no session *.jsonl under ${GLOB_ROOT}/*/sessions/" >&2
    exit 1
fi

echo "[check-skills] arm=${ARM} skill=${SKILL}"
echo "[check-skills] transcript=${JSONL}"

SKILL="${SKILL}" python3 - "${JSONL}" <<'PY'
import json, os, sys

path = sys.argv[1]
want = os.environ["SKILL"]


def find_skill_listing(obj):
    """Recursively locate the isInitial skill_listing attachment."""
    if isinstance(obj, dict):
        if obj.get("type") == "skill_listing" and obj.get("isInitial"):
            return obj
        for v in obj.values():
            hit = find_skill_listing(v)
            if hit is not None:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = find_skill_listing(v)
            if hit is not None:
                return hit
    return None


listing = None
with open(path) as fh:
    for line in fh:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        listing = find_skill_listing(rec)
        if listing is not None:
            break

if listing is None:
    print("[check-skills] FAIL: no isInitial skill_listing attachment found "
          "in this transcript (cannot confirm the loaded-skill set).")
    sys.exit(2)

names = listing.get("names") or []
count = listing.get("skillCount", len(names))
loaded = want in names
print(f"[check-skills] boot skillCount={count}")
if loaded:
    print(f"[check-skills] PASS: '{want}' IS in the effective loaded-skill set.")
    sys.exit(0)
else:
    print(f"[check-skills] FAIL: '{want}' is NOT in the effective loaded-skill "
          f"set ({count} skills loaded). The scitex arm did not load the "
          f"scitexification skill for this capsule.")
    sys.exit(1)
PY

# EOF
