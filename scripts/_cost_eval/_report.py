"""E5 tables: medians + IQR per workload x condition, overhead ratios, verify scaling.

All numbers come from the per-unit ``result.json`` / per-project
``vproject.json`` files; nothing here is typed by hand.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict

from ._measure import RECORDING

COND_ORDER = ("plain", "noclew", "noaudit", "full")


# ---------------------------------------------------------------- statistics
def quartiles(xs: list[float]) -> tuple[float, float, float] | None:
    """(Q1, median, Q3), inclusive linear interpolation; None when empty."""
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0], xs[0], xs[0]
    q1, q2, q3 = statistics.quantiles(xs, n=4, method="inclusive")
    return q1, q2, q3


def median(xs: list[float]) -> float | None:
    q = quartiles(xs)
    return None if q is None else q[1]


def ols(rows: list[list[float]], y: list[float]) -> dict:
    """Least squares ``y ~ 1 + rows`` (normal equations, Gauss-Jordan); coefficients and R^2."""
    X = [[1.0, *r] for r in rows]
    k = len(X[0])
    if len(X) <= k:
        return {"n": len(X), "error": "fewer observations than parameters"}
    A = [[sum(X[n][i] * X[n][j] for n in range(len(X))) for j in range(k)] + [sum(X[n][i] * y[n] for n in range(len(X)))] for i in range(k)]  # fmt: skip
    for c in range(k):
        piv = max(range(c, k), key=lambda r: abs(A[r][c]))
        if abs(A[piv][c]) < 1e-12:
            return {"n": len(X), "error": "singular design (predictors collinear)"}
        A[c], A[piv] = A[piv], A[c]
        for r in range(k):
            if r != c:
                f = A[r][c] / A[c][c]
                A[r] = [a - f * b for a, b in zip(A[r], A[c])]
    beta = [A[i][k] / A[i][i] for i in range(k)]
    fit = [sum(b * x for b, x in zip(beta, r)) for r in X]
    ybar = sum(y) / len(y)
    ss_tot = sum((v - ybar) ** 2 for v in y)
    ss_res = sum((v - f) ** 2 for v, f in zip(y, fit))
    return {"n": len(X), "beta": beta, "r2": 1 - ss_res / ss_tot if ss_tot else None}


# ---------------------------------------------------------------- formatting
def _fmt_q(q, unit: str = "", scale: float = 1.0, nd: int = 2) -> str:
    if q is None:
        return "–"
    a, m, b = (v * scale for v in q)
    return f"{m:.{nd}f}{unit} [{a:.{nd}f}–{b:.{nd}f}]"


def _pct(a: float | None, b: float | None) -> str:
    if a is None or b is None or b == 0:
        return "–"
    return f"{100 * (a / b - 1):+.1f} %"


def _mb(x: float | None) -> str:
    return "–" if x is None else f"{x / 1e6:.3f}"


# ---------------------------------------------------------------- overhead
def group_units(rows: list[dict]) -> dict:
    """``key -> cond -> [timed unit rows]`` (warm-ups dropped)."""
    g: dict = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r.get("rep", -1) >= 0:
            g[r["key"]][r["cond"]].append(r)
    return g


def _rec_bytes(r: dict) -> int:
    return sum((r.get("files") or {}).get(c, {}).get("bytes", 0) for c in RECORDING)


def parity_bad(g: dict, conds: tuple[str, ...] = COND_ORDER) -> set[str]:
    """Workloads where some condition's step exit codes differ from ``full``:
    the conditions did not do the same work, so no overhead is computed.
    Only ``conds`` count (a cross-check condition never excludes a workload
    from the main ratios; it has its own table)."""
    bad = set()
    for key, by in g.items():
        ref = {tuple(r["steps_rc"]) for r in by.get("full", [])}
        if any(tuple(r["steps_rc"]) not in ref for c in conds for r in by.get(c, [])):  # fmt: skip
            bad.add(key)
    return bad


# Store tables written only by explicit Clew calls (claims, verify results);
# every other table is recording (runs, file rows, lineage, session parents).
EXPLICIT_TABLES = ("claims_", "verification_results_")


def recording_rows(r: dict) -> int:
    """Rows of a unit's store in recording tables (not claims / verify results)."""
    by = r.get("db_rows_by_table")
    if by is None:  # rows written before per-table counts existed
        return r["db"]["rows"]
    return sum(v for t, v in by.items() if not t.rpartition(".")[2].startswith(EXPLICIT_TABLES))  # fmt: skip


