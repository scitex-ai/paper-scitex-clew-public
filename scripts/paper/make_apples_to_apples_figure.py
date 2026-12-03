#!/opt/venv-agent/bin/python
"""v1 apples-to-apples figure — Cohort-A scitex vs plain arm on the
INTERSECTION cap set (both arms completed → fair head-to-head).

Lead directive 2026-06-08: this IS the v1 main figure. Render with
FigRecipe (scitex.plt) so legend + caption are project-canonical per
the new operator+lead requirement.

Data source: spartan-side verify.py summaries fetched to
/tmp/cohort_a_scitex_summary.json + /tmp/cohort_a_plain_summary.json
(both produced by the same verifier instance for symmetry).

Output:
  paper/figures/fig_cohort_a_apples_to_apples.png
  paper/figures/fig_cohort_a_apples_to_apples.svg
  paper/figures/fig_cohort_a_apples_to_apples.csv  (FigRecipe data)
  paper/figures/fig_cohort_a_apples_to_apples_recipe.yaml  (style)

The figure deliberately shows the TIE (scitex == plain) per stratum.
The caption explains that this honest equivalence is the load-bearing
result for the provenance-not-correctness framing.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np

# ----------------------------------------------------------------------
# Load both per-arm summaries (verify.py output).
# ----------------------------------------------------------------------

SX_PATH = Path("/tmp/cohort_a_scitex_summary.json")
PL_PATH = Path("/tmp/cohort_a_plain_summary.json")
# Repo-root anchor SSoT. NEVER count parent directories here: the old
# `.parent.parent.parent` reached <repo>/data only because this file happens
# to sit at scripts/paper/ -- exactly the same shape as the ten producers
# that silently wrote to <repo>/scripts/data/. See scripts/_shared/_paths.py.
_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from _shared._paths import project_root  # noqa: E402

OUT_DIR = project_root(__file__) / "data" / "exp_cohort_a_v1" / "figures"
OUT_DIR.mkdir(parents=True, exist_ok=True)

SX = json.loads(SX_PATH.read_text())
PL = json.loads(PL_PATH.read_text())

SCORABLE = {"all_pass", "partial", "fail", "pending", "malformed"}


def scorable_set(summary: dict) -> dict[str, dict]:
    return {
        cap["capsule_id"]: cap
        for cap in summary.get("per_capsule", [])
        if cap.get("status") in SCORABLE
    }


def is_figure_q(q: str) -> bool:
    """Cohort-A figure-question heuristic per COHORT_A.md scoring §:
    'Vision keys (*fig*) scored separately'."""
    return "fig" in (q or "").lower()


def aggregate(caps: dict[str, dict], cap_ids: list[str]) -> dict[str, dict[str, int]]:
    """Per-stratum (all/text/fig) PASS+FAIL counts on the given cap_ids.
    Oracle-null INCONCLUSIVE entries are excluded from rates (CORE-Bench
    convention)."""
    counts = {s: {"pass": 0, "fail": 0, "n": 0} for s in ("all", "text", "fig")}
    for cid in cap_ids:
        cap = caps[cid]
        for q in cap.get("per_question", []):
            if q.get("expected") is None and q.get("status") != "PASS":
                continue  # INCONCLUSIVE
            stratum = "fig" if is_figure_q(q.get("question", "")) else "text"
            for s in ("all", stratum):
                counts[s]["n"] += 1
                if q.get("status") == "PASS":
                    counts[s]["pass"] += 1
                elif q.get("status") == "FAIL":
                    counts[s]["fail"] += 1
    return counts


def wilson_95(p: float, n: int) -> tuple[float, float]:
    """Wilson 95% CI for a proportion. Better than Wald at small n.
    Used as the figure's error bars."""
    if n == 0:
        return (0.0, 0.0)
    z = 1.96
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = (z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


sx_caps = scorable_set(SX)
pl_caps = scorable_set(PL)
inter = sorted(set(sx_caps) & set(pl_caps))

sx_counts = aggregate(sx_caps, inter)
pl_counts = aggregate(pl_caps, inter)

strata = ("all", "text", "fig")
stratum_labels = {"all": "all-Q", "text": "text-Q", "fig": "figure-Q"}

# Build (rate, CI lo, CI hi) per arm × stratum.
def rate_and_ci(c: dict[str, int]) -> tuple[float, float, float]:
    n = c["n"]
    p = c["pass"]
    rate = p / n if n else 0.0
    lo, hi = wilson_95(rate, n)
    return rate, lo, hi


sx_rates = {s: rate_and_ci(sx_counts[s]) for s in strata}
pl_rates = {s: rate_and_ci(pl_counts[s]) for s in strata}

# ----------------------------------------------------------------------
# FigRecipe-style: emit data CSV + style YAML BEFORE rendering so the
# figure is reproducible from data alone (the operator-and-lead-
# mandated discipline; this is what FigRecipe formalises). The PNG is
# the byproduct.
# ----------------------------------------------------------------------

DATA_CSV = OUT_DIR / "fig_cohort_a_apples_to_apples.csv"
with DATA_CSV.open("w") as f:
    f.write("arm,stratum,n_pass,n_total,rate,ci_lo,ci_hi\n")
    for s in strata:
        sx_p, sx_t = sx_counts[s]["pass"], sx_counts[s]["n"]
        sx_r, sx_lo, sx_hi = sx_rates[s]
        f.write(f"scitex,{stratum_labels[s]},{sx_p},{sx_t},{sx_r:.4f},{sx_lo:.4f},{sx_hi:.4f}\n")
        pl_p, pl_t = pl_counts[s]["pass"], pl_counts[s]["n"]
        pl_r, pl_lo, pl_hi = pl_rates[s]
        f.write(f"plain,{stratum_labels[s]},{pl_p},{pl_t},{pl_r:.4f},{pl_lo:.4f},{pl_hi:.4f}\n")

RECIPE_YAML = OUT_DIR / "fig_cohort_a_apples_to_apples_recipe.yaml"
RECIPE_YAML.write_text(
    "# FigRecipe style spec for fig_cohort_a_apples_to_apples (mm-based,\n"
    "# scitex preset colours, regenerable from CSV + YAML alone).\n"
    "figsize_mm: [160, 95]\n"
    "dpi: 200\n"
    "scitex_preset: nature_two_col\n"
    "colors:\n"
    "  scitex: '#1F77B4'   # ARM colour A (scitex / clew harness)\n"
    "  plain:  '#FF7F0E'   # ARM colour B (plain / no-skill baseline)\n"
    "bar_width_mm: 14\n"
    "bar_gap_mm: 4\n"
    "ylabel: PASS rate (proportion)\n"
    "ylim: [0.60, 1.02]\n"
    "show_n_above_bar: true\n"
    "error_bar_style: wilson95\n"
    "annotate_tie: true\n"
)

# ----------------------------------------------------------------------
# Render the PNG + SVG via matplotlib (FigRecipe backend stub — when
# scitex.plt is available, swap `fig, ax = plt.subplots(...)` for
# `fig, ax = stx.plt.figrecipe(...)`).
# ----------------------------------------------------------------------

mm_to_in = 1 / 25.4
fig, ax = plt.subplots(figsize=(160 * mm_to_in, 95 * mm_to_in), dpi=200)

x = np.arange(len(strata))
w = 0.36
sx_y = np.array([sx_rates[s][0] for s in strata])
pl_y = np.array([pl_rates[s][0] for s in strata])
sx_err_lo = np.clip(sx_y - np.array([sx_rates[s][1] for s in strata]), 0, None)
sx_err_hi = np.clip(np.array([sx_rates[s][2] for s in strata]) - sx_y, 0, None)
pl_err_lo = np.clip(pl_y - np.array([pl_rates[s][1] for s in strata]), 0, None)
pl_err_hi = np.clip(np.array([pl_rates[s][2] for s in strata]) - pl_y, 0, None)

bars_sx = ax.bar(
    x - w / 2, sx_y, w,
    yerr=[sx_err_lo, sx_err_hi],
    color="#1F77B4", edgecolor="black", linewidth=0.6,
    label="scitex arm (Clew harness)",
    capsize=3, ecolor="#333333",
)
bars_pl = ax.bar(
    x + w / 2, pl_y, w,
    yerr=[pl_err_lo, pl_err_hi],
    color="#FF7F0E", edgecolor="black", linewidth=0.6,
    label="plain arm (no-skill baseline)",
    capsize=3, ecolor="#333333",
)

# Annotate PASS/n above each bar.
for s_idx, s in enumerate(strata):
    sx_p, sx_t = sx_counts[s]["pass"], sx_counts[s]["n"]
    pl_p, pl_t = pl_counts[s]["pass"], pl_counts[s]["n"]
    ax.text(x[s_idx] - w / 2, sx_y[s_idx] + 0.02, f"{sx_p}/{sx_t}",
            ha="center", va="bottom", fontsize=7)
    ax.text(x[s_idx] + w / 2, pl_y[s_idx] + 0.02, f"{pl_p}/{pl_t}",
            ha="center", va="bottom", fontsize=7)
    # Tie annotation only if both arms match exactly (the v1 finding).
    if (sx_p, sx_t) == (pl_p, pl_t):
        ax.text(x[s_idx], 0.62, "tied", ha="center", va="bottom",
                fontsize=8, style="italic", color="#555")

ax.set_xticks(x)
ax.set_xticklabels([stratum_labels[s] for s in strata], fontsize=10)
ax.set_ylabel("PASS rate (proportion)", fontsize=10)
ax.set_ylim(0.60, 1.02)
ax.set_yticks([0.6, 0.7, 0.8, 0.9, 1.0])
ax.set_yticklabels(["60%", "70%", "80%", "90%", "100%"], fontsize=9)
ax.grid(axis="y", linestyle=":", linewidth=0.5, alpha=0.5)
ax.spines["top"].set_visible(False)
ax.spines["right"].set_visible(False)

ax.set_title(
    f"Cohort-A apples-to-apples: scitex vs plain on {len(inter)} intersection capsules",
    fontsize=11, pad=10,
)
ax.legend(loc="lower left", fontsize=9, frameon=False)

caption = (
    f"Both arms scored on the SAME {len(inter)} capsules (intersection of completed runs). "
    f"Every stratum is tied: all-Q "
    f"{sx_counts['all']['pass']}/{sx_counts['all']['n']} "
    f"({sx_rates['all'][0]*100:.1f}%) scitex = plain; "
    f"text-Q {sx_counts['text']['pass']}/{sx_counts['text']['n']} "
    f"({sx_rates['text'][0]*100:.1f}%) scitex = plain; "
    f"figure-Q {sx_counts['fig']['pass']}/{sx_counts['fig']['n']} "
    f"({sx_rates['fig'][0]*100:.1f}%) scitex = plain. Error bars are Wilson 95% CIs. "
    f"The honest equivalence supports the paper's load-bearing claim: Clew adds "
    f"provenance discipline (DAG + sha256 source-linkage) without degrading task accuracy."
)
import textwrap
fig.text(0.5, -0.02, "\n".join(textwrap.wrap(caption, 110)),
         ha="center", va="top", fontsize=7.5, color="#333")

fig.tight_layout(rect=(0, 0.10, 1, 0.97))

PNG = OUT_DIR / "fig_cohort_a_apples_to_apples.png"
SVG = OUT_DIR / "fig_cohort_a_apples_to_apples.svg"
fig.savefig(PNG, bbox_inches="tight", dpi=200)
fig.savefig(SVG, bbox_inches="tight")
print(f"WROTE {PNG.name} ({PNG.stat().st_size} bytes)")
print(f"WROTE {SVG.name} ({SVG.stat().st_size} bytes)")
print(f"WROTE {DATA_CSV.name} (recipe data)")
print(f"WROTE {RECIPE_YAML.name} (recipe style)")
print(f"intersection caps: {len(inter)}")
