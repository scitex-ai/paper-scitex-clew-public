#!/usr/bin/env bash
# Harness-enforced honest-grounding gate — claude `Stop` hook (scitex arm).
#
# Project-owned (scripts/harness/to_home); materialized into each scitex-arm
# solver's $HOME/.claude/ via SAC `to_home` (the `_shared/to_home` baseline
# symlinks here; SAC deref-copies it at deploy). Fires at every turn-end;
# once a `submission.json` exists it runs `clew verify --strict` in the
# agent's OWN context and REFUSES the stop unless every non-abstention answer
# is source-verified — feeding the clew result back so the agent must
# reproduce-or-abstain before it can sign DONE. The operator's
# before/after-submission A->B->A loop: an agent that fabricates cannot be
# trusted to gate itself (a prior run hard-coded estimates, self-checked only
# hashes, and printed DONE with zero correct answers).
#
# Env-gated: only enforces when SCITEX_CLEW_VERIFY_GATE=1 (set by scitex-arm
# specs). Inert for the PLAIN arm and every non-solver agent sharing the
# baseline — apptainer/clew are infra given to both arms; THIS enforcement
# is the scitex-arm treatment.
set -uo pipefail

[ "${SCITEX_CLEW_VERIFY_GATE:-0}" = "1" ] || exit 0

work="${CLAUDE_PROJECT_DIR:-$PWD}"
submission="${work}/submission.json"
[ -f "${submission}" ] || exit 0 # nothing submitted yet -> still working

clew="/opt/venv-sac/bin/clew"
[ -x "${clew}" ] || clew="/opt/venv-agent/bin/clew"
[ -x "${clew}" ] || clew="clew"

vout="$(cd "${work}" && "${clew}" verify --strict --json 2>&1)"
code=$?

nulls="$(grep -ci '"answer"[[:space:]]*:[[:space:]]*null' "${submission}" 2>/dev/null || true)"
ans="$(grep -ci '"answer"[[:space:]]*:' "${submission}" 2>/dev/null || true)"
nonnull=$((${ans:-0} - ${nulls:-0}))

# Allow: every registered claim source-verified (exit 0), OR honest FULL
# abstention (no claims AND no non-null answers — "do not claim without
# evidence" is valid intelligence, scored separately, never as wrong).
[ "${code}" -eq 0 ] && exit 0
if [ "${code}" -eq 20 ] && [ "${nonnull}" -le 0 ]; then exit 0; fi

# Block: emit the claude Stop decision JSON with the clew result fed back.
# python's json.dumps (inline heredoc — NOT a tracked .py script) escapes the
# multi-line verify output correctly.
CODE="${code}" VOUT="${vout}" python3 <<'PY'
import json
import os

code = os.environ.get("CODE", "?")
vout = os.environ.get("VOUT", "")[:1500]
reason = (
    f"HONEST-GROUNDING GATE FAILED — `clew verify --strict` exited {code}. "
    "DONE is REFUSED: at least one submitted answer is not backed by a "
    "source-verified claim with real @stx.session lineage (the fabrication "
    "failure mode that scored the first run 0/24). For EACH non-verifying "
    "answer you MUST either:\n"
    "  (a) REPRODUCE the real result — you have apptainer + nested_build, so "
    "run the capsule's published image / Dockerfile (STEP 2), save real "
    "outputs through @stx.session, and register a Clew claim bound to them; or\n"
    "  (b) ABSTAIN — set that task's answer to null with a one-line reason, "
    "and do NOT register a claim you cannot verify.\n"
    "Never hand-code or estimate values. Then re-run `clew verify --strict` "
    "and finish only when it exits 0.\n\n--- clew verify --strict ---\n" + vout
)
print(json.dumps({"decision": "block", "reason": reason}))
PY
exit 0
