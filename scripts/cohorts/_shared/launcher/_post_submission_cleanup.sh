#!/usr/bin/env bash
# _post_submission_cleanup.sh — purge REGENERABLE per-run runtime files
# from the GPFS run dir after a submission has landed, so per-capsule
# solver envs + caches + overlay scratch don't accumulate on punim0264
# and re-trigger the inode wall (2026-07-06 incident: punim0264 hit
# 7.0M/7.0M inodes).
#
# CONTRACT: ADR-0013 (Accepted 2026-07-06, AMENDED 2026-07-28).
#
#   * SUCCESS GATE FIRST, and unchanged. Purge only where
#     submission/.accepted or submission/submission.json exists. A
#     failed / in-flight run keeps its full runtime for post-mortem.
#     The gate is the LICENCE TO ACT; it is logged on its own line.
#   * POSITIVE CONTROL ON THE INSTRUMENT. Before any verdict is
#     believed, probe that the detector actually works. A dead
#     instrument must never render as "there was nothing to clean".
#   * STRUCTURAL ORACLE (the 2026-07-28 amendment). Which top-level
#     dirs are candidates is decided by an external detector, NOT by a
#     dir-NAME list. The old `_CLEW_PURGE_NAMES` list could not fail —
#     it simply had nothing in its list to match. It named
#     venv/.venv/env/__pycache__/.cache/.uv/.pip/.hf/.opt-tmp/
#     node_modules and therefore never matched the R and conda
#     capsules' actual env dirs (rsandbox, mamba, pylibs, pylib,
#     sdlib, mmroot, myenv, renv), which is ~97% of a capsule's
#     inodes (capsule-045: 83,667 total, rsandbox 54,891 + mamba
#     20,428, results 24). The hook logged "green" while reclaiming
#     approximately nothing.
#     The detector CHOOSES CANDIDATES; it NEVER licenses deletion.
#     Both justifications must hold, and both are logged separately.
#   * STILL PURGE-ONLY, never keep-list-and-delete-rest. A dir is
#     deleted only on an AFFIRMATIVE regenerable/cache verdict.
#     Silence, refusal, or an unreadable tree all mean KEEP.
#   * PRESERVE everything result-bearing AND every post-hoc-analysis
#     record: submission/, sessions/ (agent transcripts), .scitex/clew
#     (claims ledger + DAG), data/results/, config/, scripts/. These are
#     never even OFFERED to the detector (see _CLEW_NEVER_TOUCH).
#   * NO SILENT TRUNCATION: one line per candidate carrying verdict +
#     ecosystem + spec_provenance, a per-cause summary, and — whenever
#     the freed delta is ~0 — an explicit statement of WHY it is 0.
#
# This is the launcher-level half of the shared inode fix; neurovista
# owns the drain-worker half (session-dir tar.gz on session close).
#
# Sourced by _finalize.sh (function, runs in caller scope).
#
# Environment:
#   CLEW_SKIP_POSTRUN_CLEANUP=1   → skip entirely (debug / opt-out).
#   CLEW_POSTRUN_CLEANUP_ARMED=1  → ACTUALLY DELETE. Default is DRY-RUN:
#                                   report what would be deleted and
#                                   delete nothing. See "DRY-RUN BY
#                                   DEFAULT" below.
#   CLEW_CLEANUP_SPEC_HINTS       → whitespace-separated recipe paths
#                                   passed through as --spec.
#
# Return codes:
#   0 → ran to completion (dry-run or armed); the instrument was healthy.
#   6 → INSTRUMENT FAILURE. The detector is missing, renamed, or broke
#       the frozen contract. NOTHING was reclaimed and nothing should be
#       read as "clean". The caller must surface this, not swallow it.
#
# DRY-RUN BY DEFAULT
# ------------------
# The detector verb is NEW and not yet installed anywhere, so this path
# CANNOT be validated end-to-end here. The constitution mandates dry-run
# for any operation whose blast radius cannot be enumerated in advance,
# and this one deletes directories on a SHARED GPFS allocation where a
# destroyed result dir is unrecoverable. So: report, delete nothing,
# until an operator explicitly sets CLEW_POSTRUN_CLEANUP_ARMED=1 after
# reading a dry-run log from a real cohort run.
#
# OUT OF SCOPE (deliberate)
# -------------------------
# The stale `.old` trees (runs/cohort_a_scitex/.old — 111 archived run
# dirs — and runs/cohort_a_plain/.old — 7) are NOT touched by this
# sweep. They are siblings of the run dir (${RUNS_COHORT}/.old), not
# children of it, so this function structurally cannot reach them; and
# they carry sessions/ + submission/ records interleaved with
# __pycache__, so they need per-class treatment, not a per-run sweep.
# `.old` is listed in _CLEW_NEVER_TOUCH anyway, as cheap defence.

