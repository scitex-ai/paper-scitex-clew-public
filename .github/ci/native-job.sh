#!/usr/bin/env bash
# Run one CI command in a curated, job-owned environment.
#
# The runner's ambient environment (GITHUB_TOKEN-adjacent variables, provider
# identities, the runner's real HOME and its config) never reaches the test
# suite: the command runs under `env -i` with only the variables listed here.
# Every piece of mutable state (HOME, TMPDIR, XDG dirs, matplotlib config,
# uv-managed Pythons) lives under $RUNNER_TEMP, which the runner discards.
#
# Mirrors scitex-clew/.github/ci/native-job.sh, minus its Postgres service
# state: the paper's tests need no database.
set -euo pipefail
: "${RUNNER_TEMP:?job-owned temporary directory required}"
[[ "$#" -gt 0 ]] || { echo '::error::native job command required'; exit 1; }

state="$RUNNER_TEMP/paper-ci"
mkdir -p "$state"/{home,tmp,xdg-config,xdg-cache,xdg-data,xdg-state,mpl,uv-python}
umask 022

context=(
  "PATH=${PATH:?}" "LANG=C.UTF-8" "LC_ALL=C.UTF-8"
  "RUNNER_TEMP=$RUNNER_TEMP"
  "HOME=$state/home" "TMPDIR=$state/tmp"
  "XDG_CONFIG_HOME=$state/xdg-config" "XDG_CACHE_HOME=$state/xdg-cache"
  "XDG_DATA_HOME=$state/xdg-data" "XDG_STATE_HOME=$state/xdg-state"
  "MPLBACKEND=Agg" "MPLCONFIGDIR=$state/mpl"
  "UV_PYTHON_INSTALL_DIR=$state/uv-python" "UV_NO_CONFIG=1"
  "PIP_NO_INPUT=1" "PYTHONDONTWRITEBYTECODE=1"
)
# setup-uv points the shared (cached) uv cache here; keep using it.
if [[ -n "${UV_CACHE_DIR-}" ]]; then context+=("UV_CACHE_DIR=$UV_CACHE_DIR"); fi
exec env -i "${context[@]}" "$@"
