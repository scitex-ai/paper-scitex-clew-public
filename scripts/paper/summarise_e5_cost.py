#!/usr/bin/env python3
"""E5 (is it cheap?) -- development values for the manuscript, from the archived runs.

Reads the archived E5 runs named in ``config/DEV_RUNS.yaml`` and writes the
evidence the manuscript's E5 claims are minted from
(``scripts/_register_claims/_specs_e5.py``):

* ``data/paper_e5_cost/summary.json`` -- the values plus provenance;
* ``data/paper_e5_cost/e5_overhead.csv`` -- one row per workload (material,
  medians per condition, Clew overhead, Δ wall per session);
* ``data/paper_e5_cost/e5_verify.csv`` -- one row per verified claim (slice
  runs / files / nodes / bytes, project size, verify seconds), for Fig. 5.

Inputs (DEVELOPMENT material, made while the tools were being fixed):

* ``CONFIG.DEV_RUNS.DEV_RUNS.E5_OVERHEAD`` -- ``python -m scripts._cost_eval overhead``
  on scitex-clew 0.31.0 (docs/dev-runs/2026-11-19-rebuild-clew031.md,
  "E5 overhead on 0.31.0"); every ``<workload>/units/*/result.json``.
* ``CONFIG.DEV_RUNS.DEV_RUNS.E5_VERIFY`` -- ``python -m scripts._cost_eval verify`` on
  scitex-clew 0.26.0 (docs/dev-runs/2026-11-18-e5-cost.md, "Verification
  cost per claim"); every ``<project>/vproject.json``.

Every input file is read with ``stx.io.load`` (recorded with its hash) and
checked to be exactly what the instrument's own ``collect`` reads. The
numbers come from the instrument that printed the dev-run tables
(``scripts._cost_eval._report``): ``pooled_values`` for the per-material
Clew overhead, Δ wall per session and Clew-off session time;
``group_units`` / ``median`` / ``parity_bad`` for the per-workload table;
``verify_rows`` for the per-claim verify cost.

Reporting form (docs/study-plans/e2-e5-and-evaluation-protocol.md section 4,
provisional 2026-11-19): recording cost = a FIXED cost per session (Clew-on
minus Clew-off wall per session, the pooled median of the per-workload
``(full - noclew) / steps``) PLUS a cost per recorded input. Percent overhead
is secondary; its pre-set target (CONFIG.TARGETS.TARGETS.E5.OVERHEAD_WALL_MAX) was
missed.

Per-input cost -- NEW computation, not in the instrument
--------------------------------------------------------
The dev-run doc derived it by hand from four medians,
``((full - noclew) at N=1000 - (full - noclew) at N=10) / 990``, with no
uncertainty. Here it is a least-squares fit over the per-unit (per-run)
measurements of the synthetic one-part projects ``N{10,100,1000}-K1-<size>``
(K = 1: one session reads all N inputs, one session sums the part), done
separately for ``small`` (1 KiB payload) and ``large`` (1 MiB payload)
inputs:

    wall_s = b0 + b1 * clew_on + b2 * N + b3 * N * clew_on + e

``wall_s`` is a timed unit's wall time (sum over its sessions, as in the
instrument's tables), ``clew_on`` is 1 for the ``full`` condition and 0 for
``noclew``, warm-ups are excluded. ``b3`` -- the extra wall time per input
when Clew records -- is the per-input cost. Equivalent to fitting wall on N
per condition and differencing the slopes, but with all three N levels and
every repeat instead of two medians.

Uncertainty, two ways (both in summary.json):

* ``se``: the classical OLS standard error of ``b3`` (homoscedastic residual
  variance, n - 4 degrees of freedom);
* ``ci_lo`` / ``ci_hi``: a 95 % percentile bootstrap. Each of the
  ``BOOTSTRAP_REPS`` resamples draws units with replacement WITHIN each
  (N, condition) cell, keeping the design fixed, and refits ``b3``; seed
  ``BOOTSTRAP_SEED``. Units of the two conditions were run in one seeded
  random order and are not paired, so cells are resampled independently.

The manuscript cites the fitted ``b3`` with the bootstrap interval. The hand
derivation is recomputed too (``endpoint_medians_ms``) so the change of
estimator is visible next to the doc's 1.9 / 3.6 ms.

Verify cost: per claim, the median of the timed rounds of
``clew verify --strict`` with one claim left in the store; "real" claims are
those of the probe and agent-project material (not synthetic). The slowest
claim is the largest ``strict - floor`` (floor = ``clew --version``), the
quantity of the doc's matched-slice table.

Run (from the repo root, private store):

    SCITEX_STORE_DSN=... <pinned python> scripts/paper/summarise_e5_cost.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import scitex as stx

# Repo-root anchor. NEVER count parent directories here -- the rule and the
# incident it comes from are documented in scripts/_shared/_paths.py.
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

from scripts._cost_eval import _overhead, _report, _synth, _verify

OUTPUT_DIR = PROJECT_ROOT / "data" / "paper_e5_cost"

#: the overhead run's unit files and the verify run's project files
#: (the same globs as ``_overhead.collect`` / ``_verify.collect``)
OVERHEAD_GLOB = "*/units/*/result.json"
VERIFY_GLOB = "*/vproject.json"
MATERIALS = ("synth", "probe", "run")
REAL_MATERIALS = ("probe", "run")
SIZES = ("small", "large")
BOOTSTRAP_REPS = 10_000
CI_LEVEL = 0.95  # two-sided percentile-bootstrap interval
FLOAT64_BYTES = 8  # payload arrays are float64 (_synth.npy_bytes)
BOOTSTRAP_SEED = 20261118  # stx-allow: STX-NL001 (the run seed, a date)
#: the two conditions whose difference is the recording cost; their timed
#: units per workload are the repeats the manuscript states
REPEAT_CONDS = ("full", "noclew")
#: slices "of similar size": synthetic claims whose slice-node count is within
#: this fraction of the slowest claim's (verify run-structure comparison)
MATCHED_NODES_TOL = 0.2


# ---------------------------------------------------------------- inputs
def load_all(run_dir: Path, pattern: str, collect) -> list[dict]:
    """Every ``pattern`` file under ``run_dir`` via ``stx.io.load``, checked
    against the instrument's own ``collect`` (same files, same content)."""
    paths = sorted(run_dir.glob(pattern))
    if not paths:
        raise FileNotFoundError(f"no {pattern} under {run_dir}")
    rows = [dict(stx.io.load(str(p))) for p in paths]
    if rows != collect(run_dir):
        raise RuntimeError(f"stx.io.load and {collect.__module__}.collect disagree on {run_dir}")  # fmt: skip
    return rows