# ---------------------------------------------------------------------
# SSoT for the external detector invocation: BINARY + VERB, one place.
# Every call site expands this array; nothing else spells the name. A
# rename upstream must cost exactly one line here (it already cost one
# mid-build correction: `regenerable` → `find-recipe`, 2026-07-28).
#
# Contract (frozen, agreed with the scitex-storage owner):
#
#   scitex-storage find-recipe <path> [--stop-at DIR] [--spec PATH ...] --json
#
#   {"path","verdict","ecosystem","marker","spec_path","spec_provenance",
#    "reason","evidence"}
#     verdict          regenerable | cache | not-regenerable | could-not-look
#     ecosystem        python-venv | python-target | conda | r-renv | node
#                      | cachedir-tag | conda-pkgs | null
#     spec_provenance  discovered | supplied | null   (discovered WINS)
#
#   exit 0  → regenerable OR cache   (the only deletable outcomes)
#   exit 10 → not-regenerable        → KEEP  (a VERDICT)
#   exit 11 → could-not-look         → KEEP  (a VERDICT)
#
#   1 and 2 are deliberately UNUSED by the contract. That is load-bearing:
#   a missing verb exits 2 ("Error: No such command 'find-recipe'.") and a
#   missing binary exits 127, so neither can impersonate could-not-look.
#   ANY exit outside {0,10,11} is INSTRUMENT FAILURE, never a verdict.
# ---------------------------------------------------------------------
_CLEW_REGENERABLE_DETECTOR=(scitex-storage find-recipe)

# Names never offered to the detector, at any depth. Result-bearing or
# record-bearing, per ADR-0013 Decision item 2. `src` is here because a
# capsule's archived tarball is what makes its environment regenerable
# AT ALL — delete the env and the tarball and the run stops being
# reproducible. (On Spartan the capsule sources actually live OUTSIDE
# the run dir, under data/cohort_*/{n,src}/ bound read-only at /input,
# so this is defence-in-depth rather than the sole protection.)
_CLEW_NEVER_TOUCH=(
    submission          # the result + the .accepted marker
    sessions            # agent transcripts
    .scitex             # clew claims ledger + DAG (+ submit-gate config)
    data                # data/results/ lives here
    config              # run config
    scripts             # run scripts
    src                 # capsule sources / archived tarballs
    .old                # archived stale run dirs (out of scope, see above)
)

_clew_is_never_touch() {
    # $1 basename → 0 when the name must never be touched.
    local name="${1}" keep
    for keep in "${_CLEW_NEVER_TOUCH[@]}"; do
        [ "${name}" = "${keep}" ] && return 0
    done
    return 1
}

_clew_inodes() {
    # $1 path → inode count, or 0. NEVER fails: this runs under the
    # launcher's `set -euo pipefail`, where a bare `du ... | cut` on a
    # tree containing one unreadable subdir makes du exit non-zero,
    # pipefail propagate it, and the whole cleanup abort mid-flight.
    # (Latent in the original implementation; found 2026-07-28.)
    local n
    n="$(du --inodes -s "${1}" 2>/dev/null | cut -f1 || true)"
    printf '%s' "${n:-0}"
}

_clew_json_field() {
    # $1 json blob, $2 key → the FIRST string value for that key, or
    # "null" when the key is absent / non-string (JSON null).
    #
    # Deliberately dependency-free (no jq / python on the safety path).
    # This is used for the EVIDENCE LOG and as a cross-check only — the
    # delete decision keys on the detector's EXIT CODE, so a parse miss
    # can never turn a KEEP into a DELETE (it does the reverse: an
    # unparseable verdict on exit 0 is INSTRUMENT FAILURE).
    local blob="${1}" key="${2}" val
    val="$(
        printf '%s' "${blob}" |
            grep -o "\"${key}\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" |
            head -n 1 |
            sed 's/^[^:]*:[[:space:]]*"//; s/"$//' || true
    )"
    printf '%s' "${val:-null}"
}

