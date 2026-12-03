#!/bin/bash
# Background poll+commit loop. Repeatedly:
#   1. runs status_poller.py (writes /work/runs/STATUS.md + worktree mirror + index.jsonl)
#   2. if the index.jsonl rowcount grew by >=10 since last commit, OR >=300s have passed,
#      git add + commit (no Co-Authored-By) + push to origin/develop
#
# Stop: kill the pid; or `touch /tmp/poll_and_commit.stop`.

set -uo pipefail
WT="${EXP_V2_WT:-/home/agent/.wt/exp-v2}"
PYTHON="${PYTHON:-/opt/venv-agent/bin/python}"
INTERVAL="${INTERVAL:-30}"
COMMIT_EVERY_N="${COMMIT_EVERY_N:-10}"
COMMIT_EVERY_SEC="${COMMIT_EVERY_SEC:-300}"

cd "$WT" || exit 1

prev_n=0
last_commit=0
loop=0
while true; do
  loop=$((loop+1))
  [ -e /tmp/poll_and_commit.stop ] && { echo "stop sentinel; exiting"; rm -f /tmp/poll_and_commit.stop; exit 0; }
  "$PYTHON" "$WT/scripts/_experiment_v2/status_poller.py" >/dev/null 2>&1 || true
  cur_n=$(wc -l < "$WT/runs/_experiment_v2/index.jsonl" 2>/dev/null || echo 0)
  cur_n=$(echo "$cur_n" | tr -d ' ')
  now=$(date +%s)
  age=$((now - last_commit))
  delta=$((cur_n - prev_n))
  should_commit=0
  if [ "$delta" -ge "$COMMIT_EVERY_N" ]; then should_commit=1; fi
  if [ "$age" -ge "$COMMIT_EVERY_SEC" ] && [ "$cur_n" -gt 0 ] && [ "$delta" -gt 0 ]; then should_commit=1; fi
  if [ "$should_commit" -eq 1 ]; then
    git -C "$WT" add runs/STATUS.md runs/_experiment_v2/index.jsonl runs/_experiment_v2/scores 2>/dev/null
    if ! git -C "$WT" diff --cached --quiet; then
      msg="exp v2: STATUS+index (rows=$cur_n, +$delta since last)"
      git -C "$WT" commit -m "$msg" >/dev/null 2>&1 && {
        git -C "$WT" push origin exp/v2-runs-20260531:develop >/dev/null 2>&1
        echo "[$(date +%T)] committed+pushed: rows=$cur_n delta=$delta"
      }
      prev_n=$cur_n
      last_commit=$now
    fi
  fi
  sleep "$INTERVAL"
done
