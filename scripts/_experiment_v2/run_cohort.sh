#!/bin/bash
# Drive one cohort end-to-end (scitex then plain) for Step 1 (Qwen)
# OR Step 2 (Anthropic, when CLEW_ENGINE_URL points there + --model overrides).
#
# Reads the seeded capsule list from the manifest JSON; invokes
# clew_real_runner.py with --capsules CSV; logs each arm to a file under
# CLEW_RUNS_SCRATCH so an external tail can watch progress.
#
# Required env:
#   COHORT     A | B | C
#   STEP       1 | 2          (which sample column to use)
# Optional env:
#   PARALLEL          (default 6)
#   TIMEOUT           (default 1800)
#   MANIFEST          (default runs/_experiment_v2/manifests/sample_seed_20260531.json
#                      under PAPER_SCITEX_CLEW_ROOT or /work)
#   ARMS              (default "scitex plain")
#   CLEW_ENGINE_URL   (inherits / default http://spartan-gpgpu011:4000)
#   MODEL_TAG         (default qwen36-35b-a3b; the literal claude --model arg AND
#                      the rundir bucket name)
#   CLEW_RUNS_SCRATCH (default /data/scratch/projects/punim0264/$USER)

set -uo pipefail

COHORT="${COHORT:?COHORT required}"
STEP="${STEP:-1}"
PARALLEL="${PARALLEL:-6}"
TIMEOUT="${TIMEOUT:-1800}"
ARMS_RAW="${ARMS:-scitex plain}"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-/work}"
MANIFEST="${MANIFEST:-$ROOT/runs/_experiment_v2/manifests/sample_seed_20260531.json}"
MODEL_TAG="${MODEL_TAG:-qwen36-35b-a3b}"

# load-bearing node path (operator wrapper)
export PATH=/home/ywatanabe/.local/nodejs/bin:/home/ywatanabe/.npm-global/bin:$PATH

SCR_DEFAULT="/data/scratch/projects/punim0264/${USER:-unknown}"
SCR="${CLEW_RUNS_SCRATCH:-$SCR_DEFAULT}"
export CLEW_RUNS_SCRATCH="$SCR"
export CLEW_ENGINE_URL="${CLEW_ENGINE_URL:-http://spartan-gpgpu011:4000}"
export PAPER_SCITEX_CLEW_ROOT="$ROOT"

LOG_DIR="$SCR/clew_runs/$COHORT/_logs"
mkdir -p "$LOG_DIR"

ts() { date +'%H:%M:%S'; }
log(){ echo "[$(ts)] $*"; }

# Pick capsules from manifest.
caps_field="capsules_step${STEP}"
if [ "$COHORT" = "C" ]; then
  caps_field="capsules_step${STEP}_hbid"
fi
CSV=$(/opt/venv-agent/bin/python -c "
import json, sys
m = json.load(open('$MANIFEST'))
caps = m['cohorts']['$COHORT']['$caps_field']
print(','.join(caps))
")
if [ -z "$CSV" ]; then
  log "no capsules for cohort=$COHORT step=$STEP field=$caps_field"
  exit 2
fi

log "COHORT=$COHORT STEP=$STEP MODEL=$MODEL_TAG ENGINE=$CLEW_ENGINE_URL PARALLEL=$PARALLEL TIMEOUT=$TIMEOUT"
log "capsules: $CSV"

read -r -a ARMS_LIST <<< "${ARMS_RAW//,/ }"
for arm in "${ARMS_LIST[@]}"; do
  [ -z "$arm" ] && continue
  LOG="$LOG_DIR/${MODEL_TAG}_${arm}.log"
  log "ARM $arm -> $LOG"
  /opt/venv-agent/bin/python "$ROOT/scripts/clew_real_runner.py" \
    --cohort "$COHORT" --arm "$arm" --capsules "$CSV" \
    --parallel "$PARALLEL" --timeout "$TIMEOUT" \
    --engine "$CLEW_ENGINE_URL" \
    >> "$LOG" 2>&1
  rc=$?
  log "ARM $arm exit=$rc"
done

log "DONE cohort=$COHORT step=$STEP arms='${ARMS_LIST[*]}' model=$MODEL_TAG"
