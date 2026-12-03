"""Aggregate per-run evaluation summaries into report tables (markdown).

Per run, per (arm, project) mean ± SD over repeats, and per arm. DEVELOPMENT
material: descriptive only, no inferential statistics.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from pathlib import Path

from scripts._runner._files import read_json


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return statistics.mean(xs) if xs else None


def _ms(xs, fmt="{:.2f}"):
    xs = [x for x in xs if x is not None]
    if not xs:
        return "–"
    m = statistics.mean(xs)
    sd = statistics.stdev(xs) if len(xs) > 1 else 0.0
    return f"{fmt.format(m)} ± {fmt.format(sd)}"


def metrics(r: dict) -> dict:
    """Flat per-run metrics from one evaluation/summary.json."""
    m = r.get("manipulation") or {}
    s = r.get("score") or {}
    e1 = r.get("e1") or {}
    ss = e1.get("session_scripts") or {}
    e2 = r.get("e2") or {}
    claims = (e2.get("claims") or {}).values()
    lv = {k: [((c.get("levels") or {}).get(k) or {}) for c in claims] for k in "012"}
    suff = [c.get("sufficiency") or {} for c in claims]
    feas = [x for x in suff if x.get("feasible")]
    tok = r.get("tokens") or {}
    logs = r.get("log_bytes") or {}
    raw = (e1.get("touched_bytes") or 0) + sum(logs.values())
    l1b = _mean([x.get("file_bytes") for x in lv["1"]])
    return {
        "cell": r["cell"],
        "arm": r["arm"],
        "proj": r["cell"].split("-")[1],
        "acc": s["correct"] / s["n"] if s.get("n") else None,
        "correct": s.get("correct"),
        "n_q": s.get("n"),
        "verify_pass": 1.0 if m.get("verify_strict_pass") else 0.0,
        "verify_exit": m.get("verify_strict_exit"),
        "claims": m.get("claims_registered") or 0,
        "sessions_ok": m.get("n_successful_session_runs"),
        "any_session": m.get("any_session"),
        "capture_states": m.get("clew_capture_states"),
        "e1_sess_recall": ss.get("recall"),
        "e1_sess_precision": ss.get("precision"),
        "e1_sess_units": ss.get("n_units"),
        "e1_all_recall": (e1.get("overall") or {}).get("recall"),
        "e1_all_precision": (e1.get("overall") or {}).get("precision"),
        "missed": e1.get("missed_classes") or {},
        "l0_nodes": _mean([x.get("nodes") for x in lv["0"]]),
        "l1_nodes": _mean([x.get("nodes") for x in lv["1"]]),
        "l2_nodes": _mean([x.get("nodes") for x in lv["2"]]),
        "l0_bytes": _mean([x.get("file_bytes") for x in lv["0"]]),
        "l1_bytes": l1b,
        "l2_bytes": _mean([x.get("file_bytes") for x in lv["2"]]),
        "touched_bytes": e1.get("touched_bytes"),
        "raw_bytes": raw,
        "l1_vs_raw": (raw / l1b) if l1b else None,
        "suff_feasible": len(feas),
        "suff_ok": sum(1 for x in feas if x.get("sufficient")),
        "suff_rate": (sum(1 for x in feas if x.get("sufficient")) / len(feas)) if feas else None,
        "suff_hash": sum(1 for x in feas if x.get("hash_match")),
        "tok_total": tok.get("total"),
        "tok_in": tok.get("input"),
        "tok_out": tok.get("output"),
        "tok_cache": tok.get("cache_read"),
        "wall_s": r.get("agent_wall_s"),
        "blocked": (r.get("egress") or {}).get("blocked_agent_phase") or 0,
        "blocked_startup": (r.get("egress") or {}).get("blocked_startup") or 0,
        "blocked_dns": (r.get("egress") or {}).get("blocked_dns_queries") or 0,
        "blocked_by_class": (r.get("egress") or {}).get("blocked_by_class") or {},
        "fetch_calls": (r.get("egress") or {}).get("fetch_tool_calls") or 0,
        "env_pass": r.get("env_assert_pass"),
        "drift": r.get("post_drift"),
        "gate": r.get("stx_gate"),
        "hermes_exit": r.get("hermes_exit_code"),
    }  # fmt: skip


def load(batch: Path) -> list[dict]:
    return [
        metrics(read_json(p)) for p in sorted(batch.glob("*/evaluation/summary.json"))
    ]


COLS = (
    ("acc", "accuracy", "{:.2f}"),
    ("verify_pass", "verify pass", "{:.2f}"),
    ("claims", "claims", "{:.1f}"),
    ("e1_sess_recall", "E1 sess R", "{:.2f}"),
    ("e1_sess_precision", "E1 sess P", "{:.2f}"),
    ("l1_nodes", "L1 nodes", "{:.1f}"),
    ("l1_bytes", "L1 kB", "{:.0f}"),
    ("suff_rate", "sufficiency", "{:.2f}"),
    ("tok_total", "tokens (M)", "{:.2f}"),
    ("wall_s", "wall (s)", "{:.0f}"),
    ("blocked", "egress blocked", "{:.1f}"),
)


def _scaled(rows, key):
    if key == "l1_bytes":
        return [None if r[key] is None else r[key] / 1e3 for r in rows]
    if key == "tok_total":
        return [None if r[key] is None else r[key] / 1e6 for r in rows]
    return [r[key] for r in rows]


def grouped_table(rows: list[dict]) -> str:
    head = "| arm | project | n | " + " | ".join(c[1] for c in COLS) + " |"
    lines = [head, "|" + "---|" * (3 + len(COLS))]
    groups = defaultdict(list)
    for r in rows:
        groups[(r["arm"], r["proj"])].append(r)
    for arm in sorted({r["arm"] for r in rows}):
        for (a, p), rs in sorted(groups.items()):
            if a != arm:
                continue
            cells = [_ms(_scaled(rs, k), f) for k, _, f in COLS]
            lines.append(f"| {a} | {p} | {len(rs)} | " + " | ".join(cells) + " |")
        rs = [r for r in rows if r["arm"] == arm]
        cells = [_ms(_scaled(rs, k), f) for k, _, f in COLS]
        lines.append(f"| **{arm}** | all | {len(rs)} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def run_table(rows: list[dict]) -> str:
    lines = [
        "| run | acc | verify exit | claims | ok sessions | E1 sess R/P | E1 all R/P | L0/L1/L2 nodes | L1 kB | raw MB | suff | tokens in/out/cache | wall s | blocked | fetch calls |",
        "|" + "---|" * 15,
    ]  # fmt: skip

    def f(x, p="{:.2f}"):
        return "–" if x is None else p.format(x)

    for r in sorted(rows, key=lambda r: (r["arm"], r["proj"], r["cell"])):
        lines.append(
            f"| {r['cell']} | {r['correct']}/{r['n_q']} | {r['verify_exit']} | {r['claims']} | {r['sessions_ok']} | "
            f"{f(r['e1_sess_recall'])}/{f(r['e1_sess_precision'])} | {f(r['e1_all_recall'])}/{f(r['e1_all_precision'])} | "
            f"{f(r['l0_nodes'], '{:.0f}')}/{f(r['l1_nodes'], '{:.0f}')}/{f(r['l2_nodes'], '{:.0f}')} | "
            f"{f(None if r['l1_bytes'] is None else r['l1_bytes'] / 1e3, '{:.0f}')} | {f(r['raw_bytes'] / 1e6, '{:.1f}')} | "
            f"{r['suff_ok']}/{r['suff_feasible']} | "
            f"{f((r['tok_in'] or 0) / 1e3, '{:.0f}')}k/{f((r['tok_out'] or 0) / 1e3, '{:.0f}')}k/{f((r['tok_cache'] or 0) / 1e6, '{:.2f}')}M | "
            f"{f(r['wall_s'], '{:.0f}')} | {r['blocked']} | {r['fetch_calls']} |"
        )  # fmt: skip
    return "\n".join(lines)


def missed_table(rows: list[dict]) -> str:
    tot: dict = defaultdict(lambda: defaultdict(int))
    for r in rows:
        for c, n in r["missed"].items():
            tot[c][r["arm"]] += n
    arms = sorted({r["arm"] for r in rows})
    lines = [
        "| missed-item class | " + " | ".join(arms) + " |",
        "|---|" + "---|" * len(arms),
    ]
    for c in sorted(tot, key=lambda c: -sum(tot[c].values())):
        lines.append(f"| {c} | " + " | ".join(str(tot[c][a]) for a in arms) + " |")
    return "\n".join(lines)


def egress_table(rows: list[dict]) -> str:
    tot: dict = defaultdict(lambda: defaultdict(int))
    for r in rows:
        for c, n in r["blocked_by_class"].items():
            tot[c][r["arm"]] += n
    arms = sorted({r["arm"] for r in rows})
    lines = [
        "| blocked host class | " + " | ".join(arms) + " |",
        "|---|" + "---|" * len(arms),
    ]
    for c in sorted(tot):
        lines.append(f"| {c} | " + " | ".join(str(tot[c][a]) for a in arms) + " |")
    dq = {a: sum(r["blocked_dns"] for r in rows if r["arm"] == a) for a in arms}
    lines.append(
        "| (refused DNS lookups, agent phase) | "
        + " | ".join(str(dq[a]) for a in arms)
        + " |"
    )
    su = {a: sum(r["blocked_startup"] for r in rows if r["arm"] == a) for a in arms}
    lines.append(
        "| (harness start-up, before the first tool call) | "
        + " | ".join(str(su[a]) for a in arms)
        + " |"
    )
    fc = {a: sum(r["fetch_calls"] for r in rows if r["arm"] == a) for a in arms}
    runs_with = {
        a: sum(1 for r in rows if r["arm"] == a and r["blocked"]) for a in arms
    }
    lines.append(
        "| agent tool calls with a network fetch (non-PyPI) | "
        + " | ".join(str(fc[a]) for a in arms)
        + " |"
    )
    lines.append(
        "| runs with >= 1 blocked attempt | "
        + " | ".join(str(runs_with[a]) for a in arms)
        + " |"
    )
    return "\n".join(lines)


def report(batch: Path) -> str:
    rows = load(batch)
    return "\n\n".join(
        ["## per (arm, project)", grouped_table(rows), "## per run", run_table(rows),
         "## missed classes", missed_table(rows), "## egress", egress_table(rows)]
    )  # fmt: skip
