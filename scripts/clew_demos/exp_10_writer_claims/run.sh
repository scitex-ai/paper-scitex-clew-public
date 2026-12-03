#!/usr/bin/env bash
# End-to-end: claims registered through scitex-writer, verified by scitex-clew,
# rendered by scitex-live-paper (provider-neutral contract, clew evidence
# provider).
#
# Story: a small study runs two @session steps, the author writes the results
# section and registers its numbers through scitex-writer (Python API and the
# MCP tool). Then a late-enrolled participant is added to the cohort data and
# the cohort step re-runs, so the registered "n" no longer matches its source.
#
# Usage:  run.sh <out_dir>
# Needs:  SCITEX_STORE_DSN -> a disposable PostgreSQL store; $PYTHON (default
#         python3) with scitex-writer, scitex-clew>=0.35, scitex-live-paper>=0.4.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT=$(realpath -m "${1:?usage: run.sh <out_dir>}")
PY=${PYTHON:-python3}
BIN=$(dirname "$("$PY" -c 'import sys; print(sys.executable)')")
ROOT="$OUT/study"

: "${SCITEX_STORE_DSN:?set SCITEX_STORE_DSN to a disposable store}"
TEXLIVE_SIF=${TEXLIVE_SIF:-$HOME/.scitex/writer/containers/texlive.sif}
[ -f "$TEXLIVE_SIF" ] || {
    echo "no LaTeX image at $TEXLIVE_SIF (scitex-writer containers install texlive)" >&2
    exit 1
}

rm -rf "$OUT"
mkdir -p "$ROOT"
cp -r "$HERE/project_template/data" "$HERE/project_template/scripts" "$ROOT/"
# The project marker clew and scitex-session resolve the study root from.
printf '[project]\nname = "writer-claims-demo"\nversion = "0"\n' >"$ROOT/pyproject.toml"

echo "== 1. pipeline"
(cd "$ROOT" && "$PY" scripts/01_score_accuracy.py && "$PY" scripts/02_summarize_cohort.py)

echo "== 2. manuscript workspace"
"$BIN/scitex-writer" create-project "$ROOT" --git-strategy none --yes >"$OUT/create_project.log" 2>&1
WS="$ROOT/.scitex/writer"
cp "$HERE/project_template/manuscript/results.tex" "$WS/01_manuscript/contents/results.tex"

echo "== 3. register claims through scitex-writer (API + MCP)"
"$PY" "$HERE/register_claims.py" "$WS" "$ROOT" | tee "$OUT/register_claims.log"

echo "== 4. late enrolment: append S21 to the cohort data, re-run step 2"
tail -n +2 "$ROOT/data/late_enrolment.csv" >>"$ROOT/data/cohort.csv"
(cd "$ROOT" && "$PY" scripts/02_summarize_cohort.py)

echo "== 5. clew verify (exit code recorded, not hidden)"
set +e
(cd "$ROOT" && "$BIN/clew" verify >"$OUT/clew_verify.txt" 2>&1)
echo "clew verify exit: $?" | tee -a "$OUT/clew_verify.txt"
set -e

echo "== 6. PDF: \\vclaim values rendered by scitex-writer from the clew store"
"$PY" "$HERE/render_claims.py" "$WS"
PDF_DIR="$OUT/pdf"
mkdir -p "$PDF_DIR"
# Loaded the way writer's packages.tex loads it: a plain top-level \input.
cp -f "$WS/00_shared/claims_rendered.tex" "$PDF_DIR/claims_rendered.tex"
cp -f "$WS/01_manuscript/contents/results.tex" "$PDF_DIR/results.tex"
printf '%s\n' '\documentclass{article}' '\usepackage[T1]{fontenc}' \
    '\usepackage{xcolor}' '\usepackage[hidelinks]{hyperref}' \
    '\input{claims_rendered.tex}' '\begin{document}' '\input{results.tex}' \
    '\end{document}' >"$PDF_DIR/manuscript.tex"
# The writer's own LaTeX toolchain image (scitex-writer containers install texlive).
(cd "$PDF_DIR" && apptainer exec --bind "$OUT" "$TEXLIVE_SIF" \
    pdflatex -interaction=nonstopmode -halt-on-error manuscript.tex >pdflatex.log 2>&1)

echo "== 7. bundle + live-paper render (clew evidence provider)"
mkdir -p "$OUT/bundle"
# clew's own export (written by every add_claim), not writer's 00_shared view.
cp -f "$ROOT/.scitex/clew/runtime/claims.json" "$OUT/bundle/claims.json"
cp -f "$PDF_DIR/manuscript.pdf" "$OUT/bundle/manuscript.pdf"
"$BIN/scitex-live-paper" render "$OUT/bundle" --out "$OUT/site" \
    --title "Writer claims demo" --evidence-provider clew --evidence-root "$ROOT"
echo "site: $OUT/site/claims.html"
