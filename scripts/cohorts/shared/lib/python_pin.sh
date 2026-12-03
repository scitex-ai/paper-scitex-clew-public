#!/bin/bash
# scripts/cohorts/shared/lib/python_pin.sh
#
# Source this from a cohort dataset script to pick the right Python:
#   . scripts/cohorts/shared/lib/python_pin.sh
# After sourcing, the variable $PY is set to an executable interpreter
# that has $REQUIRED_IMPORTS importable; or the script exits 1 with a
# pointer to `make env-bootstrap`.
#
# Selection priority (first hit wins):
#   1. $PY env var, if already set + executable
#   2. /opt/venv-agent/bin/python  — bm043 project-FS venv
#      (rationale: persisted across SAC SIF restarts because /opt/venv-agent
#       is a project-FS bind, not the read-only rootfs /opt)
#   3. $HOME/.venv/bin/python      — historical fallback (broken on bm043:
#      missing libpython3.11.so.1.0; tested here so we skip it if broken)
#   4. python3                     — last-resort system Python
#
# After selection, verifies that every name in $REQUIRED_IMPORTS
# (space-separated, set by the caller before sourcing) is importable.
# If not, prints an actionable error referencing `make env-bootstrap`
# and exits 1.
#
# Caller contract:
#   REQUIRED_IMPORTS="huggingface_hub datasets"
#   . scripts/cohorts/shared/lib/python_pin.sh

# Default to no required imports (just pick a Python).
REQUIRED_IMPORTS="${REQUIRED_IMPORTS:-}"

# Selection.
PY="${PY:-}"
if [ -z "$PY" ] || [ ! -x "$PY" ]; then
    PY=""
    for candidate in \
        /opt/venv-agent/bin/python \
        "$HOME/.venv/bin/python" \
        python3
    do
        # Resolve to a real executable path; test it can run -c.
        cand_path="$(command -v "$candidate" 2>/dev/null || true)"
        if [ -n "$cand_path" ] && [ -x "$cand_path" ] \
           && "$cand_path" -c 'import sys' >/dev/null 2>&1; then
            PY="$cand_path"
            break
        fi
    done
fi

if [ -z "$PY" ]; then
    echo "ERROR: no working Python found (tried \$PY, /opt/venv-agent, ~/.venv, python3)" >&2
    exit 1
fi

# Verify required imports.
if [ -n "$REQUIRED_IMPORTS" ]; then
    missing=""
    for mod in $REQUIRED_IMPORTS; do
        if ! "$PY" -c "import $mod" >/dev/null 2>&1; then
            missing="$missing $mod"
        fi
    done
    if [ -n "$missing" ]; then
        echo "ERROR: Python at $PY is missing required modules:$missing" >&2
        echo "       Run 'make env-bootstrap' from the repo root to install them." >&2
        echo "       (or 'PY=$PY pip install$missing' if you know what you're doing)" >&2
        exit 1
    fi
fi

export PY
# EOF
