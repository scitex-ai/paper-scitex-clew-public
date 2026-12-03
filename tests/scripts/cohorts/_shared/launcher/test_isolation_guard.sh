#!/bin/bash
# Tests for scripts/cohorts/_shared/launcher/_isolation_guard.sh.
#
# Real subprocess + PATH manipulation; no mocks. Drives the guard
# function in a child bash with a controlled PATH so we can:
#   (a) confirm it FAILS LOUD when `apptainer` or `sac` is absent
#   (b) confirm it succeeds when both stubs are on PATH
#
# Invoked by tests/scripts/cohorts/_shared/launcher/test_isolation_guard.py
# (pytest-driven so it joins the standard suite).

set -u

GUARD="$(cd "$(dirname "$0")/../../../../../scripts/cohorts/_shared/launcher" && pwd)/_isolation_guard.sh"

if [ ! -f "${GUARD}" ]; then
    echo "FATAL: helper missing at ${GUARD}" >&2
    exit 99
fi

case "${1:-}" in
    pass)
        # PATH already restricted by caller to include only the stub-bin.
        # shellcheck source=../../../../../scripts/cohorts/_shared/launcher/_isolation_guard.sh
        source "${GUARD}"
        clew_assert_isolation_tools
        exit $?
        ;;
    fail)
        # Same; the caller has pruned apptainer (and/or sac) from PATH.
        # shellcheck source=../../../../../scripts/cohorts/_shared/launcher/_isolation_guard.sh
        source "${GUARD}"
        clew_assert_isolation_tools
        exit $?
        ;;
    *)
        echo "usage: $0 {pass|fail}" >&2
        exit 99
        ;;
esac

# EOF
