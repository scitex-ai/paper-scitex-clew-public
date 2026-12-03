#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/cohorts/_shared/launcher/verify_gate_available.sh
#
# PRE-RUN VERIFY for the submission gate (submission-gate PR, 2026-07-04;
# refined per scitex-dev, the gate owner).
#
# Fail-loud guard: assert that the cohort's ENFORCE-SET is a SUBSET of the
# checks `scitex-dev gate --stage=pre-submission --list` actually registers.
# I.e. EVERY id the cohort ENFORCES (per-arm gate.enforce) must be loadable
# in this env — otherwise the gate would be silently HALF-ENFORCED (an
# enforced check whose leaf package isn't installed simply never registers
# and never blocks). Run this in the EXACT env the gate will run in — the
# solver SIF: `apptainer exec <sif> bash verify_gate_available.sh`.
#
# The required set is the UNION of both arms' enforce lists, read from
# scripts/cohorts/_shared/gate_config/{scitex,plain}.yaml — so it
# AUTO-ADAPTS if the enforce lists change and needs zero edits when the
# hooks framework reclassifies advisory infra checks. Notably
# `gate-workdir-present` is NOT required: it is advisory infra (not in any
# enforce list), so a future drop/reclassification of it does not trip this
# guard.
#
# Exit 0 = every enforced id is registered. Exit non-zero = abort the launch.
#
# Usage:
#   bash verify_gate_available.sh
#   GATE_CMD="/opt/venv-sac/bin/scitex-dev" bash verify_gate_available.sh
#
# Override the required set explicitly with CLEW_GATE_REQUIRED_CHECKS
# (space/comma separated) to bypass the gate_config-derived union.

set -euo pipefail

GATE_CMD="${GATE_CMD:-scitex-dev}"
STAGE="pre-submission"
SELF_DIR="${BASH_SOURCE[0]%/*}"
GATE_CONFIG_DIR="${CLEW_GATE_CONFIG_DIR:-${SELF_DIR}/../gate_config}"
PYTHON="${GATE_CMD_PY:-python3}"

if ! command -v "${GATE_CMD}" >/dev/null 2>&1; then
    echo "[verify-gate] FATAL: gate CLI '${GATE_CMD}' not on PATH." >&2
    echo "[verify-gate]   Install scitex-dev (>=0.26.0) + scitex-clew + scitex-dataset" >&2
    echo "[verify-gate]   into this env (see scripts/cohorts/_shared/agent_helpers/requirements-gate.txt)." >&2
    echo "[verify-gate]   To launch a baseline-style run WITHOUT the gate, set CLEW_SUBMIT_GATE=0 CLEW_GATE_REQUIRED=0." >&2
    exit 3
fi

echo "[verify-gate] ${GATE_CMD} gate --stage=${STAGE} --list --json"
LIST_JSON="$("${GATE_CMD}" gate --stage="${STAGE}" --list --json 2>/dev/null || true)"
if [ -z "${LIST_JSON}" ]; then
    echo "[verify-gate] FATAL: '${GATE_CMD} gate --stage=${STAGE} --list --json' produced no output." >&2
    exit 4
fi

# The required set = CLEW_GATE_REQUIRED_CHECKS override, else the UNION of
# every arm's gate.enforce (read from gate_config/*.yaml). Assert it is a
# SUBSET of the registered --list ids. stdlib-only (no PyYAML dependency):
# the gate_config files carry the enforce ids as the only YAML list items.
# The --list JSON is passed via env (CLEW_LIST_JSON) — stdin is the heredoc
# script, so it can't also carry the list.
CLEW_LIST_JSON="${LIST_JSON}" "${PYTHON}" - \
    "${CLEW_GATE_REQUIRED_CHECKS:-}" "${GATE_CONFIG_DIR}" <<'PY'
import glob, json, os, re, sys

override = sys.argv[1].replace(",", " ").split()
config_dir = sys.argv[2]


def _enforce_ids_from(path):
    ids = []
    in_enforce = False
    for raw in open(path, encoding="utf-8"):
        stripped = raw.strip()
        if re.match(r"^enforce\s*:", stripped):
            in_enforce = True
            continue
        m = re.match(r"^-\s+(\S+)", stripped)
        if in_enforce and m:
            ids.append(m.group(1))
            continue
        # a non-list, non-blank, non-comment line ends the enforce block
        if in_enforce and stripped and not stripped.startswith("#") \
                and not stripped.startswith("-"):
            in_enforce = False
    return ids


if override:
    required = set(override)
    source = "CLEW_GATE_REQUIRED_CHECKS override"
else:
    required = set()
    for f in sorted(glob.glob(os.path.join(config_dir, "*.yaml"))):
        required.update(_enforce_ids_from(f))
    source = f"union of {config_dir}/*.yaml enforce lists"

data = json.loads(os.environ.get("CLEW_LIST_JSON", "") or "[]")
listed = {c.get("id") for c in data} if isinstance(data, list) else set()

print("[verify-gate] registered checks:")
for cid in sorted(listed):
    print(f"  - {cid}")
print(f"[verify-gate] required enforce-set ({source}): {sorted(required)}")

if not required:
    print("[verify-gate] WARN: could not derive any required enforce ids "
          "(no gate_config/*.yaml?) — nothing to assert.", file=sys.stderr)
    sys.exit(0)

missing = sorted(required - listed)
if missing:
    print(f"[verify-gate] FATAL: enforced gate check(s) NOT registered: {missing}",
          file=sys.stderr)
    print("[verify-gate]   The owning leaf package(s) are not installed in the "
          "same env as scitex-dev, so the gate would be HALF-ENFORCED.", file=sys.stderr)
    print("[verify-gate]   Fix: install scitex-clew / scitex-dataset alongside "
          "scitex-dev (requirements-gate.txt). Aborting launch.", file=sys.stderr)
    sys.exit(5)
print("[verify-gate] OK: every enforced check is registered "
      "(enforce-set is a subset of --list).")
PY
