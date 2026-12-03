#!/bin/bash
# scripts/cohorts/_shared/launcher/_autocompact.sh
#
# Emit the per-agent ``to_home/.claude/settings.local.json`` that turns
# on Claude SDK auto-compaction at a configurable token threshold.
#
# Extracted from spartan_one_capsule.sh 2026-06-10
# (fix/capsule-isolation-harness refactor) so the launcher stays under
# the 512-line cap after the isolation guard + post-step bundler land.
#
# Background — operator directive 2026-06-08 (lead msg
# 674896a1814b4369aa9fed04f44479a8):
#
# Qwen3.6's 262144-token (256K) context cap was being saturated by the
# 60-turn autonomous loop's accumulated history. The hard
# CLEW_MAX_OUTPUT_TOKENS cap is a symptomatic mitigation; the structural
# fix is to let the SDK auto-compact (summarize history) when context
# reaches ~80% of the model cap. Trigger at 205K = 80% of 256K so the
# summarize call itself has ~50K headroom — enough for the compaction
# prompt + its assistant reply + the next turn that follows.
#
# Plumbing: SAC's runtimes/_sdk_common.py auto-detects $HOME/.claude/
# settings.local.json inside the container and threads it via
# ClaudeAgentOptions.settings → claude CLI `--settings <path>`. The
# <agent-dir>/to_home/ tree is materialized into container $HOME by
# `_to_home.deploy_to_home` at runtime, so writing
# to_home/.claude/settings.local.json here is enough; no spec changes
# needed.
#
# Threshold overrides: CLEW_AUTOCOMPACT_THRESHOLD (default 205000).
# Set to 0 to skip emission entirely (e.g. while regression-testing
# the old behaviour).
#
# Usage:
#     source _autocompact.sh
#     clew_emit_autocompact_settings "<agent-name>" "${CLEW_AUTOCOMPACT_THRESHOLD:-205000}"

clew_emit_autocompact_settings() {
    local name="${1:?agent-name required}"
    local threshold="${2:-205000}"
    if ! [ "${threshold}" -gt 0 ] 2>/dev/null; then
        return 0
    fi
    local settings_dir="${HOME}/.scitex/agent-container/agents/${name}/to_home/.claude"
    mkdir -p "${settings_dir}"
    cat > "${settings_dir}/settings.local.json" <<EOF
{
  "autoCompactEnabled": true,
  "autoCompactThreshold": ${threshold}
}
EOF
    echo "[spartan_one_capsule] autocompact: threshold=${threshold} → ${settings_dir}/settings.local.json"
}

# EOF
