"""E3 re-scored per REGISTERED claim (nothing re-run).

The unit is a claim the authors (or their agents) registered with Clew. The
question: is the state Clew reports for each registered claim correct, under
each planted fault and under no fault? Text that was never registered as a
claim is out of scope; nothing here says anything about it.

A claim's reported state is its per-claim outcome in ``clew verify --strict
--json`` (the outcome names a reason; it does not depend on severity):

====================  =======================================================
state                 per-claim outcome
====================  =======================================================
``supported``         ``OK``
``not checkable``     ``VALUE_UNCHECKED`` (24): registered, but the value has
                      no locator and could not be found at exactly one place
``no evidence graph`` ``NO_LINEAGE`` (13)
``not supported``     any other outcome; the outcome name is the reason
====================  =======================================================

Ground truth is what was PLANTED (``plan.json``), never Clew's report.

* A claim the plant reaches (``affected``) must not be reported ``supported``.
  It is judged, in this order:

  - ``correct: not supported, contract reason``: the outcome is the class's
    contract code (``_faults.EXPECTED``; per claim, see :func:`expected`);
  - ``correct: not checkable``: 24 on a value class
    (``_faults.NEEDS_LOCATOR``) for a claim registered without a locator.
    Clew correctly says the value cannot be checked; this is not a miss;
  - ``value unchanged by the plant``: wrong_binding whose twin left the
    claimed value equal (:func:`value_unchanged`). Nothing the claim states
    became false, so
    ``supported`` is not wrong; counted on its own, outside the rate;
  - ``wrong: reported supported``: ``OK`` otherwise (a miss);
  - ``other state``: any other outcome (not ``supported``, but not the
    contract reason either).

* A claim the plant does not reach, and every claim of a control copy, must
  keep the state it had in the untouched project (``unchanged`` / ``changed``).

* Untouched project (no fault): a claim is correctly reported unless Clew
  names a failure reason for it; the state distribution is reported.

``raw_values`` is DESCRIPTIVE, not a score: under which conditions the
registered claims carry a value that no locator connects to its source.
"""

from __future__ import annotations

import re
from collections import Counter

from ._faults import (
    CONTROLS,
    EXPECTED,
    FAULTS,
    NEEDS_LOCATOR,
    Graph,
    abs_path,
    has_locator,
)

#: exit code -> per-claim outcome name (scitex_clew._cli._exit_codes)
CODE_NAME = {0: "OK", 11: "SOURCE_MISSING", 12: "HASH_MISMATCH", 13: "NO_LINEAGE",
             18: "STALE_LINEAGE", 21: "VALUE_MISMATCH", 22: "EXTERNAL_MISSING",
             23: "ENV_NOT_REPRODUCIBLE", 24: "VALUE_UNCHECKED"}  # fmt: skip

CORRECT_CONTRACT = "correct: not supported, contract reason"
CORRECT_UNCHECKABLE = "correct: not checkable (24, no locator)"
OTHER = "other state"
UNCHANGED_VALUE = "value unchanged by the plant"
MISS = "wrong: reported supported"
VERDICTS = (CORRECT_CONTRACT, CORRECT_UNCHECKABLE, OTHER, UNCHANGED_VALUE, MISS)


def state(outcome: str | None) -> str:
    """The state live-paper shows for one per-claim outcome (module doc)."""
    if outcome == "OK":
        return "supported"
    if outcome == "VALUE_UNCHECKED":
        return "not checkable"
    if outcome == "NO_LINEAGE":
        return "no evidence graph"
    return f"not supported ({outcome})"


def outcomes(verify_json: dict | None) -> dict[str, str]:
    """``{claim_id: outcome}`` from one ``clew verify --json`` output."""
    rows = ((verify_json or {}).get("json") or {}).get("claims") or []
    return {r["claim_id"]: r.get("outcome") for r in rows}


def affected(plant: dict, g: Graph) -> set[str]:
    """Registered claims the plant reaches: the planted claim, or every claim
    whose level-1 slice holds the planted file or runs the planted script."""
    node = plant.get("node")
    if not node:
        return set()
    if node.startswith("claim:"):
        return {node[len("claim:") :]}
    p = node[len("file:") :]
    by_script = {cid for cid in g.claims if any(g.script(r) == p for r in g.slice_runs(cid))}  # fmt: skip
    return g.claims_on(p) | by_script


def expected(fault: str, plant: dict, claim: dict) -> set[str]:
    """The contract outcome(s) for ONE claim the plant reaches.

    A copy-level contract code (``_faults.EXPECTED``) names the fault at the
    planted node. Per claim, the reason depends on where that node sits
    relative to the claim: a hand-edited file that is the claim's OWN source
    is ``HASH_MISMATCH``; the same edit seen from a claim whose source is
    downstream of it is a lineage that no longer holds, ``STALE_LINEAGE``.
    """
    node = plant.get("node") or ""
    if fault == "stale_output" and abs_path(claim.get("source_file")) != node[len("file:") :]:  # fmt: skip
        return {"STALE_LINEAGE"}
    return {CODE_NAME[c] for c in EXPECTED[fault]}