def checks(rows: list[dict]) -> dict:
    """Integrity of the measurement: container exits, step exit-code parity
    with the ``full`` condition, the ``noclew`` switch recording nothing (no
    run / file / lineage rows; claim rows from explicit ``add_claim`` calls are
    allowed and counted) and the ``noclewstub`` stub leaving the store empty."""
    g = group_units(rows)
    bad_container = [f"{r['key']}/{r['cond']}/{r['rep']}" for r in rows if r.get("rep", -1) >= 0 and (r.get("container_rc") != 0 or r.get("error"))]  # fmt: skip
    parity = []
    for key, by in g.items():
        ref = {tuple(r["steps_rc"]) for r in by.get("full", [])}
        for cond, rs in by.items():
            for r in rs:
                if tuple(r["steps_rc"]) not in ref:
                    parity.append(
                        f"{key}/{cond}/{r['rep']}: {r['steps_rc']} vs full {sorted(ref)}"
                    )
    nocl = [r for by in g.values() for r in by.get("noclew", [])]
    stub = [r for by in g.values() for r in by.get("noclewstub", [])]
    return {"units": sum(len(rs) for by in g.values() for rs in by.values()),
            "container_failures": bad_container, "rc_parity_violations": parity,
            "noclew_units": len(nocl), "noclew_units_with_recording_rows": sum(1 for r in nocl if recording_rows(r)),
            "noclew_units_with_claim_rows": sum(1 for r in nocl if r["db"]["rows"] - recording_rows(r)),
            "noclewstub_units": len(stub), "noclewstub_units_with_store_rows": sum(1 for r in stub if r["db"]["rows"])}  # fmt: skip