_clew_oracle_unavailable() {
    # The loud path. $1 what failed, $2 observed exit code.
    # "I could not look" must NEVER render as "there was nothing to
    # clean" — so this names the instrument, states that ZERO dirs were
    # examined, and the function returns non-zero.
    local what="${1}" rc="${2}"
    echo "[post-cleanup] ORACLE-UNAVAILABLE: ${what} exited ${rc} (expected 0/10/11)" >&2
    echo "[post-cleanup] ORACLE-UNAVAILABLE: the detector '${_CLEW_REGENERABLE_DETECTOR[*]}' is MISSING, RENAMED, or broke its frozen contract" >&2
    echo "[post-cleanup] ORACLE-UNAVAILABLE: exit 127 = binary absent; exit 2 = verb absent ('No such command'); the contract reserves ONLY 0/10/11" >&2
    echo "[post-cleanup] ORACLE-UNAVAILABLE: ZERO reclamation was attempted. This is NOT 'nothing to clean' — the INSTRUMENT is dead, not the workload" >&2
    echo "[post-cleanup] ORACLE-UNAVAILABLE: install/repair scitex-storage (verb '${_CLEW_REGENERABLE_DETECTOR[1]}') and re-run; do NOT read a ~0 freed-inode delta as success" >&2
    echo "[post-cleanup] summary: mode=ABORTED examined=0 DELETED=0 WOULD-DELETE=0 KEPT-not-regenerable=0 KEPT-could-not-look=0 KEPT-never-touch=0 ORACLE-UNAVAILABLE=yes" >&2
    # Returns 0 on purpose: the CALLER emits the non-zero return. Under
    # the launcher's `set -e`, a helper returning non-zero mid-statement
    # would abort the whole script instead of letting the caller decide.
    return 0
}