def clew_versions(env: dict) -> list[str]:
    """scitex-clew versions recorded in a run's ``env.json`` (both layouts the
    instrument writes: ``records`` and the legacy ``start`` / ``end``)."""
    recs = env.get("records") or [env[p] for p in ("start", "end") if p in env]
    return sorted({((r.get("container") or {}).get("packages") or {}).get("scitex-clew") for r in recs} - {None})  # fmt: skip


def one_version(env: dict, what: str) -> str:
    v = clew_versions(env)
    if len(v) != 1:
        raise RuntimeError(f"{what}: expected one scitex-clew version in env.json, got {v}")  # fmt: skip
    return v[0]


# ---------------------------------------------------------------- per-input fit
def _design(n_inputs: np.ndarray, clew_on: np.ndarray) -> np.ndarray:
    return np.column_stack([np.ones_like(n_inputs), clew_on, n_inputs, n_inputs * clew_on])  # fmt: skip


def fit_per_input_cost(units: list[dict], reps: int = BOOTSTRAP_REPS,
                       seed: int = BOOTSTRAP_SEED) -> dict:  # fmt: skip
    """Least-squares per-input Clew cost with its uncertainty (module docstring).

    ``units``: ``{"n_inputs", "cond" ("full" | "noclew"), "wall_s"}`` per timed
    unit. Returns seconds per input as ``slope_s``, its OLS ``se_s``, the 95 %
    stratified percentile-bootstrap ``ci_lo_s`` / ``ci_hi_s``, and ``b1_s``
    (the fitted Clew cost at N = 0, per workload)."""
    n_in = np.array([u["n_inputs"] for u in units], dtype=float)
    on = np.array([1.0 if u["cond"] == "full" else 0.0 for u in units])
    if {u["cond"] for u in units} != {"full", "noclew"}:
        raise ValueError("need units of both the full and the noclew condition")
    y = np.array([u["wall_s"] for u in units], dtype=float)
    X = _design(n_in, on)
    if np.linalg.matrix_rank(X) < 4:
        raise ValueError("design is rank-deficient: need >= 2 input counts per condition")  # fmt: skip
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    dof = len(y) - X.shape[1]
    if dof < 1:
        raise ValueError("fewer units than parameters + 1")
    sigma2 = float(((y - X @ beta) ** 2).sum()) / dof
    se = float(np.sqrt(sigma2 * np.linalg.inv(X.T @ X)[3, 3]))
    cells: dict = {}
    for i, key in enumerate(zip(n_in, on)):
        cells.setdefault(key, []).append(i)
    rng = np.random.default_rng(seed)
    boot = np.empty(reps)
    for b in range(reps):
        idx = np.concatenate([rng.choice(ix, size=len(ix), replace=True) for ix in cells.values()])  # fmt: skip
        boot[b] = np.linalg.lstsq(X[idx], y[idx], rcond=None)[0][3]
    tail = 100 * (1 - CI_LEVEL) / 2
    lo, hi = np.percentile(boot, [tail, 100 - tail])
    return {"slope_s": float(beta[3]), "se_s": se, "ci_lo_s": float(lo), "ci_hi_s": float(hi),
            "b1_s": float(beta[1]), "n_units": len(y), "dof": dof,
            "n_inputs_levels": sorted({int(v) for v in n_in}),
            "units_per_cell": {f"N{int(k[0])}/{'full' if k[1] else 'noclew'}": len(v) for k, v in sorted(cells.items())},
            "bootstrap_reps": reps, "bootstrap_seed": seed,
            "ci_level_pct": round(100 * CI_LEVEL)}  # fmt: skip


