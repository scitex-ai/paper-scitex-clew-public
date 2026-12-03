#!/usr/bin/env python3
"""E1 (capture) and E2 (minimal, sufficient claim slices): DEVELOPMENT values.

Reads the archived batch-2 A3 replay (``CONFIG.DEV_RUNS.E2_BATCH2``: 12
directories ``cur-A3-p<k>-r<j>``, clew 0.30.0) and writes the evidence the
manuscript's E1/E2 claims are minted from:

    data/paper_e1_e2_slices/summary.json            flat values, CIs, provenance
    data/paper_e1_e2_slices/e2_slices_per_claim.csv one row per (claim, level)

Nothing is re-implemented. The numbers come from the instrument that printed
the dev-run tables:

- E1 session-script recall/precision and E2 sufficiency:
  ``scripts._batch_eval._replay_table.collect`` (the ``replay-table`` rows).
  E1 is reported as mean and SAMPLE sd over the runs, as ``replay-table``
  prints it (``_ms``: ``statistics.mean`` / ``statistics.stdev``).
- E2 minimality and size: ``scripts._batch_eval._minimality.summarize`` per
  directory, pooled over directories exactly as ``minimality-table`` pools
  them (lists concatenated, ``statistics.median``). The size ratios are the
  instrument's per-claim ``ratios`` (``slice_size`` / ``raw_material``).
- E2 confidence intervals: ``stx.stats.bootstrap_ci`` (scitex-stats >= 1.2.0),
  resampling CLAIMS with replacement; seed, resamples, level and method come
  from ``CONFIG.BOOTSTRAP`` (config/BOOTSTRAP.yaml). Size medians: the
  per-claim ratios, statistic ``median``. Minimality: the pooled fraction
  sum(necessary) / sum(decided), resampling each ablated claim's
  (necessary, decided) pair together. Claims of one run or project are not
  independent; the interval treats the claim as the resampling unit. An input
  without variation (every feasible claim sufficient) has no bootstrap
  interval; that is recorded with its reason instead of an interval.

Primary level is L1. The size medians pool every claim with a level-1 slice,
the infeasible ones included, because that is how ``minimality-table``
computes the medians the dev-run docs report.

Records: docs/dev-runs/2026-11-19-rebuild-clew030.md ("E1 / E2 on the batch-2
A3 replay"), docs/dev-runs/2026-11-19-rebuild-clew031.md ("E2 size against raw
views"). Size-metric definitions: docs/study-plans/e2-e5-and-evaluation-
protocol.md sections 2.1 / 2.2.

Run from the repository root (``@stx.session`` loads ``./config/*.yaml``)::

    SCITEX_STORE_DSN=<private store> python scripts/paper/summarise_e1_e2_slices.py
"""

from __future__ import annotations

import statistics as st
import sys
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd
import scitex as stx

# Repo-root anchor. NEVER count parent directories here; see
# scripts/_shared/_paths.py for the rule and the incident behind it.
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

from _shared._paths import project_root

PROJECT_ROOT = project_root(__file__)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts._batch_eval import _minimality as mn
from scripts._batch_eval import _replay_table as rt

OUTPUT_DIR = PROJECT_ROOT / "data" / "paper_e1_e2_slices"

#: replay-table label and minimality-table prefix of the batch-2 A3 replay
LABEL = "cur-A3"
#: the primary slice level (study plan section 2)
LEVEL = "1"
PACKAGES = ("scitex", "scitex-session", "scitex-io", "scitex-clew", "scitex-stats")


def unwrap_namespace(cfg, name):
    """``CONFIG.<name>`` with the file's own top-level ``<name>:`` key removed.

    config/DEV_RUNS.yaml and config/TARGETS.yaml wrap their content in a
    top-level key of the same name, so ``load_configs`` yields
    ``CONFIG.DEV_RUNS.DEV_RUNS``. Only that exact single-key shape is unwrapped;
    anything else is returned unchanged and a missing key then fails loudly.
    """
    sub = cfg[name]
    keys = list(sub.keys())
    return sub[name] if keys == [name] else sub


def mean_sd(xs):
    """(mean, sample sd, n) of the non-None values, as ``replay-table`` prints."""
    xs = [x for x in xs if x is not None]
    return st.mean(xs), (st.stdev(xs) if len(xs) > 1 else None), len(xs)


#: summary key of each E2 size median -> its list in the pooled minimality table
SIZE_CI_KEYS = {
    "e2_size_files_median": "files_vs_raw_neither",
    "e2_size_files_all_median": "files_vs_raw",
    "e2_size_bytes_median": "bytes_vs_raw",
    "e2_size_bytes_noinputs_median": "bytes_vs_raw_no_inputs",
}


def pooled_fraction(necessary, decided):
    """Pooled minimality of a (re)sample of claims: sum(necessary) / sum(decided)."""
    return float(np.sum(necessary) / np.sum(decided))


