#!/bin/bash
# scripts/bundle_run.sh
#
# Per-run materials bundle driver. Collects RICH PROVENANCE per cohort
# run (rendered DAG graph, raw claims, scores, prompts used, MODEL +
# scitex package versions) into a stable, timestamped path under
# ``runs/cohort_<x>/_bundles/<isotimestamp>/``.
#
# Usage (both flag forms supported):
#   scripts/bundle_run.sh --cohort A \
#       --runs-root /data/scratch/projects/punim0264/$USER/clew_runs/A
#   scripts/bundle_run.sh --cohort B            # uses default runs-root from env
#   scripts/bundle_run.sh A /data/.../clew_runs/A
#   scripts/bundle_run.sh B
#
# Optional flags:
#   --out PATH       Override the bundle output directory.
#   --arms A1 A2     Arm names (default: scitex plain).
#   --capsules LIST  Comma/newline list OR path to a capsule list file.
#   --no-score       Skip invoking scripts/calc_score.py.
#   --repo PATH      Repo root (default: $PAPER_SCITEX_CLEW_ROOT or
#                    ~/proj/paper-scitex-clew).
#
# Default --out:
#   ${PAPER_SCITEX_CLEW_ROOT:-/work}/runs/cohort_<x>/_bundles/<utctime>/
#
# Behaviour: idempotent (each invocation writes a NEW timestamped dir),
# read-only at the source, never crashes on missing optional deps
# (scitex_clew, vLLM probe, scorer).
#
# Prints ``BUNDLE_DIR=<path>`` on the LAST line of stdout.

set -uo pipefail

THIS_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$THIS_DIR/.." && pwd)"

# ---- defaults ------------------------------------------------------------
COHORT=""
RUNS_ROOT=""
OUT=""
ARMS=()
CAPSULES=""
NO_SCORE=0
REPO="${PAPER_SCITEX_CLEW_ROOT:-$REPO_ROOT}"

print_help() {
  sed -n '1,30p' "$0" | sed -n '/^#/p' | sed 's/^# \{0,1\}//'
}

# ---- arg parse -----------------------------------------------------------
# Two flag forms:
#   * named: --cohort X [--runs-root P] [--out P] [--arms a b] [--capsules ...]
#            [--no-score] [--repo P]
#   * positional: <cohort> [<runs_root>]

POS=()
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) print_help; exit 0 ;;
    --cohort)
      COHORT="${2:-}"; shift 2 || { echo "missing --cohort value" >&2; exit 2; } ;;
    --runs-root)
      RUNS_ROOT="${2:-}"; shift 2 || { echo "missing --runs-root value" >&2; exit 2; } ;;
    --out)
      OUT="${2:-}"; shift 2 || { echo "missing --out value" >&2; exit 2; } ;;
    --arms)
      shift
      while [ $# -gt 0 ] && [[ "$1" != --* ]]; do
        ARMS+=("$1"); shift
      done
      ;;
    --capsules)
      CAPSULES="${2:-}"; shift 2 || { echo "missing --capsules value" >&2; exit 2; } ;;
    --no-score)
      NO_SCORE=1; shift ;;
    --repo)
      REPO="${2:-}"; shift 2 || { echo "missing --repo value" >&2; exit 2; } ;;
    --) shift ;;
    *)
      POS+=("$1"); shift ;;
  esac
done

# Apply positional fallbacks (only when corresponding --flag was not given).
if [ -z "$COHORT" ] && [ "${#POS[@]}" -ge 1 ]; then
  COHORT="${POS[0]}"
fi
if [ -z "$RUNS_ROOT" ] && [ "${#POS[@]}" -ge 2 ]; then
  RUNS_ROOT="${POS[1]}"
fi

if [ -z "$COHORT" ]; then
  echo "ERROR: --cohort {A,B,C} is required (or pass it positionally)" >&2
  print_help
  exit 2
fi

case "$COHORT" in
  a|A) COHORT="A" ;;
  b|B) COHORT="B" ;;
  c|C) COHORT="C" ;;
  *) echo "ERROR: --cohort must be A, B or C (got: $COHORT)" >&2; exit 2 ;;
esac

# ---- resolve runs-root from env if still empty ---------------------------
if [ -z "$RUNS_ROOT" ]; then
  ENV_KEY="CLEW_RUNS_ROOT_${COHORT}"
  ENV_VAL="${!ENV_KEY:-}"
  if [ -n "$ENV_VAL" ]; then
    RUNS_ROOT="$ENV_VAL"
  else
    RUNS_ROOT="/data/scratch/projects/punim0264/ywatanabe/clew_runs/${COHORT}"
  fi
fi

# ---- assemble python invocation ------------------------------------------
PY="${BUNDLE_PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x "/opt/venv-agent/bin/python" ]; then
    PY="/opt/venv-agent/bin/python"
  else
    PY="$(command -v python3 || command -v python)"
  fi
fi
if [ -z "$PY" ]; then
  echo "ERROR: no python interpreter found (set BUNDLE_PYTHON)" >&2
  exit 2
fi

CMD=( "$PY" "$REPO_ROOT/scripts/_bundle/_bundle.py"
      --cohort "$COHORT"
      --runs-root "$RUNS_ROOT"
      --repo "$REPO" )

if [ -n "$OUT" ]; then
  CMD+=( --out "$OUT" )
fi
if [ "${#ARMS[@]}" -gt 0 ]; then
  CMD+=( --arms "${ARMS[@]}" )
fi
if [ -n "$CAPSULES" ]; then
  CMD+=( --capsules "$CAPSULES" )
fi
if [ "$NO_SCORE" -eq 1 ]; then
  CMD+=( --no-score )
fi

echo "[bundle_run] cohort=$COHORT runs_root=$RUNS_ROOT repo=$REPO"
echo "[bundle_run] cmd: ${CMD[*]}"

"${CMD[@]}"
RC=$?
exit "$RC"
