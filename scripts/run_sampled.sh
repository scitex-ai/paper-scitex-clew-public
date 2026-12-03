#!/bin/bash
# scripts/run_sampled.sh
#
# Fast sampled preliminary driver: pick K candidates per cohort (deterministic),
# run both arms via ``clew_solvers.sh``, then run ``calc_score.py`` to render
# the arm comparison.
#
# Usage:
#   scripts/run_sampled.sh --cohort A -k 3
#   scripts/run_sampled.sh --cohort C -k 5
#   scripts/run_sampled.sh --cohort A --capsules capsule-0238624,capsule-0851068
#   scripts/run_sampled.sh --cohort B -k 3 --no-score
#
# Behaviour:
# * Picks the first K entries from ``scripts/cohorts/<x>/capsules.txt`` that
#   also exist under ``data/cohort_<x>/src/capsules_extracted/``.  Per-cohort
#   skip-list filters known-bad capsules.
# * Calls ``scripts/clew_solvers.sh`` with the resolved capsule CSV for both
#   arms (``scitex`` and ``plain``).
# * After both arms finish (or if ``--no-score`` is passed, skip), invokes
#   ``python scripts/calc_score.py --cohort <X> --runs-root <runs-root>
#   --arms scitex plain --auto-discover --out <runs-root>/_arm_compare.json``
#   and tees the output.
#
# Defaults:
#   CLEW_RUNS_SCRATCH = /data/scratch/projects/punim0264/$USER  (plays nicely
#   with the operator's existing scratch layout).

set -uo pipefail

THIS_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$THIS_DIR/.." && pwd)"

# ---- defaults ------------------------------------------------------------
COHORT=""
K=3
CAPSULES_OVERRIDE=""
DO_SCORE=1

SCR_DEFAULT="/data/scratch/projects/punim0264/${USER:-unknown}"
CLEW_RUNS_SCRATCH="${CLEW_RUNS_SCRATCH:-$SCR_DEFAULT}"
export CLEW_RUNS_SCRATCH

# ---- arg parse -----------------------------------------------------------
print_help() {
  sed -n '1,30p' "$0" | sed -n '/^#/p' | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) print_help; exit 0 ;;
    --cohort)
      COHORT="${2:-}"; shift 2 || { echo "missing --cohort value" >&2; exit 2; } ;;
    -k|--k)
      K="${2:-}"; shift 2 || { echo "missing -k value" >&2; exit 2; } ;;
    --capsules)
      CAPSULES_OVERRIDE="${2:-}"; shift 2 || { echo "missing --capsules value" >&2; exit 2; } ;;
    --no-score)
      DO_SCORE=0; shift ;;
    *)
      echo "unknown arg: $1" >&2; print_help; exit 2 ;;
  esac
done

if [ -z "$COHORT" ]; then
  echo "ERROR: --cohort {A,B,C} is required" >&2
  print_help
  exit 2
fi

case "$COHORT" in
  A|B|C) ;;
  *) echo "ERROR: --cohort must be A, B or C (got: $COHORT)" >&2; exit 2 ;;
esac

# ---- cohort -> capsule-list dir + extract dir mapping --------------------
case "$COHORT" in
  A) CAP_LIST_DIR="a_corebench"; DATA_DIR="cohort_a_corebench" ;;
  B) CAP_LIST_DIR="b_bixbench";  DATA_DIR="cohort_b_bixbench" ;;
  C) CAP_LIST_DIR="c_biomysterybench"; DATA_DIR="cohort_c_biomysterybench" ;;
esac

CAP_LIST="$REPO_ROOT/scripts/cohorts/$CAP_LIST_DIR/capsules.txt"
EXTRACT_ROOT="$REPO_ROOT/data/$DATA_DIR/src/capsules_extracted"

# ---- skip-list -----------------------------------------------------------
# B: skip operator-triaged bad capsules (PR #58: str_verifier mislabel / 0%).
# A, C: no skips for now.
case "$COHORT" in
  B) SKIP_LIST=("bix-8" "bix-31" "bix-36" "bix-41") ;;
  *) SKIP_LIST=() ;;
esac

skipped() {
  local cap="$1"
  for s in "${SKIP_LIST[@]+"${SKIP_LIST[@]}"}"; do
    [ "$cap" = "$s" ] && return 0
  done
  return 1
}

# ---- candidate selection -------------------------------------------------
CAPSULES_CSV=""
if [ -n "$CAPSULES_OVERRIDE" ]; then
  CAPSULES_CSV="$CAPSULES_OVERRIDE"
else
  if [ ! -f "$CAP_LIST" ]; then
    echo "ERROR: capsule list not found: $CAP_LIST" >&2
    exit 2
  fi
  picked=()
  while IFS= read -r line; do
    cap="$(echo "$line" | tr -d '[:space:]')"
    [ -z "$cap" ] && continue
    if skipped "$cap"; then continue; fi
    if [ ! -d "$EXTRACT_ROOT/$cap" ]; then continue; fi
    picked+=("$cap")
    if [ "${#picked[@]}" -ge "$K" ]; then break; fi
  done < "$CAP_LIST"
  if [ "${#picked[@]}" -eq 0 ]; then
    echo "ERROR: no candidate capsules found under $EXTRACT_ROOT" >&2
    exit 2
  fi
  CAPSULES_CSV="$(IFS=,; echo "${picked[*]}")"
fi

echo "[run_sampled] cohort=$COHORT capsules=$CAPSULES_CSV runs_root=$CLEW_RUNS_SCRATCH/clew_runs/$COHORT"

# ---- invoke clew_solvers.sh for both arms --------------------------------
COHORT="$COHORT" CAPSULES="$CAPSULES_CSV" ARMS="scitex plain" \
  bash "$THIS_DIR/clew_solvers.sh"
SOLVER_RC=$?
echo "[run_sampled] solver wrapper exit=$SOLVER_RC"

# ---- score ---------------------------------------------------------------
RUNS_ROOT="$CLEW_RUNS_SCRATCH/clew_runs/$COHORT"
OUT="$RUNS_ROOT/_arm_compare.json"

if [ "$DO_SCORE" -eq 0 ]; then
  echo "[run_sampled] --no-score: skipping calc_score.py"
  echo "[run_sampled] runs-root: $RUNS_ROOT"
  exit 0
fi

mkdir -p "$RUNS_ROOT"
SCORE_LOG="$RUNS_ROOT/_arm_compare.log"
echo "[run_sampled] scoring → $OUT (tee $SCORE_LOG)"
python3 "$THIS_DIR/calc_score.py" \
  --cohort "$COHORT" \
  --runs-root "$RUNS_ROOT" \
  --arms scitex plain \
  --auto-discover \
  --out "$OUT" 2>&1 | tee "$SCORE_LOG"

echo "[run_sampled] summary: $OUT"