def bootstrap_kwargs(boot) -> dict:
    """``stx.stats.bootstrap_ci`` keywords from ``CONFIG.BOOTSTRAP``."""
    return {
        "seed": int(boot["SEED"]),
        "n_resamples": int(boot["N_RESAMPLES"]),
        "confidence": float(boot["CONFIDENCE"]),
        "method": str(boot["METHOD"]),
    }


def compute_e2_intervals(P: dict, l1: pd.DataFrame, boot) -> dict:
    """Bootstrap CIs of the level-1 E2 minimality fraction, sufficiency and size medians.

    ``{summary key: bootstrap_ci result}``, or ``{"interval": None, "reason":
    ..., "n": ...}`` where the input has no variation. The caller checks each
    estimate against the instrument's point value.
    """
    kw = bootstrap_kwargs(boot)
    out = {}
    for key, pooled_key in SIZE_CI_KEYS.items():
        out[key] = stx.stats.bootstrap_ci(P[pooled_key], "median", **kw)
    ablated = l1[l1["n_decided"].fillna(0) > 0]
    out["e2_minimality_frac"] = stx.stats.bootstrap_ci(
        ablated["n_necessary"].to_numpy(dtype=float),
        pooled_fraction,
        data2=ablated["n_decided"].to_numpy(dtype=float),
        paired=True,
        **kw,
    )
    feasible = l1[l1["feasible"]]["sufficient"].astype(float)
    if feasible.nunique() < 2:
        out["e2_sufficiency_frac"] = {
            "interval": None,
            "reason": "every feasible claim has the same outcome; the bootstrap "
            "distribution is constant, so no interval is reported",
            "n": int(feasible.size),
        }
    else:
        out["e2_sufficiency_frac"] = stx.stats.bootstrap_ci(
            feasible.to_numpy(), "mean", **kw
        )
    return out


def load_run_dirs(root: Path) -> dict:
    """``{dir name: {"summary", "minimality"}}`` via stx.io.load (hash-recorded)."""
    runs = {}
    for d in sorted(root.glob(f"{LABEL}-*")):
        ev = d / "evaluation"
        runs[d.name] = {
            "summary": stx.io.load(str(ev / "summary.json")),
            "minimality": stx.io.load(str(ev / "minimality.json")),
        }
    if not runs:
        raise FileNotFoundError(f"no {LABEL}-* directories under {root}")
    return runs


def pool_minimality(runs: dict) -> dict:
    """Per-level pooled minimality/size, as ``_minimality.table`` pools them."""
    keys = ("bytes_vs_raw", "files_vs_raw", *mn.VIEW_RATIOS)
    pooled = {
        lvl: {"claims": 0, "ablated": 0, "decided": 0, "necessary": 0,
              "unnecessary": {}, "exec_only": 0, **{k: [] for k in keys}}
        for lvl in mn.LEVELS
    }  # fmt: skip
    for r in runs.values():
        for lvl, d in mn.summarize(r["minimality"]).items():
            P = pooled[lvl]
            for k in ("claims", "ablated", "decided", "necessary", "exec_only"):
                P[k] += d[k]
            for k in keys:
                P[k] += d[k]
            for c, n in d["unnecessary"].items():
                P["unnecessary"][c] = P["unnecessary"].get(c, 0) + n
    return pooled


def per_claim_rows(runs: dict) -> list[dict]:
    """One row per (directory, claim, level): sufficiency, necessity, size."""
    rows = []
    for name, r in runs.items():
        m, s = r["minimality"], r["summary"]
        raw = m["raw"]
        proj = rt._PROJ.search(s["cell"]).group(1)
        for cid, row in m["claims"].items():
            suff = ((s["e2"]["claims"].get(cid) or {}).get("sufficiency")) or {}
            for lvl in mn.LEVELS:
                x = row.get(lvl) or {}
                mm = x.get("minimality") or {}
                size = x.get("size") or {}
                ratios = x.get("ratios") or {}
                out = {
                    "run_dir": name,
                    "project": proj,
                    "claim_id": cid,
                    "level": int(lvl),
                    "feasible": bool(suff.get("feasible")),
                    "sufficient": bool(suff.get("sufficient")) if suff.get("feasible") else None,
                    "infeasible_reason": None if suff.get("feasible") else suff.get("reason"),
                    "minimality_skipped": mm.get("skipped"),
                    "n_necessary": mm.get("n_necessary"),
                    "n_decided": mm.get("n_decided"),
                    "slice_nodes": size.get("nodes"),
                }  # fmt: skip
                for v in mn.VIEWS:
                    sv = size if v == "all" else (size.get("views") or {}).get(v)
                    rv = raw if v == "all" else (raw.get("views") or {}).get(v)
                    suffix = "" if v == "all" else f"_{v}"
                    out[f"slice_files_{v}"] = (
                        (sv.get("reviewer_files") if v == "all" else sv.get("files"))
                        if sv
                        else None
                    )
                    out[f"slice_bytes_{v}"] = sv.get("bytes") if sv else None
                    out[f"raw_files_{v}"] = rv.get("files") if rv else None
                    out[f"raw_bytes_{v}"] = rv.get("bytes") if rv else None
                    out[f"files_vs_raw_{v}"] = ratios.get(f"files_vs_raw{suffix}")
                    out[f"bytes_vs_raw_{v}"] = ratios.get(f"bytes_vs_raw{suffix}")
                rows.append(out)
    return rows