def display_units(fit: dict, payload_bytes: int) -> dict:
    """The per-input values in the units the manuscript states them in.

    The fit is kept in seconds and the payload in bytes; these are the same
    numbers in milliseconds, KiB and MiB, so that every claim minted from
    them has a JSON-pointer locator to its own value."""
    return {"slope_ms": 1e3 * fit["slope_s"], "ci_lo_ms": 1e3 * fit["ci_lo_s"],
            "ci_hi_ms": 1e3 * fit["ci_hi_s"], "payload_kib": payload_bytes / 1024,
            "payload_mib": payload_bytes / 1024**2}  # fmt: skip


def per_input_units(g: dict, size: str) -> list[dict]:
    """The timed full / noclew units of the synthetic K = 1 projects of ``size``."""
    out = []
    for key, by in g.items():
        src = next(r["source"] for rs in by.values() for r in rs)
        kind, _, spec = src.partition(":")
        if kind != "synth":
            continue
        p = _synth.parse(spec)
        if p["k"] != 1 or p["size"] != size:
            continue
        for cond in ("full", "noclew"):
            out += [{"key": key, "n_inputs": p["n"], "cond": cond, "wall_s": r["wall_s"]} for r in by.get(cond, [])]  # fmt: skip
    return out


def endpoint_medians(g: dict, size: str, lo: int = 10, hi: int = 1_000) -> float:
    """The dev-run doc's hand derivation, in code: seconds per input from the
    four workload medians at N = ``lo`` and N = ``hi`` (K = 1)."""
    d = {}
    for n in (lo, hi):
        by = g[f"synth_n{n}_k1_{size}"]
        d[n] = _report.median([r["wall_s"] for r in by["full"]]) - _report.median([r["wall_s"] for r in by["noclew"]])  # fmt: skip
    return (d[hi] - d[lo]) / (hi - lo)


