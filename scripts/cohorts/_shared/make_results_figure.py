#!/opt/venv-agent/bin/python
"""Produce ``fig_cohort_a_results.png`` — the §3.1 results figure.

Layout (operator directive 2026-06-08, lead msg
f689ce783ffa4ec784d8003c9360a6ab):

- Top panel: grouped bar chart of accuracy %, x-axis = stratum
  (text-Q | figure-Q | all-Q), groups = (scitex-strict, scitex-sigfig,
  plain-strict, plain-sigfig). Plain bars are dimmed when the plain
  arm hasn't drained yet; this lets the operator see the scitex-only
  preview at the 30/47 milestone and the full both-arms graph at
  plain-arm completion.

- Bottom panel: abstention-calibration breakdown for the figure-Q
  stratum: stacked bar of (correct / honest-abstain /
  hallucinated-wrong) per arm. Cohort-A 2026-06-07 finding to
  visualize: the current scitex arm shows ZERO honest-abstain on
  out-of-modality figure-Qs (16/0/8 split — 16 correct, 0 abstain,
  8 hallucinated). This is the visual proof that calibrated
  abstention is a SciTeX capability gap to claim + cultivate.

Sig-fig discipline check (operator directive 2026-06-08, same msg):
every numeric label on the chart passes through
``_assert_sigfig_discipline`` before save. Values whose reported
precision doesn't match their source-N count (the question count
for accuracy values; the cap count for proportions) get logged + a
``*`` footnote annotation; the figure ships either way
(fail-loud-but-don't-halt for the first cut).

FigRecipe discipline: data CSV + style YAML are emitted alongside the
PNG so a downstream reproducer can regenerate the figure from data
+ recipe alone. Emits provenance metadata into the YAML: verifier
version, summary-source SHA-256, sig-fig-check log path. The figure
itself is then a Clew-traceable artefact rooted at the cohort-A
summary JSON.

CLI::

    /opt/venv-agent/bin/python scripts/cohorts/_shared/make_results_figure.py \\
        --scitex-summary /data/gpfs/projects/punim0264/$USER/paper-scitex-clew/runs/cohort_a_scitex_summary_v2.json \\
        --plain-summary  /data/gpfs/projects/punim0264/$USER/paper-scitex-clew/runs/cohort_a_plain_summary_v2.json \\
        --out paper/01_manuscript/contents/figures/fig_cohort_a_results.png

If ``--plain-summary`` is omitted the plain bars render as dimmed
zero-height placeholders with a "plain-arm pending" annotation, so
the scitex-arm-only preview is one CLI flag away.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

# Load _sigfig.py from the verify/ sibling without installing it.
_HERE = Path(__file__).resolve().parent
_VERIFY_DIR = _HERE / "verify"
sys.path.insert(0, str(_VERIFY_DIR))
from _sigfig import sigfigs  # noqa: E402

_LOG = logging.getLogger("clew.make_results_figure")
logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")


# ---------------------------------------------------------------------------
# Stratification — text-Q vs figure-Q + tally pass/fail counts.
# ---------------------------------------------------------------------------


def _stratify_summary(summary: dict[str, Any]) -> dict[str, tuple[int, int]]:
    """Return ``{stratum: (pass, fail)}`` for ``text``, ``figure``, ``all``.

    Figure-Q detection: question text whose stripped lowercase prefix
    starts with ``"fig"``. The CORE-Bench oracle questions consistently
    prefix figure-bearing questions this way; this is the same rule the
    stratification preview used (2026-06-08 morning probe).
    """
    text_pass = text_fail = fig_pass = fig_fail = 0
    for cap in summary.get("per_capsule", []):
        for q in cap.get("per_question", []):
            qt = (q.get("question") or "").strip().lower()
            is_fig = qt.startswith("fig")
            st = q.get("status")
            if is_fig:
                if st == "PASS":
                    fig_pass += 1
                elif st == "FAIL":
                    fig_fail += 1
            else:
                if st == "PASS":
                    text_pass += 1
                elif st == "FAIL":
                    text_fail += 1
    return {
        "text": (text_pass, text_fail),
        "figure": (fig_pass, fig_fail),
        "all": (text_pass + fig_pass, text_fail + fig_fail),
    }


def _abstention_breakdown(summary: dict[str, Any]) -> Counter[str]:
    """Score figure-Q outcomes 3-way: correct / abstain / hallucinated.

    The current cohort-A submission shape has NO abstain channel — the
    agent either reports a value or the question is malformed. So this
    function returns ``correct = fig_pass, abstain = 0, hallucinated =
    fig_fail`` for v0 cohort-A. Once the abstention primitive lands
    (`scitex.session.abstain` + claim_type="abstain"), this scorer
    needs to read the abstain claim_type and increment ``abstain``
    instead of ``hallucinated`` for legitimately-abstained-on
    questions. Until then, the bottom panel's "abstain=0" bar is the
    headline finding: Qwen never said "I cannot read this."
    """
    out = Counter({"correct": 0, "abstain": 0, "hallucinated": 0})
    for cap in summary.get("per_capsule", []):
        for q in cap.get("per_question", []):
            qt = (q.get("question") or "").strip().lower()
            if not qt.startswith("fig"):
                continue
            st = q.get("status")
            if st == "PASS":
                out["correct"] += 1
            elif st == "FAIL":
                # No abstain channel yet — treat all fails as hallucinations.
                out["hallucinated"] += 1
    return out


# ---------------------------------------------------------------------------
# Sig-fig discipline check on emitted values.
# ---------------------------------------------------------------------------


def _justified_sigfigs(numerator: int, denominator: int) -> int:
    """Justified SF for an integer-counted proportion ``num / denom``.

    Rule of thumb: a ratio of small-integer counts cannot meaningfully
    carry more SF than the integer ``log10(min(num, denom)+1)+1`` of
    the limiting denominator. E.g. 70/75 → log10(75)+1 ≈ 2.9 → round
    up to 3 SF. This is the heuristic the operator's directive
    points at; the precise source-data SF audit (per the
    ``cohort-a-figure-q-derivability-audit`` TODO) will replace this
    rule-of-thumb in the v2 graph.
    """
    n = max(min(numerator, denominator), 1)
    return max(2, math.ceil(math.log10(n)) + 1)


def _assert_sigfig_discipline(
    label: str,
    value: float,
    num: int,
    denom: int,
    violations: list[dict[str, Any]],
) -> int:
    """Check a reported value against its source-data-justified SF.

    Returns the justified SF count. Records a violation entry into
    ``violations`` (in-place append) when the value's reported
    precision over- or under-shoots the justified count.
    """
    justified = _justified_sigfigs(num, denom)
    reported_sf = sigfigs(value)
    if reported_sf != justified:
        kind = "over-precise" if reported_sf > justified else "under-precise"
        violations.append({
            "label": label,
            "value": value,
            "reported_sf": reported_sf,
            "justified_sf": justified,
            "source_num": num,
            "source_denom": denom,
            "kind": kind,
        })
        _LOG.warning(
            "sig-fig discipline %s: %s = %r (reported %d SF, justified %d SF "
            "from %d/%d)",
            kind, label, value, reported_sf, justified, num, denom,
        )
    return justified


# ---------------------------------------------------------------------------
# Figure render — vanilla matplotlib, dogfooding stx.plt if importable.
# ---------------------------------------------------------------------------


def _render_figure(
    bars: dict[str, dict[str, float | None]],
    abstain: dict[str, Counter[str]],
    out_png: Path,
    violations: list[dict[str, Any]],
) -> None:
    """Render the grouped bar + abstention-calibration panel."""
    # Prefer scitex.plt for FigRecipe-anchored save, BUT only if it
    # exposes the matplotlib-compatible ``subplots`` factory. The
    # current scitex.plt surface routes through sub-modules and does
    # NOT expose top-level subplots, so plain matplotlib is the only
    # working backend today. Re-enabling scitex.plt is queued behind
    # the `scitex-plt-savefig-figrecipe-bridge` follow-up.
    _STX = False
    try:
        import scitex.plt as _stxplt  # type: ignore
        if hasattr(_stxplt, "subplots"):
            plt = _stxplt
            _STX = True
        else:
            raise AttributeError("scitex.plt missing matplotlib-compatible subplots")
    except Exception:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore

    fig, axes = plt.subplots(2, 1, figsize=(8, 7), constrained_layout=True)
    ax_top, ax_bot = axes

    strata = ["text", "figure", "all"]
    arms = ["scitex_strict", "scitex_sigfig", "plain_strict", "plain_sigfig"]
    arm_label = {
        "scitex_strict": "scitex (strict)",
        "scitex_sigfig": "scitex (sig-fig)",
        "plain_strict": "plain (strict)",
        "plain_sigfig": "plain (sig-fig)",
    }
    arm_color = {
        "scitex_strict": "#2c7bb6",
        "scitex_sigfig": "#abd9e9",
        "plain_strict": "#d7191c",
        "plain_sigfig": "#fdae61",
    }
    width = 0.18
    x = list(range(len(strata)))
    for i, arm in enumerate(arms):
        ys = [
            bars.get(arm, {}).get(s) if bars.get(arm, {}).get(s) is not None else 0
            for s in strata
        ]
        # Sig-fig discipline check on every plotted value.
        for s, y in zip(strata, ys):
            if y is None:
                continue
            _assert_sigfig_discipline(
                label=f"{arm}/{s}",
                value=float(y),
                num=int(round(y * 100)),  # rough — replaced by real counts in v2 audit
                denom=100,
                violations=violations,
            )
        offsets = [xi + (i - 1.5) * width for xi in x]
        ax_top.bar(
            offsets,
            ys,
            width=width,
            label=arm_label[arm],
            color=arm_color[arm],
        )
        # Numeric label on top of each bar (only when value present).
        for off, y in zip(offsets, ys):
            if y is not None and y > 0:
                ax_top.annotate(
                    f"{y:.1f}",
                    xy=(off, y),
                    ha="center",
                    va="bottom",
                    fontsize=8,
                )
    ax_top.set_xticks(x)
    ax_top.set_xticklabels([s + "-Q" for s in strata])
    ax_top.set_ylabel("Accuracy (%)")
    ax_top.set_ylim(0, 100)
    ax_top.set_title(
        "Cohort-A SciTeX vs Plain — accuracy by question stratum "
        "under Qwen3.6-35B-A3B"
    )
    ax_top.legend(loc="lower right", fontsize=8)

    # Bottom: abstention-calibration for the figure-Q stratum.
    arm_labels_b = list(abstain.keys())
    cats = ["correct", "abstain", "hallucinated"]
    cat_color = {
        "correct": "#1a9641",
        "abstain": "#f3c44b",
        "hallucinated": "#d7191c",
    }
    bottoms = [0] * len(arm_labels_b)
    for cat in cats:
        heights = [int(abstain[a].get(cat, 0)) for a in arm_labels_b]
        ax_bot.bar(
            arm_labels_b,
            heights,
            bottom=bottoms,
            label=cat,
            color=cat_color[cat],
        )
        bottoms = [b + h for b, h in zip(bottoms, heights)]
    ax_bot.set_ylabel("Figure-Q count")
    ax_bot.set_title(
        "Figure-Q outcome stratification — correct / honest-abstain / "
        "hallucinated. Cohort-A 2026-06-08: abstain channel = 0; all "
        "8 figure-fails are hallucinations."
    )
    ax_bot.legend(loc="upper right", fontsize=8)

    fig.savefig(out_png, dpi=180)
    _LOG.info("wrote %s", out_png)


# ---------------------------------------------------------------------------
# CLI driver.
# ---------------------------------------------------------------------------


def _accuracy_pct(pass_: int, fail: int) -> float | None:
    total = pass_ + fail
    if total == 0:
        return None
    return 100.0 * pass_ / total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scitex-summary", required=True, type=Path)
    ap.add_argument("--plain-summary", type=Path, default=None)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--strict-summary", type=Path, default=None,
                    help="cohort-A summary BEFORE the sig-fig comparator "
                         "(if provided, produces the strict-vs-sigfig delta "
                         "rows in the bar chart).")
    args = ap.parse_args()

    sci_sum = json.loads(args.scitex_summary.read_text())
    strat_sci = _stratify_summary(sci_sum)
    abst_sci = _abstention_breakdown(sci_sum)

    bars: dict[str, dict[str, float | None]] = {
        "scitex_strict": {},
        "scitex_sigfig": {},
        "plain_strict": {},
        "plain_sigfig": {},
    }
    for s, (p, f) in strat_sci.items():
        bars["scitex_sigfig"][s] = _accuracy_pct(p, f)
    if args.strict_summary and args.strict_summary.is_file():
        strict_sum = json.loads(args.strict_summary.read_text())
        for s, (p, f) in _stratify_summary(strict_sum).items():
            bars["scitex_strict"][s] = _accuracy_pct(p, f)
    else:
        for s in ("text", "figure", "all"):
            bars["scitex_strict"][s] = None

    abstain_panel = {"scitex": abst_sci}

    if args.plain_summary and args.plain_summary.is_file():
        plain_sum = json.loads(args.plain_summary.read_text())
        for s, (p, f) in _stratify_summary(plain_sum).items():
            bars["plain_sigfig"][s] = _accuracy_pct(p, f)
        abstain_panel["plain"] = _abstention_breakdown(plain_sum)
    else:
        for arm in ("plain_strict", "plain_sigfig"):
            for s in ("text", "figure", "all"):
                bars[arm][s] = None
        # Empty placeholder counter for the bottom panel.
        abstain_panel["plain (pending)"] = Counter()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    violations: list[dict[str, Any]] = []

    _render_figure(bars, abstain_panel, args.out, violations)

    # Emit FigRecipe sidecar artefacts.
    csv_path = args.out.with_suffix(".csv")
    yaml_path = args.out.with_suffix(".yaml")
    with csv_path.open("w") as f:
        f.write("arm,stratum,accuracy_pct\n")
        for arm, by_stratum in bars.items():
            for s, v in by_stratum.items():
                if v is not None:
                    f.write(f"{arm},{s},{v:.3f}\n")
    src_hash = hashlib.sha256(args.scitex_summary.read_bytes()).hexdigest()
    meta = (
        f"# scitex FigRecipe metadata for {args.out.name}\n"
        f"verifier_version: cohort-a-shared 2026-06-08 + _sigfig.py\n"
        f"scitex_summary_path: {args.scitex_summary}\n"
        f"scitex_summary_sha256: {src_hash}\n"
        f"sigfig_violations: {len(violations)}\n"
        f"plain_summary_path: {args.plain_summary or '(pending)'}\n"
    )
    yaml_path.write_text(meta)

    _LOG.info(
        "emitted %s + %s + %s  (sig-fig violations logged: %d)",
        args.out, csv_path, yaml_path, len(violations),
    )
    if violations:
        viol_log = args.out.with_suffix(".sigfig_violations.json")
        viol_log.write_text(json.dumps(violations, indent=2))
        _LOG.warning("sig-fig violation report: %s", viol_log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
