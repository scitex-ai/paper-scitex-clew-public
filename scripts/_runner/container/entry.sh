#!/usr/bin/env bash
# In-container entry for scripts/_runner. Runs INSIDE apptainer only.
#
#   entry.sh probe <tag>            -> /out/env_probe_<tag>.json
#   entry.sh stage-skills N=REL...  -> copy installed skills into $HERMES_HOME/skills/N
#   entry.sh agent                  -> run the one-shot Hermes agent (optionally
#                                      under strace, tracer = parent)
#   entry.sh check                  -> /out/manipulation_check.json
#   entry.sh egress-exec CMD...     -> run CMD under the egress gateway
#                                      (egress tests; see netgw.py)
#
# Fixed in-container layout (see _layout.py): /work/project (agent workdir),
# /work/task/query.txt (task text, ro), /work/bin (this dir, ro), /out (rw),
# HOME=/home/agent, HERMES_HOME=/home/agent/.hermes.
set -uo pipefail
BIN=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cmd=${1:?subcommand}
shift

case "$cmd" in
probe)
    tag=${1:?tag}
    # The SAME path the agent's terminal tool takes: a login shell.
    bash -lc "cd /tmp && python '$BIN/probe_env.py'" > "/out/env_probe_$tag.json"
    ;;
stage-skills)
    site=$(bash -lc 'python -c "import sysconfig; print(sysconfig.get_paths()[\"purelib\"])"')
    mkdir -p "$HERMES_HOME/skills"
    for spec in "$@"; do
        name=${spec%%=*}
        rel=${spec#*=}
        src="$site/$rel"
        test -f "$src/SKILL.md" || { echo "skill not installed: $name ($src)" >&2; exit 3; }
        rm -rf "$HERMES_HOME/skills/$name"
        cp -r "$src" "$HERMES_HOME/skills/$name"
    done
    ;;
agent)
    cd /work/project || exit 4
    args=(chat --oneshot --yolo --format stream-json
          --max-turns "$RUNNER_MAX_TURNS" --run-budget "$RUNNER_BUDGET_S"
          --in /work/project --query-file /work/task/query.txt)
    [ -n "${RUNNER_SKILLS:-}" ] && args+=(-s "$RUNNER_SKILLS")
    # Egress allowlist: the agent tree runs in a private user+net namespace
    # whose only way out is netgw's relay to the host proxy (see netgw.py).
    gw=()
    if [ -n "${RUNNER_EGRESS_SOCK:-}" ]; then
        gw=(unshare --user --map-current-user --net --keep-caps
            "$(command -v python3)" -I "$BIN/netgw.py" --sock "$RUNNER_EGRESS_SOCK" --)
    fi
    if [ "${RUNNER_TRACE:-0}" = 1 ]; then
        # Flags mirror scripts/_capture_recall (TRACED_SYSCALLS, -f -y -s 4096)
        # so its parser reads this log unchanged.
        "${gw[@]}" strace -f -qq -y -s 4096 -e "trace=$RUNNER_TRACE_SYSCALLS" -o /out/strace.log \
            -- hermes "${args[@]}" > /out/transcript.jsonl 2> /out/stderr.txt
    else
        "${gw[@]}" hermes "${args[@]}" > /out/transcript.jsonl 2> /out/stderr.txt
    fi
    rc=$?
    echo "$rc" > /out/agent_exit_code
    exit 0
    ;;
egress-exec)
    exec unshare --user --map-current-user --net --keep-caps \
        "$(command -v python3)" -I "$BIN/netgw.py" --sock "${RUNNER_EGRESS_SOCK:?}" -- "$@"
    ;;
check)
    bash -lc "cd /work/project && python '$BIN/check_inner.py'" > /out/manipulation_check.json
    ;;
*)
    echo "unknown subcommand: $cmd" >&2
    exit 2
    ;;
esac