def value_unchanged(fault: str, res: dict, claim: dict) -> bool:
    """wrong_binding left the claimed value as it was: the located value was
    compared equal, or the value is not a number (the twin perturbs numbers
    only, so a text value is unchanged by construction)."""
    if fault != "wrong_binding":
        return False
    differs = (res.get("plant") or {}).get("located_value_differs")
    if differs is not None:
        return differs is False
    v = claim.get("value")
    return isinstance(v, (str, bool)) and not re.fullmatch(
        r"\s*[-+]?[\d.eE+-]+\s*", str(v)
    )


def judge(fault: str, outcome: str | None, contract: set[str], locator: bool, unchanged: bool) -> str:  # fmt: skip
    """The verdict on one claim the plant reaches (module doc)."""
    if outcome in contract:
        return CORRECT_CONTRACT
    if outcome == "VALUE_UNCHECKED" and fault in NEEDS_LOCATOR and not locator:
        return CORRECT_UNCHECKABLE
    if outcome == "OK":
        return UNCHANGED_VALUE if unchanged else MISS
    return OTHER


def score_project(proj: dict, plan: dict, inv: dict, verifies: dict[str, dict]) -> list[dict]:  # fmt: skip
    """One row per (scored copy, registered claim).

    ``verifies``: ``{copy_id: verify.json}`` of the copies that were scored.
    """
    g = Graph(inv)
    base = outcomes(inv.get("verify_strict"))
    plans = {c["copy_id"]: c for c in plan.get("copies") or []}
    kind = "probe" if proj["key"].startswith("probe_") else "agent project"
    out: list[dict] = []
    for res in proj.get("results") or []:
        cid_copy = res["copy_id"]
        if res.get("status") != "scored" or cid_copy not in verifies:
            continue
        p = plans[cid_copy]
        reach = affected(p, g)
        got = outcomes(verifies[cid_copy].get("verify_strict"))
        for claim_id in sorted(got):
            c = g.claims.get(claim_id) or {}
            row = {"project": proj["key"], "material": kind, "copy_id": cid_copy,
                   "fault": p["fault"], "claim_id": claim_id,
                   "has_locator": has_locator(c), "baseline": base.get(claim_id),
                   "outcome": got[claim_id], "state": state(got[claim_id]),
                   "affected": claim_id in reach}  # fmt: skip
            if row["affected"]:
                row["verdict"] = judge(p["fault"], got[claim_id], expected(p["fault"], p, c),
                                       row["has_locator"], value_unchanged(p["fault"], res, c))  # fmt: skip
            else:
                row["verdict"] = "unchanged" if got[claim_id] == base.get(claim_id) else "changed"  # fmt: skip
            out.append(row)
    return out


def _pct(k: int, n: int) -> str:
    return "n/a" if not n else f"{k}/{n} = {k / n:.2f}"


def _reasons(rows: list[dict]) -> str:
    c = Counter(r["outcome"] for r in rows)
    return ", ".join(
        f"{k}×{v}" for k, v in sorted(c.items(), key=lambda kv: str(kv[0]))
    )


def _verdict_row(label: str, rows: list[dict]) -> str:
    v = Counter(r["verdict"] for r in rows)
    judged = len(rows) - v[UNCHANGED_VALUE]
    ok = v[CORRECT_CONTRACT] + v[CORRECT_UNCHECKABLE]
    cells = " | ".join(str(v[k]) for k in VERDICTS)
    return f"| {label} | {len({r['copy_id'] + r['project'] for r in rows})} | {len(rows)} | {cells} | {_pct(ok, judged)} | {_reasons(rows)} |"  # fmt: skip


_HEAD = ("| {first} | copies | registered claims reached by the plant | " + " | ".join(VERDICTS)
         + " | correct state (excl. value unchanged) | reported outcomes |\n"
         + "|---" * (5 + len(VERDICTS)) + "|")  # fmt: skip


def fault_table(rows: list[dict]) -> str:
    """Claims the plant reaches, per fault class."""
    lines = [_HEAD.format(first="class")]
    for f in FAULTS:
        rs = [r for r in rows if r["fault"] == f and r["affected"]]
        lines.append(_verdict_row(f, rs))
    lines.append(_verdict_row("**all fault classes**", [r for r in rows if r["fault"] in FAULTS and r["affected"]]))  # fmt: skip
    return "\n".join(lines) + "\n"


def fault_breakdown(rows: list[dict]) -> str:
    """The same per (class, material, locator)."""
    lines = [_HEAD.format(first="class · material · locator")]
    hit = [r for r in rows if r["fault"] in FAULTS and r["affected"]]
    keys = sorted({(r["fault"], r["material"], r["has_locator"]) for r in hit},
                  key=lambda k: (FAULTS.index(k[0]), k[1], k[2]))  # fmt: skip
    for f, m, loc in keys:
        rs = [r for r in hit if (r["fault"], r["material"], r["has_locator"]) == (f, m, loc)]  # fmt: skip
        lines.append(_verdict_row(f"{f} · {m} · {'with locator' if loc else 'no locator'}", rs))  # fmt: skip
    return "\n".join(lines) + "\n"