def summarise(root: Path, targets_e2, boot) -> tuple[dict, pd.DataFrame]:
    """The flat summary and the per-claim table of one archived replay root."""
    runs = load_run_dirs(root)

    # E1 + sufficiency: the replay-table instrument, pooled over projects in
    # the same order as replay-table's "all" row.
    per = rt.collect(root, LABEL)
    recall = [x for p in sorted(per) for x in per[p]["recall"]]
    precision = [x for p in sorted(per) for x in per[p]["precision"]]
    r_mean, r_sd, r_n = mean_sd(recall)
    p_mean, p_sd, p_n = mean_sd(precision)
    feas = sum(per[p]["feas"] for p in per)
    suff = sum(per[p]["suff"] for p in per)
    infeasible = sum(per[p]["infeasible"] for p in per)
    n_runs = sum(per[p]["runs"] for p in per)

    # Minimality + size at L1: the minimality-table instrument.
    P = pool_minimality(runs)[LEVEL]
    med = {
        k: st.median(P[k]) for k in ("files_vs_raw", "bytes_vs_raw", *mn.VIEW_RATIOS)
    }

    rows = per_claim_rows(runs)
    df = pd.DataFrame(rows)

    # Internal consistency: the per-claim table and the instruments agree.
    l1 = df[df["level"] == int(LEVEL)]
    assert len(l1) == feas + infeasible == P["claims"], (
        len(l1),
        feas,
        infeasible,
        P["claims"],
    )
    assert int(l1["sufficient"].fillna(False).sum()) == suff
    assert int((~l1["feasible"]).sum()) == infeasible
    assert l1["n_necessary"].fillna(0).sum() == P["necessary"]
    assert l1["n_decided"].fillna(0).sum() == P["decided"]
    assert st.median(l1["files_vs_raw_neither"].dropna()) == med["files_vs_raw_neither"]

    # Bootstrap CIs; each estimate must equal the instrument's point value.
    ci = compute_e2_intervals(P, l1, boot)
    for key, pooled_key in SIZE_CI_KEYS.items():
        assert ci[key]["estimate"] == med[pooled_key], (key, ci[key], med[pooled_key])
    assert np.isclose(
        ci["e2_minimality_frac"]["estimate"], P["necessary"] / P["decided"]
    ), ci["e2_minimality_frac"]
    ci_flat = {}
    for key, res in ci.items():
        if "ci_lower" in res:
            ci_flat[f"{key}_ci_lower"] = res["ci_lower"]
            ci_flat[f"{key}_ci_upper"] = res["ci_upper"]
    kw = bootstrap_kwargs(boot)

    t = {
        k: float(targets_e2[k])
        for k in ("SUFFICIENCY_MIN", "MINIMALITY_MIN", "SIZE_BYTES_MAX")
    }
    summary = {
        "material": "development",
        "description": "E1 capture and E2 claim slices on the batch-2 A3 replay (clew 0.30.0)",
        # E1 (session-script units; mean and sample sd over runs)
        "e1_statistic": "mean and sample sd over runs (replay-table _ms)",
        "e1_recall_mean": r_mean,
        "e1_recall_sd": r_sd,
        "e1_precision_mean": p_mean,
        "e1_precision_sd": p_sd,
        "e1_n_scored_recall": r_n,
        "e1_n_scored_precision": p_n,
        "e1_n_runs": n_runs,
        "e1_n_projects": len(per),
        # E2 sufficiency (level-1 slices)
        "e2_n_claims": feas + infeasible,
        "e2_n_feasible": feas,
        "e2_n_sufficient": suff,
        "e2_n_infeasible": infeasible,
        "e2_sufficiency_frac": suff / feas if feas else None,
        # E2 minimality (L1 node ablation, pooled)
        "e2_level": int(LEVEL),
        "e2_minimality_necessary": P["necessary"],
        "e2_minimality_decided": P["decided"],
        "e2_minimality_frac": P["necessary"] / P["decided"] if P["decided"] else None,
        "e2_n_claims_ablated": P["ablated"],
        "e2_unnecessary_by_class": dict(sorted(P["unnecessary"].items())),
        "e2_unnecessary_input": P["unnecessary"].get("input", 0),
        "e2_unnecessary_code": P["unnecessary"].get("code", 0),
        "e2_unnecessary_run": P["unnecessary"].get("run", 0),
        "e2_exec_only": P["exec_only"],
        # E2 size (L1 per-claim medians of slice/raw)
        "e2_size_n_claims": len(P["files_vs_raw_neither"]),
        "e2_size_files_median": med["files_vs_raw_neither"],
        "e2_size_files_all_median": med["files_vs_raw"],
        "e2_size_files_no_run_dirs_median": med["files_vs_raw_no_run_dirs"],
        "e2_size_files_no_inputs_median": med["files_vs_raw_no_inputs"],
        "e2_size_bytes_median": med["bytes_vs_raw"],
        "e2_size_bytes_no_run_dirs_median": med["bytes_vs_raw_no_run_dirs"],
        "e2_size_bytes_noinputs_median": med["bytes_vs_raw_no_inputs"],
        "e2_size_bytes_neither_median": med["bytes_vs_raw_neither"],
        # E2 bootstrap CIs (stx.stats.bootstrap_ci; the claim is resampled)
        **ci_flat,
        "e2_ci_level_pct": 100 * kw["confidence"],
        "e2_ci_n_resamples": kw["n_resamples"],
        "e2_ci_seed": kw["seed"],
        "e2_ci_method": kw["method"],
        "e2_ci_resampling_unit": "claim",
        "e2_ci": ci,
        # PROPOSED targets (config/TARGETS.yaml), not frozen
        "e2_target_sufficiency": t["SUFFICIENCY_MIN"],
        "e2_target_minimality": t["MINIMALITY_MIN"],
        "e2_target_size_bytes": t["SIZE_BYTES_MAX"],
        # the same targets in percent, as the manuscript states them
        "e2_target_sufficiency_pct": 100 * t["SUFFICIENCY_MIN"],
        "e2_target_minimality_pct": 100 * t["MINIMALITY_MIN"],
        "e2_target_size_bytes_pct": 100 * t["SIZE_BYTES_MAX"],
        "provenance": {
            "run_root": str(root),
            "run_dirs": sorted(runs),
            "archived_clew_version": "0.30.0",
            "archived_image": sorted(
                {r["summary"].get("image") for r in runs.values()}
            ),
            "instrument": {
                "e1_and_sufficiency": "scripts._batch_eval._replay_table.collect",
                "minimality_and_size": "scripts._batch_eval._minimality.summarize",
                "size_definitions": "scripts._batch_eval._minimality.slice_size / raw_material",
                "confidence_intervals": "scitex_stats.bootstrap_ci (stx.stats.bootstrap_ci)",
            },
            "versions": {p: metadata.version(p) for p in PACKAGES},
            "records": [
                "docs/dev-runs/2026-11-19-rebuild-clew030.md",
                "docs/dev-runs/2026-11-19-rebuild-clew031.md",
            ],
        },
    }
    return summary, df