def repeats_per_condition(g: dict, conds: tuple[str, ...] = REPEAT_CONDS) -> int:
    """Timed units (warm-ups dropped) per workload and condition: the one value
    shared by every workload x condition, or raise (no silent pick)."""
    counts = {(key, c): len(by.get(c, [])) for key, by in g.items() for c in conds}
    distinct = set(counts.values())
    if len(distinct) != 1:
        raise ValueError(f"repeats differ across workloads x conditions: {counts}")
    return distinct.pop()


def matched_slices(ok: pd.DataFrame, tol: float = MATCHED_NODES_TOL) -> dict:
    """Verification time across synthetic slices of similar size but different
    run structure: the claims whose slice-node count is within ``tol`` of the
    slowest synthetic claim's, and the fold change in time above the CLI floor
    from the fastest of them to the slowest."""
    synth = ok[ok["material"] == "synth"]
    slowest = synth.loc[synth["strict_minus_floor_s"].idxmax()]
    ref = slowest["slice_nodes"]
    grp = synth[(synth["slice_nodes"] - ref).abs() <= tol * ref]
    fastest = grp.loc[grp["strict_minus_floor_s"].idxmin()]
    return {"nodes_tol": tol, "n_claims": len(grp),
            "nodes_min": int(grp["slice_nodes"].min()), "nodes_max": int(grp["slice_nodes"].max()),
            "runs_min": int(grp["slice_runs"].min()), "runs_max": int(grp["slice_runs"].max()),
            "fastest": {"project": fastest["project"], "claim_id": fastest["claim_id"],
                        "slice_runs": int(fastest["slice_runs"]), "slice_nodes": int(fastest["slice_nodes"]),
                        "strict_minus_floor_s": float(fastest["strict_minus_floor_s"])},
            "slowest": {"project": slowest["project"], "claim_id": slowest["claim_id"],
                        "slice_runs": int(slowest["slice_runs"]), "slice_nodes": int(slowest["slice_nodes"]),
                        "strict_minus_floor_s": float(slowest["strict_minus_floor_s"])},
            "slowest_over_fastest": float(slowest["strict_minus_floor_s"] / fastest["strict_minus_floor_s"])}  # fmt: skip


# ---------------------------------------------------------------- tables
def overhead_table(rows: list[dict]) -> pd.DataFrame:
    """One row per workload: medians per condition and the overhead columns of
    the instrument's wall-time table (``_report.overhead_tables``)."""
    g = _report.group_units(rows)
    bad = _report.parity_bad(g)
    out = []
    for key in sorted(g):
        by = g[key]
        first = next(r for rs in by.values() for r in rs)
        m = {c: _report.median([r["wall_s"] for r in by.get(c, [])]) for c in _report.COND_ORDER}  # fmt: skip
        mc = {c: _report.median([r["cpu_s"] for r in by.get(c, [])]) for c in _report.COND_ORDER}  # fmt: skip
        steps = first["n_steps"]
        spec = _synth.parse(first["source"].partition(":")[2]) if first["kind"] == "synth" else {}  # fmt: skip
        ok = key not in bad and m["full"] is not None and m["noclew"] is not None
        out.append({"workload": key, "material": first["kind"], "sessions": steps,
                    "n_inputs": spec.get("n"), "n_parts": spec.get("k"), "input_size": spec.get("size"),
                    "n_per_cond": min(len(rs) for rs in by.values()),
                    **{f"wall_{c}_s": m[c] for c in _report.COND_ORDER},
                    "parity_excluded": key in bad,
                    "clew_wall_overhead_pct": 100 * (m["full"] / m["noclew"] - 1) if ok else None,
                    "clew_cpu_overhead_pct": 100 * (mc["full"] / mc["noclew"] - 1) if ok else None,
                    "delta_wall_per_session_s": (m["full"] - m["noclew"]) / steps if ok else None,
                    "clewoff_wall_per_session_s": m["noclew"] / steps if ok else None})  # fmt: skip
    return pd.DataFrame(out)