def untouched_table(rows: list[dict]) -> str:
    """Claims no plant reaches: the state must equal the untouched project's."""
    lines = ["| claims the plant does not reach | copies | registered claims | state unchanged | state changed | changed outcomes |",
             "|---|---|---|---|---|---|"]  # fmt: skip
    for label, rs in (
        (
            f"control copies ({', '.join(CONTROLS)})",
            [r for r in rows if r["fault"] in CONTROLS],
        ),  # fmt: skip
        (
            "other claims in fault copies",
            [r for r in rows if r["fault"] in FAULTS and not r["affected"]],
        ),  # fmt: skip
    ):
        ch = [r for r in rs if r["verdict"] == "changed"]
        lines.append(f"| {label} | {len({r['project'] + r['copy_id'] for r in rs})} | {len(rs)} | "
                     f"{_pct(len(rs) - len(ch), len(rs))} | {len(ch)} | "
                     f"{', '.join(str(r['baseline']) + '→' + str(r['outcome']) for r in ch) or '–'} |")  # fmt: skip
    return "\n".join(lines) + "\n"


def baseline_states(invs: dict[str, dict], scored: set[str]) -> str:
    """No fault: the state of every registered claim in each untouched project."""
    lines = ["| untouched projects | projects | registered claims | supported | not checkable | no evidence graph | not supported (reason) |",
             "|---|---|---|---|---|---|---|"]  # fmt: skip
    for label, keys in (("scored in E3", sorted(scored)), ("excluded from E3", sorted(set(invs) - scored))):  # fmt: skip
        st = [state(o) for k in keys for o in outcomes(invs[k].get("verify_strict")).values()]  # fmt: skip
        c = Counter(st)
        bad = ", ".join(f"{s[len('not supported ('):-1]}×{n}" for s, n in sorted(c.items()) if s.startswith("not supported"))  # fmt: skip
        lines.append(f"| {label} | {len(keys)} | {len(st)} | {c['supported']} | {c['not checkable']} | {c['no evidence graph']} | {bad or '0'} |")  # fmt: skip
    return "\n".join(lines) + "\n"


def search_result(details: list[str]) -> str:
    """What Clew's search of the source found for a claim without a locator."""
    for d in details or []:
        if not d.startswith("value[.]:"):
            continue
        if "unique match by search" in d:
            return "found at exactly one location"
        if "ambiguous:" in d:
            return "ambiguous (several locations)"
        m = re.search(r"no source_keys and ([^—(]+)", d)
        return m.group(1).strip() if m else "unchecked"
    return "not searched (source missing)"


def raw_values(invs: dict[str, dict]) -> tuple[str, list[dict]]:
    """DESCRIPTIVE: per registered claim of every untouched project, whether a
    locator connects its value to the source, how the value was registered,
    and what Clew's search found when there is no locator."""
    recs: list[dict] = []
    for key, inv in sorted(invs.items()):
        rows = {r["claim_id"]: r for r in ((inv.get("verify_strict") or {}).get("json") or {}).get("claims") or []}  # fmt: skip
        for c in inv.get("claims") or []:
            if c.get("status") == "superseded":
                continue
            r = rows.get(c["claim_id"]) or {}
            src = c.get("source_file") or ""
            recs.append({
                "project": key,
                "material": "probe" if key.startswith("probe_") else "agent project",
                "claim_id": c["claim_id"],
                "source_file": "linked" if src else "none",
                "source_format": (src.rsplit(".", 1)[-1] if "." in src.rsplit("/", 1)[-1] else "(none)") if src else "-",
                "locator": "declared" if has_locator(c) else "none",
                "value_registered_as": "structured value" if c.get("value") is not None else "claim text only",
                "search": "-" if has_locator(c) else search_result(r.get("details")),
                "state": state(r.get("outcome")),
            })  # fmt: skip
    lines = ["| material | source file | locator | value registered as | search of the source (no locator) | state | claims | projects |",
             "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    cols = (
        "material",
        "source_file",
        "locator",
        "value_registered_as",
        "search",
        "state",
    )
    groups = Counter(tuple(r[k] for k in cols) for r in recs)
    for g, n in sorted(groups.items()):
        projs = len({r["project"] for r in recs if tuple(r[k] for k in cols) == g})
        lines.append("| " + " | ".join(g) + f" | {n} | {projs} |")
    fmt = Counter((r["locator"], r["source_format"]) for r in recs)
    lines += ["", "| locator | source format | claims |", "|---|---|---|"]
    lines += [f"| {a} | {b} | {n} |" for (a, b), n in sorted(fmt.items())]
    return "\n".join(lines) + "\n", recs