_clew_safe_rm_child() {
    # Re-assert every structural precondition immediately before the
    # rm, independently of how we got here. $1 rundir, $2 basename.
    local rundir="${1}" name="${2}" target
    [ -n "${rundir}" ] || return 1
    [ -n "${name}" ] || return 1
    case "${name}" in
        */* | . | ..) return 1 ;;
    esac
    _clew_is_never_touch "${name}" && return 1
    target="${rundir}/${name}"
    [ -d "${target}" ] || return 1
    [ -L "${target}" ] && return 1
    rm -rf -- "${target}"
}

clew_post_submission_cleanup() {
    # $1 run dir (= ${RUNS_COHORT}/${CAPSULE_ID})
    # $2.. optional recipe paths passed through as --spec (a recipe the
    #      detector's ancestor walk cannot reach, e.g. the capsule's
    #      input/environment/Dockerfile). Merged with
    #      CLEW_CLEANUP_SPEC_HINTS. A DISCOVERED recipe beats a SUPPLIED
    #      one; the detector reports which via spec_provenance.
    local rundir="${1:?clew_post_submission_cleanup: rundir required}"
    shift || true

    local -a spec_hints=()
    if [ "$#" -gt 0 ]; then
        spec_hints=("$@")
    fi
    if [ -n "${CLEW_CLEANUP_SPEC_HINTS:-}" ]; then
        local -a _env_hints=()
        read -r -a _env_hints <<<"${CLEW_CLEANUP_SPEC_HINTS}"
        spec_hints+=(${_env_hints[@]+"${_env_hints[@]}"})
    fi

    if [ "${CLEW_SKIP_POSTRUN_CLEANUP:-0}" = "1" ]; then
        echo "[post-cleanup] CLEW_SKIP_POSTRUN_CLEANUP=1 → skipping" >&2
        return 0
    fi
    if [ ! -d "${rundir}" ]; then
        echo "[post-cleanup] WARN: run dir ${rundir} absent → skipping" >&2
        return 0
    fi

    # ------------------------------------------------------------------
    # JUSTIFICATION 1 of 2 — THE SUCCESS GATE (the LICENCE to act).
    # Unchanged by the 2026-07-28 amendment and still evaluated FIRST.
    # Belt-and-suspenders (the caller already gated on poll-guard rc=0),
    # but makes this helper safe to call standalone / re-run without
    # risking a debug-state wipe.
    # ------------------------------------------------------------------
    local marker=""
    if [ -e "${rundir}/submission/.accepted" ]; then
        marker="${rundir}/submission/.accepted"
    elif [ -e "${rundir}/submission/submission.json" ]; then
        marker="${rundir}/submission/submission.json"
    fi
    if [ -z "${marker}" ]; then
        echo "[post-cleanup] gate: FAILED — no submission marker under ${rundir}/submission → keeping ALL runtime for debug" >&2
        return 0
    fi
    echo "[post-cleanup] gate: PASSED — submission marker ${marker} → run landed; deletion is LICENSED by this gate alone" >&2

    # ------------------------------------------------------------------
    # POSITIVE CONTROL ON THE INSTRUMENT. Prove the detector works
    # BEFORE believing anything it reports. Without this, a missing verb
    # makes every probe non-zero, every dir "do-not-delete", and the run
    # logs a cheerful freed-delta of ~0 — which is EXACTLY the failure
    # this amendment exists to remove, just with a different cause
    # (dead instrument instead of an empty name-list). Same green, same
    # zero, same own goal.
    # ------------------------------------------------------------------
    local probe_rc=0
    "${_CLEW_REGENERABLE_DETECTOR[@]}" --help >/dev/null 2>&1 && probe_rc=0 || probe_rc=$?
    if [ "${probe_rc}" -ne 0 ]; then
        _clew_oracle_unavailable "'${_CLEW_REGENERABLE_DETECTOR[*]} --help'" "${probe_rc}"
        return 6
    fi
    echo "[post-cleanup] oracle: OK — '${_CLEW_REGENERABLE_DETECTOR[*]} --help' exited 0; verdicts below are from a live instrument" >&2

    local armed=0
    if [ "${CLEW_POSTRUN_CLEANUP_ARMED:-0}" = "1" ]; then
        armed=1
        echo "[post-cleanup] mode: ARMED (CLEW_POSTRUN_CLEANUP_ARMED=1) — candidates WILL be deleted" >&2
    else
        echo "[post-cleanup] mode: DRY-RUN (default; set CLEW_POSTRUN_CLEANUP_ARMED=1 to arm) — nothing will be deleted" >&2
    fi

    local before after freed
    before="$(_clew_inodes "${rundir}")"

    # ------------------------------------------------------------------
    # JUSTIFICATION 2 of 2 — THE STRUCTURAL DETECTOR (candidate CHOICE).
    # Enumerate the run-dir top level, drop the never-touch names, and
    # ask the detector about each remaining directory. Purge-only: the
    # default for every candidate is KEEP.
    # ------------------------------------------------------------------
    local n_deleted=0 n_would=0 n_not_regen=0 n_cnl=0 n_never=0 n_examined=0
    local would_free=0
    local target name out rc verdict ecosystem provenance emarker reason
    local decision est hint
    local -a detector_args

    while IFS= read -r target; do
        name="${target##*/}"
        if _clew_is_never_touch "${name}"; then
            echo "[post-cleanup] dir=${name} → KEPT-never-touch (result/record-bearing; not offered to the detector)" >&2
            n_never=$((n_never + 1))
            continue
        fi

        detector_args=(
            "${_CLEW_REGENERABLE_DETECTOR[@]}"
            "${target}"
            --stop-at "${rundir}"
        )
        for hint in ${spec_hints[@]+"${spec_hints[@]}"}; do
            detector_args+=(--spec "${hint}")
        done
        detector_args+=(--json)

        out=""
        rc=0
        out="$("${detector_args[@]}" 2>/dev/null)" && rc=0 || rc=$?
        n_examined=$((n_examined + 1))

        verdict="$(_clew_json_field "${out}" verdict)"
        ecosystem="$(_clew_json_field "${out}" ecosystem)"
        provenance="$(_clew_json_field "${out}" spec_provenance)"
        emarker="$(_clew_json_field "${out}" marker)"
        reason="$(_clew_json_field "${out}" reason)"

        # Exit codes 0/10/11 are the ONLY verdicts. Anything else is the
        # instrument, not the workload → abort loudly, never continue as
        # if every remaining dir happened to be undeletable.
        case "${rc}" in
            0)
                if [ "${verdict}" != "regenerable" ] && [ "${verdict}" != "cache" ]; then
                    echo "[post-cleanup] dir=${name} rc=0 verdict=${verdict} → CONTRACT VIOLATION (exit 0 must mean regenerable|cache)" >&2
                    _clew_oracle_unavailable "'${_CLEW_REGENERABLE_DETECTOR[*]} ${target}' (verdict=${verdict})" "${rc}"
                    return 6
                fi
                decision="DELETED"
                [ "${armed}" = "1" ] || decision="WOULD-DELETE"
                ;;
            10) decision="KEPT-not-regenerable" ;;
            11) decision="KEPT-could-not-look" ;;
            *)
                echo "[post-cleanup] dir=${name} rc=${rc} → not a verdict; the contract reserves only 0/10/11" >&2
                _clew_oracle_unavailable "'${_CLEW_REGENERABLE_DETECTOR[*]} ${target}'" "${rc}"
                return 6
                ;;
        esac

        est=""
        case "${decision}" in
            DELETED | WOULD-DELETE) est="$(_clew_inodes "${target}")" ;;
        esac

        echo "[post-cleanup] dir=${name} rc=${rc} verdict=${verdict} ecosystem=${ecosystem} spec_provenance=${provenance} marker=${emarker} reason=${reason} → ${decision}${est:+ (~${est} inodes)}" >&2

        case "${decision}" in
            KEPT-not-regenerable)
                n_not_regen=$((n_not_regen + 1))
                continue
                ;;
            KEPT-could-not-look)
                n_cnl=$((n_cnl + 1))
                continue
                ;;
        esac

        would_free=$((would_free + est))
        if [ "${armed}" != "1" ]; then
            n_would=$((n_would + 1))
            continue
        fi
        if _clew_safe_rm_child "${rundir}" "${name}"; then
            n_deleted=$((n_deleted + 1))
        else
            echo "[post-cleanup] dir=${name} → rm REFUSED by the safety re-check (not a plain child dir?) → KEPT" >&2
            n_not_regen=$((n_not_regen + 1))
        fi
    done < <(find "${rundir}" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | sort)

    after="$(_clew_inodes "${rundir}")"
    freed=$((before - after))

    # ------------------------------------------------------------------
    # Summary. A reader MUST be able to tell "nothing needed cleaning"
    # from "nothing was examined" — so every cause is counted, and a ~0
    # delta always states which cause produced it.
    # ------------------------------------------------------------------
    echo "[post-cleanup] summary: mode=$([ "${armed}" = 1 ] && echo ARMED || echo DRY-RUN) examined=${n_examined} DELETED=${n_deleted} WOULD-DELETE=${n_would} KEPT-not-regenerable=${n_not_regen} KEPT-could-not-look=${n_cnl} KEPT-never-touch=${n_never} ORACLE-UNAVAILABLE=no" >&2
    echo "[post-cleanup] freed ~${freed} inodes (${before}→${after}); would-free ~${would_free}; kept submission/ sessions/ .scitex/clew data/results" >&2
    if [ "${freed}" -le 0 ]; then
        if [ "${armed}" != "1" ]; then
            echo "[post-cleanup] NOTE: freed ~0 because mode=DRY-RUN — ${n_would} candidate(s) (~${would_free} inodes) WOULD have been deleted; arm with CLEW_POSTRUN_CLEANUP_ARMED=1" >&2
        elif [ "${n_examined}" -eq 0 ]; then
            echo "[post-cleanup] NOTE: freed ~0 because ZERO directories were examined (nothing but never-touch dirs at the top level) — not because nothing was reclaimable" >&2
        else
            echo "[post-cleanup] NOTE: freed ~0 because the instrument examined ${n_examined} dir(s) and none was reclaimable (KEPT-not-regenerable=${n_not_regen}, KEPT-could-not-look=${n_cnl}) — the oracle was LIVE, this is a real 'nothing to clean'" >&2
        fi
    fi
    return 0
}

# EOF
