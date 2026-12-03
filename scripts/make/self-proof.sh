#!/usr/bin/env bash
# `make self-proof`: re-derive every claim of this paper from a FRESH checkout.
#
# The paper says that a reader can check every number in it (Box 1). This
# script does what that reader would do, from nothing, and writes a receipt:
#
#   1. clone the repository at SELF_PROOF_REF into a new directory on /scratch;
#   2. start a THROWAWAY PostgreSQL cluster (socket-only, private directory,
#      never port 55432 or 55999) and provision the paper's store in it;
#   3. make paper-evidence, make verify-paper (clew verify --strict), make
#      compile (manuscript + supplementary);
#   4. run the Box 1 commands as printed: clew slice, clew slice --compare,
#      tamper one cell -> HASH_MISMATCH, restore -> OK, clew bundle verify;
#   5. compare every regenerated claim value with the committed values
#      (config/claims.json and the compiled claims_rendered.tex at the ref);
#   6. write self-proof.json + self-proof.md (python3 -m scripts._self_proof),
#      then stop the cluster and delete the clone.
#
# Interpreter: once `make test-env` has built the venv pinned by the proved
# commit's requirements-dev.lock, every later step (producers, registrar,
# clew verify, the writer's compile, the Box 1 clew commands) runs from that
# venv, put first on PATH. The verdict is then a function of the commit, not
# of whatever SciTeX happens to be installed on the host: the host
# interpreter only clones, provisions the throwaway store and builds the venv.
#
# Usage: self-proof.sh <repo-root>   (the Makefile passes $(ROOT))
# Environment (all optional):
#   SELF_PROOF_REPO   repository to clone (default: <repo-root>'s origin URL)
#   SELF_PROOF_REF    ref to prove        (default: develop)
#   SELF_PROOF_OUT    receipt directory   (default: <repo-root>/GITIGNORED/self-proof)
#   SELF_PROOF_BASE   work directory root (default: /scratch/$USER/paper-scitex-clew-runs/self-proof)
#   SELF_PROOF_PORT   throwaway cluster port (default: 56321; 55432/55999 refused)
#   SELF_PROOF_KEEP=1 keep the clone and cluster data for debugging (cluster stopped)
#   PG_BIN            PostgreSQL bin dir  (default: /usr/lib/postgresql/16/bin)
#
# Exit 0 only when every step passed and no claim value drifted. Only clone,
# store, test-env and paper-evidence stop the run; every later step runs and
# is judged by the receipt (python3 -m scripts._self_proof).

set -uo pipefail
unset BASH_ENV

ROOT=${1:?usage: self-proof.sh <repo-root>}
REF=${SELF_PROOF_REF:-develop}
OUT=${SELF_PROOF_OUT:-$ROOT/GITIGNORED/self-proof}
BASE=${SELF_PROOF_BASE:-/scratch/$USER/paper-scitex-clew-runs/self-proof}
PORT=${SELF_PROOF_PORT:-56321}
PG_BIN=${PG_BIN:-/usr/lib/postgresql/16/bin}
REPO=${SELF_PROOF_REPO:-$(git -C "$ROOT" remote get-url origin)}

case "$PORT" in
55432 | 55999)
    echo "[self-proof] REFUSED: port $PORT belongs to a real store" >&2
    exit 2
    ;;
