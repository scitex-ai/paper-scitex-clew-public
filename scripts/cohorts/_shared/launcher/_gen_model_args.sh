#!/usr/bin/env bash
# _gen_model_args.sh — append model/engine generate.py args to GEN_EXTRA.
#
# Sourced by spartan_one_capsule.sh (same pattern as _autocompact.sh /
# _isolation_guard.sh: extracted 2026-07-05 to keep the launcher under
# the 512-line cap while adding the Anthropic-direct model override).
#
# Contract: caller has declared the GEN_EXTRA array; this helper appends
# in caller scope (source it, do not exec it).
#
# Branches:
#   CLEW_ENGINE_URL set      -> provider mode (LiteLLM/vLLM shim): engine
#                               + auth-token env + model (default
#                               qwen36-35b-a3b, override CLEW_CLAUDE_MODEL).
#   CLEW_CLAUDE_MODEL set    -> Anthropic-direct with an explicit model
#                               (e.g. sonnet[1m], first used by the
#                               2026-07-05 remote-launch test). Before
#                               this branch existed the flag was
#                               engine-only and Anthropic-direct runs
#                               silently fell back to generate.py's
#                               default (haiku).
#   neither                  -> no args; generate.py default (haiku).

#
# Each branch that passes --claude-model also EXPORTS CLEW_EXPECTED_MODEL with
# exactly that value: it is this helper — not the assertion — that knows what
# the run asked for. The preflight assertion then compares the emitted spec's
# pin against this declaration and fails the run on drift. The third branch
# exports nothing on purpose; the asserter falls back to the generator's own
# argparse default (spec/_args.py), so the default stays declared in ONE place.

clew_gen_model_args() {
    if [ -n "${CLEW_ENGINE_URL:-}" ]; then
        GEN_EXTRA+=(--engine "${CLEW_ENGINE_URL}")
        GEN_EXTRA+=(--auth-token-env "${CLEW_AUTH_TOKEN_ENV:-CLEW_VLLM_TOKEN}")
        export CLEW_EXPECTED_MODEL="${CLEW_CLAUDE_MODEL:-qwen36-35b-a3b}"
        GEN_EXTRA+=(--claude-model "${CLEW_EXPECTED_MODEL}")
    elif [ -n "${CLEW_CLAUDE_MODEL:-}" ]; then
        export CLEW_EXPECTED_MODEL="${CLEW_CLAUDE_MODEL}"
        GEN_EXTRA+=(--claude-model "${CLEW_EXPECTED_MODEL}")
    fi
}
