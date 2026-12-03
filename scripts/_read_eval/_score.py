"""Scoring reader answers against the PLANTED key, and the E4 analysis.

Per unit (definitions fixed before any run; ``P`` = the item's planted node):

* **valid** — ANSWER.json parses and follows the schema. An invalid or
  missing answer is counted in every denominator and is never correct.
* **localised** (faulted items) — E3's exact-node rule, applied to the
  reader's named nodes as if they were Clew's report
  (``scripts._fault_eval._score.localised``): a file ``P`` is localised
  when ``P`` is named and every named file is ``P`` or downstream of ``P``,
  and no claim is named; a claim ``P`` when exactly that claim and no file
  is named. An abstention is not localised.
* **class correct** (faulted items) — ``fault_class`` equals the item's
  reader class (``_question.READER_CLASS``); an abstention is not.
* **false alarm** (control items) — a valid, non-abstaining answer that
  names a node or a class other than ``none``. **Control correct** = valid
  and not a false alarm.
* **abstained** — ``abstain: true``.

Analysis (``analyse``; the item is the unit of the paired comparison):

* per condition: localisation / class accuracy over faulted units,
  false-alarm rate over control units, abstain and invalid rates, median
  time-to-answer and tokens (when measured);
* **primary**: per faulted item, mean localisation over its slice readers
  minus over its raw readers; Wilcoxon signed-rank (scitex-stats
  ``run_test("wilcoxon")``, effect size = rank-biserial r) and the mean
  difference with a 95 % bootstrap CI over items (``full_report``);
* secondary: the same for class accuracy, for log time-to-answer, and per
  reader (each reader's slice minus raw localisation accuracy);
* breakdowns by E3 fault class and by whether E3 detected the fault.
"""

from __future__ import annotations

import math
import os
import statistics

from scripts._fault_eval._score import localised

from ._question import READER_CLASS, normalise_node, parse_answer

SEED = 20261118  # stx-allow: STX-NL001 (date-shaped seed, as in E3)
CONTROL_CLASSES = {k for k, v in READER_CLASS.items() if v == "none"}


def score_unit(outcome: dict, meta: dict, packet_roots: tuple[str, ...] = ()) -> dict:
    """The scored unit: the outcome plus ``valid``, ``localised``, ... ."""
    p = parse_answer(outcome.get("answer_text"))
    fault = meta["fault"]
    control = fault in CONTROL_CLASSES
    row = {**{k: outcome.get(k) for k in ("unit_id", "reader_id", "item_id", "condition",
                                          "launcher", "t_answer_s", "wall_s", "tokens_input",
                                          "tokens_output", "synthetic")},
           "fault": fault, "stratum": "control" if control else fault, "control": control,
           "e3_detected": (meta.get("e3") or {}).get("detected"),
           "valid": p["valid"], "error": p["error"]}  # fmt: skip
    ans = p["answer"] or {}
    raw = outcome.get("condition") == "raw"
    nodes = [normalise_node(n, packet_roots, raw_packet=raw) for n in ans.get("located_nodes") or []]  # fmt: skip
    row["nodes"] = nodes
    row["abstained"] = bool(ans.get("abstain")) if p["valid"] else None
    if control:
        fa = (
            p["valid"]
            and not ans["abstain"]
            and (bool(nodes) or ans["fault_class"] != "none")
        )
        row.update(false_alarm=fa, control_correct=p["valid"] and not fa, localised=None, class_correct=None)  # fmt: skip
        return row
    rep = {"rc": 1,
           "failing": {n[len("claim:"):]: None for n in nodes if n.startswith("claim:")},
           "files": sorted(n[len("file:"):] for n in nodes if n.startswith("file:"))}  # fmt: skip
    named = p["valid"] and not ans["abstain"] and bool(nodes)
    plant = {"fault": fault, "node": meta["node"], "descendants": meta.get("descendants") or []}  # fmt: skip
    loc = named and localised(plant, rep)
    if loc and plant["node"].startswith("file:") and rep["failing"]:
        loc = False  # a file fault named together with a claim is a wrong blame
    row.update(localised=bool(loc),
               class_correct=bool(p["valid"] and not ans["abstain"] and ans["fault_class"] == READER_CLASS[fault]),
               false_alarm=None, control_correct=None)  # fmt: skip
    return row