def stub_crosscheck(rows: list[dict]) -> str:
    """``noclew`` (supported switch) vs ``noclewstub`` (Clew replaced by a stub)
    on the workloads measured under both: what the switch leaves running
    (Clew import, explicit calls) and whether the steps did the same work."""
    g = group_units(rows)
    out = ["| workload | steps | n | noclewstub | noclew (SCITEX_CLEW_CAPTURE=0) | full | switch − stub per step | Clew overhead vs switch | Clew overhead vs stub | stub rc parity |",
           "|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for key in sorted(k for k, by in g.items() if by.get("noclewstub") and by.get("noclew")):  # fmt: skip
        by = g[key]
        q = {c: quartiles([r["wall_s"] for r in by.get(c, [])]) for c in ("noclewstub", "noclew", "full")}  # fmt: skip
        m = {c: (q[c][1] if q[c] else None) for c in q}
        steps = next(r["n_steps"] for rs in by.values() for r in rs)
        ref = {tuple(r["steps_rc"]) for r in by.get("noclew", [])}
        same = all(tuple(r["steps_rc"]) in ref for r in by["noclewstub"])
        d = f"{(m['noclew'] - m['noclewstub']) / steps:+.2f} s" if steps else "–"
        out.append(f"| {key} | {steps} | {min(len(by['noclew']), len(by['noclewstub']))} | "
                   + " | ".join(_fmt_q(q[c], " s") for c in ("noclewstub", "noclew", "full"))
                   + f" | {d} | {_pct(m['full'], m['noclew'])} | {_pct(m['full'], m['noclewstub'])} | {'same' if same else 'DIFFERS'} |")  # fmt: skip
    return "\n".join(out) + "\n" if len(out) > 2 else ""


def overhead_tables(rows: list[dict]) -> str:
    g = group_units(rows)
    t1 = ["| workload | steps | n/cond | plain | noclew | noaudit | full | Clew overhead (full vs noclew) | audit-capture share (full vs noaudit) | all SciTeX (full vs plain) | Δ per step, full − noclew |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    t2 = ["| workload | CPU plain | CPU noclew | CPU full | Clew CPU overhead | peak RSS plain | peak RSS noclew | peak RSS full |",
          "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    t3 = ["| workload | outputs MB (full) | session run dirs MB (noclew / full) | project .scitex MB (full) | ~/.scitex MB (full) | store rows (full) | store MB (full) | recording MB per step (full, files + store) |",
          "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    bad = parity_bad(g)
    for key in sorted(g):
        by = g[key]
        pct = (lambda a, b: "excluded †") if key in bad else _pct
        name = f"{key} †" if key in bad else key
        q = {c: quartiles([r["wall_s"] for r in by.get(c, [])]) for c in COND_ORDER}
        qc = {c: quartiles([r["cpu_s"] for r in by.get(c, [])]) for c in COND_ORDER}
        qr = {c: quartiles([r["maxrss_kb"] for r in by.get(c, [])]) for c in COND_ORDER}
        m = {c: (q[c][1] if q[c] else None) for c in COND_ORDER}
        mc = {c: (qc[c][1] if qc[c] else None) for c in COND_ORDER}
        steps = next((r["n_steps"] for rs in by.values() for r in rs), 0)
        n = min(len(rs) for rs in by.values())
        dstep = f"{(m['full'] - m['noclew']) / steps:+.2f} s" if steps and m["full"] is not None and m["noclew"] is not None else "–"  # fmt: skip
        dstep = "–" if key in bad else dstep
        t1.append(f"| {name} | {steps} | {n} | " + " | ".join(_fmt_q(q[c], " s") for c in COND_ORDER)
                  + f" | {pct(m['full'], m['noclew'])} | {pct(m['full'], m['noaudit'])} | {pct(m['full'], m['plain'])} | {dstep} |")  # fmt: skip
        t2.append(f"| {name} | " + " | ".join(_fmt_q(qc[c], " s") for c in ("plain", "noclew", "full"))
                  + f" | {pct(mc['full'], mc['noclew'])} | "
                  + " | ".join(_fmt_q(qr[c], " MB", 1e-3, 0) for c in ("plain", "noclew", "full")) + " |")  # fmt: skip
        full, nocl = by.get("full", []), by.get("noclew", [])
        fb = lambda rs, c: median(
            [(r.get("files") or {}).get(c, {}).get("bytes", 0) for r in rs]
        )
        rec_step = median([(_rec_bytes(r) + r["db"]["bytes"]) / max(r["n_steps"], 1) for r in full])  # fmt: skip
        t3.append(f"| {key} | {_mb(fb(full, 'outputs'))} | {_mb(fb(nocl, 'rundir'))} / {_mb(fb(full, 'rundir'))} | "
                  f"{_mb(fb(full, 'clew_project'))} | {_mb(fb(full, 'home_scitex'))} | "
                  f"{_fmt_n(median([r['db']['rows'] for r in full]))} | {_mb(median([r['db']['bytes'] for r in full]))} | {_mb(rec_step)} |")  # fmt: skip
    note = ("\n\n† step exit codes differ between conditions (turning recording off changed what the scripts did): "
            "no ratio is computed and the workload is left out of the pooled table.\n") if bad else "\n"  # fmt: skip
    return ("**Wall time** per workload (sum over its steps), median [IQR] of the timed repeats:\n\n" + "\n".join(t1) + note
            + "\n**CPU** (user+sys of each step's process tree, summed) and **peak RSS** (max over steps):\n\n" + "\n".join(t2)
            + "\n\n**Storage written by recording** (medians; `outputs` = the scripts' own results, for scale):\n\n" + "\n".join(t3) + "\n")  # fmt: skip


def _fmt_n(x) -> str:
    return "–" if x is None else f"{x:.0f}"


def pooled_values(rows: list[dict]) -> dict:
    """Per material (``kind``): the per-workload median overheads, as lists.

    ``kind -> {"clew", "clew_cpu", "dstep", "noclew_step", "all", "session_io"}``;
    workloads whose conditions did different work (``parity_bad``) are left
    out. ``pooled`` prints the quartiles of these lists; the paper producer
    (``scripts/paper/summarise_e5_cost.py``) reads the numbers from here."""
    g = group_units(rows)
    kinds: dict = defaultdict(lambda: defaultdict(list))
    bad = parity_bad(g)
    for key, by in g.items():
        if key in bad:
            continue
        kind = next(r["kind"] for rs in by.values() for r in rs)
        m = {c: median([r["wall_s"] for r in by.get(c, [])]) for c in COND_ORDER}
        mc = {c: median([r["cpu_s"] for r in by.get(c, [])]) for c in COND_ORDER}
        steps = next(r["n_steps"] for rs in by.values() for r in rs)
        if m["full"] and m["noclew"]:
            kinds[kind]["clew"].append(100 * (m["full"] / m["noclew"] - 1))
            kinds[kind]["clew_cpu"].append(100 * (mc["full"] / mc["noclew"] - 1))
            kinds[kind]["dstep"].append((m["full"] - m["noclew"]) / steps)
            kinds[kind]["noclew_step"].append(m["noclew"] / steps)
        if m["full"] and m.get("plain"):
            kinds[kind]["all"].append(100 * (m["full"] / m["plain"] - 1))
            kinds[kind]["session_io"].append(100 * (m["noclew"] / m["plain"] - 1))
    return kinds


def pooled(rows: list[dict]) -> str:
    """Per material: the distribution (over workloads) of the median overheads."""
    kinds = pooled_values(rows)
    out = ["| material | workloads | Clew wall overhead, median [IQR] over workloads | Clew CPU overhead | Δ wall per step (s) | noclew wall per step (s) | session+io vs plain | all SciTeX vs plain |",
           "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for kind in ("synth", "probe", "run"):
        d = kinds.get(kind)
        if not d:
            continue
        out.append(f"| {kind} | {len(d['clew'])} | {_fmt_q(quartiles(d['clew']), ' %', nd=1)} | {_fmt_q(quartiles(d['clew_cpu']), ' %', nd=1)} | "
                   f"{_fmt_q(quartiles(d['dstep']))} | {_fmt_q(quartiles(d['noclew_step']))} | "
                   f"{_fmt_q(quartiles(d.get('session_io') or []), ' %', nd=1)} | {_fmt_q(quartiles(d.get('all') or []), ' %', nd=1)} |")  # fmt: skip
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- verify cost
def verify_rows(projects: list[dict]) -> list[dict]:
    """One row per claim: sizes and the median timed cost per command."""
    out = []
    for p in projects:
        for c in p.get("claims") or []:
            if c.get("error") or "timings" not in c:
                out.append(
                    {
                        "key": p["key"],
                        "claim_id": c.get("claim_id"),
                        "error": c.get("error"),
                    }
                )
                continue
            t = defaultdict(list)
            rcs = defaultdict(set)
            for r in c["timings"]:
                if not r["warmup"]:
                    t[r["cmd"]].append(r["wall_s"])
                    rcs[r["cmd"]].add(r["rc"])
            out.append({"key": p["key"], "kind": p["source"].partition(":")[0], "claim_id": c["claim_id"],
                        "project": c["project"], "slice1": c["slice1"], "slice0": c["slice0"],
                        "q": {k: quartiles(v) for k, v in t.items()}, "rc": {k: sorted(v) for k, v in rcs.items()}})  # fmt: skip
    return out


def verify_table(vrows: list[dict]) -> str:
    out = ["| project | claim | project files / MB | runs recorded | slice runs / files / nodes | slice MB | `clew --version` (floor) | `clew verify` | `clew verify --strict` | `clew claim verify` | strict − floor | strict rc |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in sorted(
        vrows, key=lambda r: (r.get("kind") or "", r["key"], r.get("claim_id") or "")
    ):
        if "q" not in r:
            out.append(
                f"| {r['key']} | {r.get('claim_id')} | error: {r.get('error')} |||||||||| "
            )
            continue
        s, pj, q = r["slice1"], r["project"], r["q"]
        d = (q["verify_strict"][1] - q["cli_floor"][1]) if q.get("verify_strict") and q.get("cli_floor") else None  # fmt: skip
        out.append(f"| {r['key']} | {r['claim_id']} | {pj['files']} / {_mb(pj['bytes'])} | {pj['runs_recorded']} | "
                   f"{s.get('runs')} / {s.get('files')} / {s.get('nodes')} | {_mb(s.get('bytes'))} | "
                   + " | ".join(_fmt_q(q.get(k), " s") for k in ("cli_floor", "verify", "verify_strict", "claim_verify"))
                   + f" | {'–' if d is None else f'{d:.2f} s'} | {r['rc'].get('verify_strict')} |")  # fmt: skip
    return "\n".join(out) + "\n"


def scaling(vrows: list[dict], kinds: tuple[str, ...] | None = None) -> str:
    """log(verify --strict − floor) on log slice size and log project size."""
    pts = []
    for r in vrows:
        if "q" not in r or (kinds and r["kind"] not in kinds):
            continue
        q = r["q"]
        if not (q.get("verify_strict") and q.get("cli_floor")):
            continue
        d = q["verify_strict"][1] - q["cli_floor"][1]
        s, pj = r["slice1"], r["project"]
        if d <= 0 or not s.get("nodes") or not pj.get("files"):
            continue
        pts.append({"slice nodes": s["nodes"], "slice bytes": s["bytes"] + 1, "slice runs": s["runs"] or 1,
                    "slice files": s["files"] or 1, "project files": pj["files"], "project bytes": pj["bytes"] + 1,
                    "project runs": pj.get("runs_recorded") or 1, "y": d})  # fmt: skip
    lines = []
    for cols in (("slice nodes", "project files"), ("slice bytes", "project bytes"),
                 ("slice runs", "slice files", "project runs", "project files")):  # fmt: skip
        fit = ols([[math.log(p[c]) for c in cols] for p in pts], [math.log(p["y"]) for p in pts])  # fmt: skip
        if "beta" in fit:
            ex = ", ".join(f"{c} {b:+.3f}" for c, b in zip(cols, fit["beta"][1:]))
            lines.append(f"- log(strict − floor) ~ {' + '.join(f'log({c})' for c in cols)}: "
                         f"n = {fit['n']}, exponents: {ex}; R² = {fit['r2']:.3f}")  # fmt: skip
        else:
            lines.append(f"- {', '.join(cols)}: n = {fit['n']}, {fit['error']}")
    return "\n".join(lines) + "\n"


def matched_slices(vrows: list[dict]) -> str:
    """Synthetic claims ordered by slice, so equal slices in different-size
    projects (and equal projects with different slices) sit side by side."""
    rows = [r for r in vrows if r.get("kind") == "synth" and "q" in r]
    rows.sort(
        key=lambda r: (r["slice1"]["runs"], r["slice1"]["files"], r["project"]["files"])
    )
    out = ["| slice runs | slice files | slice MB | project files | project runs | project | claim | strict − floor (s) |",
           "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in rows:
        s, pj, q = r["slice1"], r["project"], r["q"]
        d = q["verify_strict"][1] - q["cli_floor"][1]
        out.append(f"| {s['runs']} | {s['files']} | {_mb(s['bytes'])} | {pj['files']} | {pj['runs_recorded']} | "
                   f"{r['key']} | {r['claim_id']} | {d:.2f} |")  # fmt: skip
    return "\n".join(out) + "\n"