def verify_table(vrows: list[dict]) -> pd.DataFrame:
    """One row per verified claim, from ``_report.verify_rows``."""
    out = []
    for r in vrows:
        if "q" not in r:
            out.append({"project": r["key"], "claim_id": r.get("claim_id"), "error": r.get("error")})  # fmt: skip
            continue
        q, s, pj = r["q"], r["slice1"], r["project"]
        med = {k: (q[k][1] if q.get(k) else None) for k in ("cli_floor", "verify", "verify_strict", "claim_verify")}  # fmt: skip
        out.append({"project": r["key"], "material": r["kind"], "claim_id": r["claim_id"],
                    "slice_runs": s.get("runs"), "slice_files": s.get("files"), "slice_nodes": s.get("nodes"),
                    "slice_bytes": s.get("bytes"), "project_files": pj.get("files"), "project_bytes": pj.get("bytes"),
                    "project_runs": pj.get("runs_recorded"),
                    "cli_floor_s": med["cli_floor"], "verify_s": med["verify"], "verify_strict_s": med["verify_strict"],
                    "claim_verify_s": med["claim_verify"],
                    "strict_minus_floor_s": (med["verify_strict"] - med["cli_floor"]) if med["verify_strict"] is not None and med["cli_floor"] is not None else None,
                    "verify_strict_rc": ",".join(map(str, r["rc"].get("verify_strict") or [])), "error": None})  # fmt: skip
    return pd.DataFrame(out)