def _rate(rows, key) -> dict:
    n = len(rows)
    k = sum(1 for r in rows if r.get(key))
    return {"k": k, "n": n, "rate": (k / n) if n else None}


def _median(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return statistics.median(xs) if xs else None


def summary(rows: list[dict]) -> dict:
    """Per-condition measures (faulted vs control units kept apart)."""
    out = {}
    for cond in ("slice", "raw"):
        rs = [r for r in rows if r["condition"] == cond]
        f = [r for r in rs if not r["control"]]
        c = [r for r in rs if r["control"]]
        out[cond] = {"units": len(rs), "localised": _rate(f, "localised"),
                     "class_correct": _rate(f, "class_correct"),
                     "abstained_on_faults": _rate(f, "abstained"),
                     "false_alarm": _rate(c, "false_alarm"), "invalid": {"k": sum(1 for r in rs if not r["valid"]), "n": len(rs)},
                     "median_t_answer_s": _median(r["t_answer_s"] for r in rs),
                     "median_tokens": _median((r["tokens_input"] or 0) + (r["tokens_output"] or 0)
                                              for r in rs if r["tokens_input"] is not None)}  # fmt: skip
    return out


def breakdown(rows: list[dict], by: str) -> dict:
    keys = sorted({str(r[by]) for r in rows})
    return {k: summary([r for r in rows if str(r[by]) == k]) for k in keys}


def _stats():
    """scitex-stats, imported without letting its ``.env`` walk-up add any
    variable to this process's environment (secrets must not enter it)."""
    saved = dict(os.environ)
    try:
        import scitex_stats
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return scitex_stats


def paired(a: list[float], b: list[float], label: str, seed: int = SEED) -> dict:
    """Wilcoxon signed-rank of ``a`` vs ``b`` (paired) with the rank-biserial
    effect size, plus the mean difference and its bootstrap 95 % CI."""
    diffs = [x - y for x, y in zip(a, b)]
    out = {"measure": label, "n_pairs": len(diffs), "mean_a": statistics.fmean(a) if a else None,
           "mean_b": statistics.fmean(b) if b else None,
           "mean_diff": statistics.fmean(diffs) if diffs else None}  # fmt: skip
    if len(diffs) < 2 or all(d == 0 for d in diffs):
        out["test"] = None
        out["reason"] = "fewer than 2 pairs" if len(diffs) < 2 else "every paired difference is zero (no test defined)"  # fmt: skip
        return out
    ss = _stats()
    res = ss.run_test("wilcoxon", data=a, data2=b)
    ci = bootstrap_ci(diffs, seed)
    out["test"] = {k: res.get(k) for k in ("test_method", "statistic", "z", "pvalue", "n_pairs",
                                           "effect_size", "effect_size_metric")}  # fmt: skip
    out["ci95"] = list(ci)
    # the six-stat report (n, CI, method, p, effect size, statistic); the
    # signed-rank test has no generic CI, so the bootstrap CI is passed in
    out["report"] = ss.full_report(res, ci=ci).get("text")
    return out


def bootstrap_ci(
    diffs: list[float], seed: int, n_boot: int = 10_000
) -> tuple[float, float]:
    """Percentile 95 % CI of the mean paired difference, resampling items."""
    import numpy as np

    d = np.asarray(diffs, dtype=float)
    rng = np.random.default_rng(seed)
    means = d[rng.integers(0, len(d), size=(n_boot, len(d)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def _by_item(rows, key, transform=float):
    acc: dict[str, dict[str, list]] = {}
    for r in rows:
        v = r.get(key)
        if v is None:
            continue
        acc.setdefault(r["item_id"], {"slice": [], "raw": []})[r["condition"]].append(
            transform(v)
        )
    pairs = sorted((i, statistics.fmean(d["slice"]), statistics.fmean(d["raw"])) for i, d in acc.items() if d["slice"] and d["raw"])  # fmt: skip
    return [p[1] for p in pairs], [p[2] for p in pairs]


def _by_reader(rows, key):
    acc: dict[str, dict[str, list]] = {}
    for r in rows:
        acc.setdefault(r["reader_id"], {"slice": [], "raw": []})[r["condition"]].append(float(bool(r[key])))  # fmt: skip
    pairs = sorted((k, statistics.fmean(d["slice"]), statistics.fmean(d["raw"])) for k, d in acc.items() if d["slice"] and d["raw"])  # fmt: skip
    return [p[1] for p in pairs], [p[2] for p in pairs]


def analyse(rows: list[dict], seed: int = SEED) -> dict:
    faults = [r for r in rows if not r["control"]]
    timed = [r for r in rows if isinstance(r.get("t_answer_s"), (int, float)) and r["t_answer_s"] > 0]  # fmt: skip
    out = {"summary": summary(rows), "by_class": breakdown(rows, "stratum"),
           "by_e3_detected": breakdown(faults, "e3_detected"),
           "primary": paired(*_by_item(faults, "localised"), "localised (item mean, slice - raw)", seed),
           "secondary": {
               "class_correct": paired(*_by_item(faults, "class_correct"), "class correct (item mean, slice - raw)", seed),
               "log_t_answer": paired(*_by_item(timed, "t_answer_s", math.log), "log time-to-answer (item mean, slice - raw)", seed),
               "per_reader_localised": paired(*_by_reader(faults, "localised"), "localised (reader mean, slice - raw)", seed),
           }}  # fmt: skip
    if any(r.get("synthetic") for r in rows):
        out["note"] = "synthetic: dry-run readers; times and tokens are not measured"
    return out


def _pct(x: dict) -> str:
    return "n/a" if not x["n"] else f"{x['k']}/{x['n']} = {x['k'] / x['n']:.2f}"


def table(an: dict) -> str:
    """Markdown tables of an ``analyse`` result."""
    head = ["| condition | units | localised (faults) | class correct (faults) | abstained (faults) | false alarms (controls) | invalid | median time-to-answer (s) | median tokens |",
            "|---|---|---|---|---|---|---|---|---|"]  # fmt: skip

    def rows(summ, label=""):
        return [f"| {label}{c} | {s['units']} | {_pct(s['localised'])} | {_pct(s['class_correct'])} | {_pct(s['abstained_on_faults'])} "
                f"| {_pct(s['false_alarm'])} | {_pct(s['invalid'])} | {s['median_t_answer_s'] if s['median_t_answer_s'] is not None else '–'} "
                f"| {s['median_tokens'] if s['median_tokens'] is not None else '–'} |" for c, s in summ.items()]  # fmt: skip

    lines = [*head, *rows(an["summary"]), "", "By E3 fault class:", "", *head]
    for k, summ in an["by_class"].items():
        lines += rows(summ, f"{k} · ")
    lines += ["", "Faulted items by whether E3 (Clew) detected the fault:", "", *head]
    for k, summ in an["by_e3_detected"].items():
        lines += rows(summ, f"detected={k} · ")
    lines += ["", "| paired comparison | pairs | mean slice | mean raw | mean diff | test | 95 % CI |", "|---|---|---|---|---|---|---|"]  # fmt: skip
    for p in [an["primary"], *an["secondary"].values()]:
        t = p.get("test")
        ts = (f"T = {t['statistic']}, p = {t['pvalue']:.3g}, r_rb = {t['effect_size']:.2f}" if t else p.get("reason", "–"))  # fmt: skip
        f = lambda v: "–" if v is None else f"{v:.3f}"
        lines.append(f"| {p['measure']} | {p['n_pairs']} | {f(p['mean_a'])} | {f(p['mean_b'])} | {f(p['mean_diff'])} | {ts} | {p.get('ci95') or '–'} |")  # fmt: skip
    if an.get("note"):
        lines += ["", f"_{an['note']}_"]
    return "\n".join(lines) + "\n"