@stx.session
def main(
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    """Write data/paper_e1_e2_slices/{summary.json,e2_slices_per_claim.csv}."""
    dev = unwrap_namespace(CONFIG, "DEV_RUNS")
    targets = unwrap_namespace(CONFIG, "TARGETS")
    boot = unwrap_namespace(CONFIG, "BOOTSTRAP")
    root = Path(dev["E2_BATCH2"])
    summary, df = summarise(root, targets["E2"], boot)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stx.io.save(summary, str(OUTPUT_DIR / "summary.json"))
    stx.io.save(df, str(OUTPUT_DIR / "e2_slices_per_claim.csv"), index=False)
    logger.info(
        f"E1 R {summary['e1_recall_mean']:.2f} ± {summary['e1_recall_sd']:.2f} / "
        f"P {summary['e1_precision_mean']:.2f} ± {summary['e1_precision_sd']:.2f}; "
        f"sufficiency {summary['e2_n_sufficient']}/{summary['e2_n_feasible']} "
        f"(+{summary['e2_n_infeasible']} infeasible); minimality "
        f"{summary['e2_minimality_necessary']}/{summary['e2_minimality_decided']}; "
        f"size files(neither) {summary['e2_size_files_median']:.3g}, "
        f"bytes(all) {summary['e2_size_bytes_median']:.3g}; "
        f"{summary['e2_ci_level_pct']:g}% bootstrap CIs: minimality "
        f"[{summary['e2_minimality_frac_ci_lower']:.2f}, "
        f"{summary['e2_minimality_frac_ci_upper']:.2f}], size files(neither) "
        f"[{summary['e2_size_files_median_ci_lower']:.3g}, "
        f"{summary['e2_size_files_median_ci_upper']:.3g}]"
    )
    return 0


if __name__ == "__main__":
    main()

# EOF