# ---------------------------------------------------------------- main
@stx.session
def main(
    CONFIG=stx.session.INJECTED,
    plt=stx.session.INJECTED,
    COLORS=stx.session.INJECTED,
    rngg=stx.session.INJECTED,
    logger=stx.session.INJECTED,
):
    """Summarise the archived E5 development runs into data/paper_e5_cost/."""
    # scitex-io's load_configs keys each config/*.yaml by its FILE name, and
    # both files have a same-named top-level key, hence the double level.
    dev = CONFIG.DEV_RUNS.DEV_RUNS
    target = float(CONFIG.TARGETS.TARGETS.E5.OVERHEAD_WALL_MAX)
    ov_dir, vf_dir = Path(dev.E5_OVERHEAD), Path(dev.E5_VERIFY)

    # --- recording overhead (clew 0.31.0)
    rows = load_all(ov_dir, OVERHEAD_GLOB, _overhead.collect)
    ck = _report.checks(rows)
    g = _report.group_units(rows)
    pooled = _report.pooled_values(rows)
    by_material = {}
    for kind in MATERIALS:
        d = pooled[kind]
        by_material[kind] = {"workloads": len(d["clew"]),
                             "clew_wall_overhead_pct": _report.quartiles(d["clew"]),
                             "clew_cpu_overhead_pct": _report.quartiles(d["clew_cpu"]),
                             "delta_wall_per_session_s": _report.quartiles(d["dstep"]),
                             "clewoff_wall_per_session_s": _report.quartiles(d["noclew_step"])}  # fmt: skip
    med = lambda k: [by_material[m][k][1] for m in MATERIALS]
    per_input = {}
    for size in SIZES:
        fit = fit_per_input_cost(per_input_units(g, size))
        payload = FLOAT64_BYTES * _synth.SIZES[size]
        per_input[size] = {**fit, "endpoint_medians_s": endpoint_medians(g, size),
                           "payload_bytes": payload,
                           # the units the manuscript states, so each claim is
                           # located at its own value (registrar source_keys)
                           **display_units(fit, payload)}  # fmt: skip
        logger.info(f"per-input cost ({size}): {1e3 * fit['slope_s']:.2f} ms "
                    f"[{fit['ci_level_pct']} % boot {1e3 * fit['ci_lo_s']:.2f}, {1e3 * fit['ci_hi_s']:.2f}], SE {1e3 * fit['se_s']:.2f} ms; "
                    f"hand derivation {1e3 * per_input[size]['endpoint_medians_s']:.2f} ms")  # fmt: skip

    # --- verify cost (clew 0.26.0)
    projects = load_all(vf_dir, VERIFY_GLOB, _verify.collect)
    vrows = _report.verify_rows(projects)
    vt = verify_table(vrows)
    ok = vt[vt["error"].isna()]
    real = ok[ok["material"].isin(REAL_MATERIALS)]
    slowest = ok.loc[ok["strict_minus_floor_s"].idxmax()]

    ov_env = stx.io.load(str(ov_dir / "env.json"))
    vf_env = stx.io.load(str(vf_dir / "env.json"))
    summary = {
        "experiment": "paper_e5_cost",
        "material": "development",
        "provenance": {
            "overhead_run_dir": str(ov_dir), "verify_run_dir": str(vf_dir),
            "overhead_inputs": len(rows), "verify_inputs": len(projects),
            "instrument": ["scripts._cost_eval._report.pooled_values", "scripts._cost_eval._report.group_units",
                           "scripts._cost_eval._report.checks", "scripts._cost_eval._report.verify_rows",
                           "scripts._cost_eval._overhead.collect", "scripts._cost_eval._verify.collect"],
            "new_computation": "scripts/paper/summarise_e5_cost.py:fit_per_input_cost",
            "dev_run_docs": ["docs/dev-runs/2026-11-19-rebuild-clew031.md", "docs/dev-runs/2026-11-18-e5-cost.md"],
            "clew_version_overhead": one_version(ov_env, "overhead"),
            "clew_version_verify": one_version(vf_env, "verify"),
            "producer_versions": {"scitex": stx.__version__,
                                  "scitex_clew": getattr(__import__("scitex_clew"), "__version__", None)},
        },
        "target_overhead_wall_max": target,
        "target_overhead_wall_max_pct": 100 * target,
        "overhead_checks": {k: (len(v) if isinstance(v, list) else v) for k, v in ck.items()},
        "by_material": by_material,
        "delta_wall_per_session_s_min": min(med("delta_wall_per_session_s")),
        "delta_wall_per_session_s_max": max(med("delta_wall_per_session_s")),
        "clew_wall_overhead_pct_min": min(med("clew_wall_overhead_pct")),
        "clew_wall_overhead_pct_max": max(med("clew_wall_overhead_pct")),
        "clewoff_wall_per_session_s_min": min(med("clewoff_wall_per_session_s")),
        "clewoff_wall_per_session_s_max": max(med("clewoff_wall_per_session_s")),
        "overhead_target_met": all(v <= 100 * target for v in med("clew_wall_overhead_pct")),
        "repeats_per_condition": repeats_per_condition(g),
        "per_input": per_input,
        "verify": {
            "claims_timed": len(ok), "claims_errored": int(len(vt) - len(ok)),
            "projects_excluded": [p["key"] for p in projects if p.get("excluded")],
            "real_claims": len(real), "real_projects": int(real["project"].nunique()),
            "real_verify_strict_s_min": float(real["verify_strict_s"].min()),
            "real_verify_strict_s_max": float(real["verify_strict_s"].max()),
            "real_strict_minus_floor_s_min": float(real["strict_minus_floor_s"].min()),
            "real_strict_minus_floor_s_max": float(real["strict_minus_floor_s"].max()),
            "slowest": {"project": slowest["project"], "claim_id": slowest["claim_id"],
                        "strict_minus_floor_s": float(slowest["strict_minus_floor_s"]),
                        "verify_strict_s": float(slowest["verify_strict_s"]),
                        "slice_runs": int(slowest["slice_runs"]), "slice_files": int(slowest["slice_files"])},
            "matched_slices": matched_slices(ok),
        },
    }  # fmt: skip
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stx.io.save(summary, str(OUTPUT_DIR / "summary.json"))
    stx.io.save(overhead_table(rows), str(OUTPUT_DIR / "e5_overhead.csv"), index=False)
    stx.io.save(vt, str(OUTPUT_DIR / "e5_verify.csv"), index=False)
    logger.info(f"wrote {OUTPUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# EOF