esac
case "$BASE" in
/scratch/*) ;;
*)
    echo "[self-proof] REFUSED: SELF_PROOF_BASE must be under /scratch ($BASE)" >&2
    exit 2
    ;;
esac

mkdir -p "$BASE" "$OUT"
WORK=$(mktemp -d "$BASE/$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
chmod 700 "$WORK"
CLONE=$WORK/repo
PGDATA=$WORK/pg
SOCK=$WORK/sock
RUN=$OUT/run
rm -rf "$RUN"
mkdir -p "$RUN/logs" "$SOCK"
STEPS=$RUN/steps.jsonl
: >"$STEPS"
T0=$(date +%s)
DSN="postgresql://ywatanabe__cli@/paper_scitex_clew?host=$SOCK&port=$PORT"

cleanup() {
    if [ -f "$PGDATA/postmaster.pid" ]; then
        "$PG_BIN/pg_ctl" -D "$PGDATA" -m fast -w stop >>"$RUN/logs/pg.log" 2>&1
    fi
    [ "${SELF_PROOF_KEEP:-0}" = 1 ] || rm -rf "$WORK"
    if [ -e "$WORK" ]; then echo "kept $WORK"; else echo "removed $WORK"; fi
    [ "${SELF_PROOF_KEEP:-0}" = 1 ] || [ ! -e "$WORK" ]
}
trap cleanup EXIT

# step <name> <command...>: run, log to logs/<name>.log, append one JSON line.
step() {
    local name=$1
    shift
    local t=$(date +%s) rc
    echo "[self-proof] $name ..."
    "$@" >"$RUN/logs/$name.log" 2>&1
    rc=$?
    printf '{"step": "%s", "rc": %d, "seconds": %d}\n' "$name" "$rc" "$(($(date +%s) - t))" >>"$STEPS"
    echo "[self-proof] $name: rc=$rc ($(($(date +%s) - t)) s)"
    return $rc
}

mk() { make --no-print-directory -C "$CLONE" -f "$CLONE/Makefile" "$@" SCITEX_STORE_DSN="$DSN"; }
clew_here() { (cd "$CLONE" && SCITEX_STORE_DSN="$DSN" clew "$@"); }

do_clone() {
    git clone --quiet --no-checkout "$REPO" "$CLONE" || return 1
    local sha
    sha=$(git -C "$CLONE" rev-parse --verify --quiet "origin/$REF^{commit}" ||
        git -C "$CLONE" rev-parse --verify --quiet "$REF^{commit}") || {
        git -C "$CLONE" fetch --quiet origin "$REF" && sha=$(git -C "$CLONE" rev-parse FETCH_HEAD)
    } || return 1
    git -C "$CLONE" checkout --quiet --detach "$sha" || return 1
    echo "$sha" >"$RUN/sha"
    git -C "$CLONE" log -1 --format='%H %cI %s' "$sha"
}

do_store() {
    "$PG_BIN/initdb" -D "$PGDATA" -U "$USER" --auth=trust -E UTF8 --no-instructions || return 1
    "$PG_BIN/pg_ctl" -D "$PGDATA" -l "$RUN/logs/pg.log" -w \
        -o "-k $SOCK -c listen_addresses= -p $PORT" start || return 1
    (cd "$CLONE" && python3 -m scripts._store provision --socket "$SOCK" --port "$PORT" --admin "$USER")
}

# The Box 1 commands, as printed in the manuscript (paper/.../methods.tex).
BOX_CSV=data/paper_e3_faults/e3_claim_states.csv
BOX_CLAIM=e3_reached_correct
box_slice() { clew_here slice "$BOX_CLAIM"; }
box_compare() { clew_here slice "$BOX_CLAIM" --compare; }
box_tamper() {
    (cd "$CLONE" && sed -i 's/^all fault classes/all fault class/' "$BOX_CSV") || return 1
    clew_here verify --strict --json >"$RUN/box1_tampered.json"
    return 0 # a non-OK verdict is the expected outcome here; judged by the receipt
}
box_restore() {
    git -C "$CLONE" checkout -- "$BOX_CSV" || return 1
    clew_here verify --strict --json >"$RUN/box1_restored.json"
}
# Explicit root (like the Makefile): clew >= 0.38.1 checks the bundle against
# the given tree and refuses an ambiguous one (exit 2) rather than guess.
box_bundle() { clew_here bundle verify .scitex/clew/evidence-bundle.json --project-root "$CLONE"; }

# The pinned venv `make test-env` builds for the clone's lock (same key as the
# Makefile's TEST_VENV).
pinned_bin() {
    echo "${TEST_VENV_ROOT:-/scratch/$USER/paper-scitex-clew-runs/test-venv}/$(sha256sum "$CLONE/requirements-dev.lock" | cut -c1-12)/bin"
}

# Every scitex package in both interpreters the run used: the host python3
# (clone, store provisioning, venv build) and the pinned venv (every step
# after test-env).
BOOT_PY=$(command -v python3)
versions() {
    local py
    for py in "$BOOT_PY" "$(pinned_bin)/python"; do
        [ -x "$py" ] || continue
        "$py" - "$py" <<'EOF'
import importlib.metadata as md, json, sys
pk = {d.metadata["Name"].lower(): d.version for d in md.distributions()
      if d.metadata["Name"] and d.metadata["Name"].lower().startswith(("scitex", "figrecipe"))}
print(json.dumps({"interpreter": sys.argv[1], "python": sys.version.split()[0], "packages": dict(sorted(pk.items()))}))
EOF
    done
}

ok=1
step clone do_clone || ok=0
if [ $ok = 1 ]; then
    # config/claims.json is a symlink to the writer's export; read the file itself.
    git -C "$CLONE" show "HEAD:.scitex/writer/00_shared/claims.json" >"$RUN/committed_claims.json"
    git -C "$CLONE" show "HEAD:.scitex/writer/00_shared/claims_rendered.tex" >"$RUN/committed_claims_rendered.tex"
    step store do_store || ok=0
fi
if [ $ok = 1 ]; then
    step test-env mk test-env || ok=0
fi
if [ $ok = 1 ]; then
    PATH="$(pinned_bin):$PATH"
    export PATH
    echo "[self-proof] interpreter: $(command -v python3); clew: $(command -v clew)"
    # Box 1 "Without the store": the shipped bundle against the checkout AS
    # CLONED, before any producer rewrites a file (test-env writes none).
    step box1-bundle-verify box_bundle || :
    step paper-evidence mk paper-evidence || ok=0
    cp -f "$CLONE/config/claims.json" "$RUN/regenerated_claims.json" 2>/dev/null
    step verify-paper mk verify-paper VERIFY_PAPER_JSON="$RUN/verify-paper.json" || :
    step compile mk compile COMPILE_TYPE=all BUILD_SNAPSHOT="$RUN/build-snapshot.json" || :
    cp -f "$CLONE/.scitex/writer/00_shared/claims_rendered.tex" "$RUN/compiled_claims_rendered.tex" 2>/dev/null
    for pdf in 01_manuscript/manuscript.pdf 02_supplementary/supplementary.pdf; do
        [ -f "$CLONE/.scitex/writer/$pdf" ] && cp -f "$CLONE/.scitex/writer/$pdf" "$RUN/"
    done
    step box1-slice box_slice || :
    step box1-slice-compare box_compare || :
    step box1-tamper box_tamper || :
    step box1-restore box_restore || :
    # Tracked files the whole run changed (after the restore), with their
    # diffs: the receipt separates regenerated outputs from drift.
    git -C "$CLONE" status --porcelain --untracked-files=no >"$RUN/tracked_changes.txt"
    git -C "$CLONE" diff --no-color -- . ':!*.pdf' ':!*.tex' ':!*claims.json' >"$RUN/tracked_changes.diff"
    versions >"$RUN/versions.jsonl" 2>"$RUN/logs/versions.log"
    cp -f "$CLONE/.scitex/writer/00_shared/scitex_writer_version.tex" "$RUN/" 2>/dev/null
fi
PG_VERSION=$("$PG_BIN/postgres" --version | sed -E 's/^[^0-9]*([0-9][0-9.]*).*/\1/')
step cleanup cleanup
trap - EXIT
printf '%s\n' "$(($(date +%s) - T0))" >"$RUN/total_seconds"

cd "$ROOT" && "$BOOT_PY" -m scripts._self_proof receipt \
    --run "$RUN" --out "$OUT" --repo "$REPO" --ref "$REF" --work "$WORK" \
    --store "throwaway PostgreSQL $PG_VERSION cluster, socket-only, port $PORT"
rc=$?
[ $ok = 1 ] || rc=1
exit $rc
