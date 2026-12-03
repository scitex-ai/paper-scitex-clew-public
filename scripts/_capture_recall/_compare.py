"""Score Clew's records against the OS truth set: recall, precision, items."""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Mapping

from ._strace import Item, Units

Triple = tuple[str, str, str]  # (unit, path, role)
UnitsOrSet = Units | set[Item]

RECORDED, MISSED, EXTRA = "RECORDED", "MISSED", "EXTRA"


def _triples(x: UnitsOrSet) -> set[Triple]:
    if isinstance(x, Mapping):
        return {(u, p, r) for u, items in x.items() for p, r in items}
    return {("", p, r) for p, r in x}


def _ratio(num: int, den: int) -> float | None:
    return num / den if den else None


def _rel(path: str, root: str | None) -> str:
    if root and (path == root or path.startswith(root.rstrip("/") + "/")):
        return os.path.relpath(path, root)
    return path


def _missed_reason(t: Triple, rec: set[Triple]) -> str:
    unit, path, role = t
    roles = sorted(r for u, p, r in rec if u == unit and p == path)
    if roles:
        return f"recorded for this run with role {'/'.join(roles)}, not {role}"
    others = sorted({u for u, p, r in rec if p == path and r == role})
    if others:
        return f"recorded as {role} only for another run: {', '.join(others)}"
    return "no Clew record of this path for this run"


def _extra_reason(r: Triple, truth: set[Triple], excluded: Mapping[Triple, str]) -> str:
    unit, path, role = r
    if r in excluded:
        return f"observed by the OS but excluded from truth ({excluded[r]})"
    roles = sorted(x for u, p, x in truth if u == unit and p == path)
    if roles:
        return f"OS observed this path as {'/'.join(roles)}, not {role}"
    if any(p == path for _, p, _ in truth):
        return "OS observed this path only in another run"
    return "no OS access to this path during the traced run"


PROJECT, EXTERNAL = "project", "external"


def _scope(path: str, root: str | None) -> str:
    """``project`` for a path under ``root`` (or with no root given), else ``external``."""
    if root is None or path == root or path.startswith(root.rstrip("/") + "/"):
        return PROJECT
    return EXTERNAL


def _metrics(rows: list[dict], key: str) -> dict[str, dict]:
    """tp/fn/fp/recall/precision per value of ``row[key]``."""
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in rows:
        counts[row[key]][row["status"]] += 1
    out: dict[str, dict] = {}
    for k, c in sorted(counts.items()):
        tp, fn, fp = c[RECORDED], c[MISSED], c[EXTRA]
        out[k] = {
            "tp": tp,
            "fn": fn,
            "fp": fp,
            "recall": _ratio(tp, tp + fn),
            "precision": _ratio(tp, tp + fp),
        }
    return out


def compare(
    truth: UnitsOrSet,
    recorded: UnitsOrSet,
    excluded: Mapping[Triple, str] | None = None,
    project_root: str | None = None,
) -> dict:
    """Recall/precision of ``recorded`` against ``truth`` plus a per-item table.

    An item is (unit, path, role); a hit needs all three to agree. ``truth``
    and ``recorded`` are either {unit: {(path, role)}} or a flat set of
    (path, role). ``excluded`` (from ``parse_strace_detailed``) only refines
    the reason given for EXTRA rows. ``by_scope`` splits the metrics into
    ``project`` (paths under ``project_root``) and ``external`` items (reads
    outside it: clew's external inputs). The result is JSON-serialisable.
    """
    T, R = _triples(truth), _triples(recorded)
    excluded = excluded or {}
    rows: list[dict] = []
    for t in sorted(T | R):
        if t in T and t in R:
            status, reason = RECORDED, "recorded with matching run and role"
        elif t in T:
            status, reason = MISSED, _missed_reason(t, R)
        else:
            status, reason = EXTRA, _extra_reason(t, T, excluded)
        unit, path, role = t
        rows.append(
            {
                "unit": _rel(unit, project_root),
                "path": _rel(path, project_root),
                "role": role,
                "scope": _scope(path, project_root),
                "status": status,
                "reason": reason,
            }
        )

    tp = len(T & R)
    return {
        "n_truth": len(T),
        "n_recorded": len(R),
        "tp": tp,
        "fn": len(T - R),
        "fp": len(R - T),
        "recall": _ratio(tp, len(T)),
        "precision": _ratio(tp, len(R)),
        "by_role": _metrics(rows, "role"),
        "by_scope": _metrics(rows, "scope"),
        "items": rows,
    }


def _fmt(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.3f}"


def to_markdown(report: Mapping) -> str:
    """Short markdown summary + item table for a :func:`compare` report."""
    lines = [
        (
            f"recall = {report['tp']}/{report['n_truth']} = {_fmt(report['recall'])}; "
            f"precision = {report['tp']}/{report['n_recorded']} = {_fmt(report['precision'])}"
        ),
        "",
        "| by | value | recall | precision | tp | fn | fp |",
        "|---|---|---|---|---|---|---|",
    ]
    for by in ("role", "scope"):
        for value, m in report.get(f"by_{by}", {}).items():
            lines.append(
                f"| {by} | {value} | {_fmt(m['recall'])} | {_fmt(m['precision'])} "
                f"| {m['tp']} | {m['fn']} | {m['fp']} |"
            )
    lines += [
        "",
        "| unit | role | scope | path | status | reason |",
        "|---|---|---|---|---|---|",
    ]
    for r in report["items"]:
        lines.append(
            f"| {r['unit']} | {r['role']} | {r.get('scope', PROJECT)} | {r['path']} "
            f"| {r['status']} | {r['reason']} |"
        )
    return "\n".join(lines) + "\n"
