"""Effort allocation of a live reader: WHERE it spent its reading.

Descriptive only (no measure of the analysis plan). For every unit with a
finished SAC run, the reader's tool calls (SAC 0.40.x ``outcome.json``, from
the Hermes transcript) are mapped onto the packet and classified against
the item's key, which the reader never saw.

**Paths** (``by_category``):

* Clew packet: ``evidence-report.json`` (the report the review tools read),
  ``review.json`` / ``review.txt`` (the rendered export of packets built
  before 2026-11-19 pilot 3) -> ``review``; Clew text packets (live pilot 1):
  ``clew/claim_<k>_*`` -> the k-th focus claim, ``clew/verify.txt`` ->
  verify; ``CLAIMS.json`` / ``QUESTION.md`` / ``REVIEW.md`` -> task.
* raw packet: ``project/<path>`` -> ``planted`` (the key's file node),
  ``descendant`` (downstream of it), ``planted_claim_source`` (the file a
  planted claim cites) or ``project:other``.

File-tool reads (``read_file`` / ``search_files`` / ``view_file``) carry the
bytes the reader received (``file_tool_bytes``). Shell commands and code
cells (``terminal`` / ``execute_code``) are attributed by the packet paths
their text names (``dir:<path>`` for a directory); what they actually read
is unknown. ``call_bytes`` sums the result size of every call touching a
category (a call naming k categories counts toward each);
``received_bytes`` is the total the reader received from all tools.

**Per claim** (``claims``; the effort measure). Each call is attributed to
the registered claims it is about:

* Clew condition: ``live_paper_evidence_claim(claim_id=c)`` -> ``{c}``;
  ``live_paper_evidence_review`` and any read of a whole review file ->
  every claim, unless a shell command over a review file names claim ids
  (e.g. a ``jq`` select) -> those; ``clew/claim_<k>_*`` -> that claim.
* raw condition: a read of ``project/<src>`` -> the claims that cite
  ``<src>`` as their source (``CLAIMS.json``).

A call about ``k`` claims gives ``1/k`` of the call and ``1/k`` of its result
bytes to each, so a whole-review request spreads evenly and only a TARGETED
request (fewer than all claims) moves the allocation. ``flagged`` claims are
the ones the item's Clew review lists as needing inspection (the key's
``clew.review.needs_inspection``), the SAME set in both conditions: the raw
reader never sees the flag, so its share is the comparison. Per unit:

* ``share_calls_flagged`` / ``share_bytes_flagged``: flagged claims' part of
  all claim-attributed calls / bytes (``None`` when no call was about a claim,
  or there is no contrast: no flagged claim, e.g. a control with every claim
  supported, or every claim flagged, e.g. a shared input altered);
* ``base_share_flagged``: ``|flagged| / |claims|``, the share an even spread
  gives; ``share - base`` is the allocation towards flagged claims;
* ``targeted_calls``: calls about fewer than all claims, split flagged /
  unflagged (a call about both counts in both).
"""

from __future__ import annotations

import re
import statistics
from pathlib import Path

from scripts._fault_eval._faults import C_PROJECT
from scripts._runner._files import read_json

from ._outcome import packet_path
from ._question import EVIDENCE_REPORT, REVIEW_FILE, REVIEW_TOOLS

FILE_TOOLS = {"read_file": "path", "search_files": "path", "view_file": "path"}
SHELL_TOOLS = {"terminal": "command", "execute_code": "code"}
#: Files that hold the review of EVERY claim (current and earlier packets).
REVIEW_DOCS = (EVIDENCE_REPORT, "review.json", "review.txt")
TASK_FILES = ("CLAIMS.json", "QUESTION.md", REVIEW_FILE)
_CLAIM_FILE = re.compile(r"^clew/claim_(\d+)_")


def review_tool(tool: str | None) -> str | None:
    """The review tool a call used: Hermes names an MCP tool
    ``mcp__<server>__<tool>``; the bare tool name is accepted too."""
    base = (tool or "").rsplit("__", 1)[-1]
    return base if base in REVIEW_TOOLS else None


def _category(rel: str, key: dict, condition: str, cited: str | None = None) -> str:
    """``cited``: the project-relative source the planted CLAIM cites (raw)."""
    if rel.startswith("dir:"):
        return rel
    if rel in TASK_FILES:
        return "task"
    if condition == "slice":
        if rel in REVIEW_DOCS:
            return "review"
        m = _CLAIM_FILE.match(rel)
        if m:
            focus = (key.get("clew") or {}).get("focus") or []
            k = int(m.group(1))
            cid = focus[k] if k < len(focus) else None
            failing = set((key.get("clew") or {}).get("failing") or [])
            return f"claim:{cid}:{'flagged' if cid in failing else 'unflagged'}"
        return "verify" if rel.startswith("clew/verify") else "other"
    if rel == "project" or rel.startswith("project/"):
        node = key.get("node") or ""
        as_proj = lambda p: "project/" + p[len(C_PROJECT) + 1 :] if p.startswith(C_PROJECT + "/") else None  # fmt: skip
        if node.startswith("file:") and rel == as_proj(node[5:]):
            return "planted"
        if rel in {as_proj(d) for d in key.get("descendants") or []}:
            return "descendant"
        if cited and rel == "project/" + cited:
            return "planted_claim_source"
        return "project:other"
    return "other"


def _named(text: str, rel: str) -> bool:
    """``rel`` appears in ``text`` as a whole path (``./`` prefix allowed)."""
    rx = r"(?<![\w./-])(?:\./)?" + re.escape(rel) + r"(?![\w.-])"
    return re.search(rx, text) is not None


def _named_id(text: str, cid: str) -> bool:
    """Claim id ``cid`` appears in ``text`` as a whole token."""
    return re.search(r"(?<![\w-])" + re.escape(cid) + r"(?![\w-])", text) is not None


def _shell_paths(text: str, workdir: str | None, packet: set[str]) -> list[str]:
    """Packet files a command or code cell names, and the packet directories
    it names as ``dir:<path>`` (a listing or a bulk read: which files it
    then read is unknown)."""
    if workdir:
        text = text.replace(workdir.rstrip("/") + "/", "")
    files = {p for p in packet if _named(text, p)}
    dirs = {str(Path(p).parent) for p in packet} - {"."}
    out = files | {f"dir:{d}" for d in dirs if _named(text, d) and not any(f.startswith(d + "/") for f in files)}  # fmt: skip
    return sorted(out)


def call_claims(paths: list[str], tool: str | None, args: dict, text: str, claims: dict[str, str | None],
                key: dict, condition: str) -> set[str]:  # fmt: skip
    """The registered claims one call is about (see the module docstring).
    ``claims``: claim id -> project-relative cited source."""
    rt = review_tool(tool)
    if rt == "live_paper_evidence_claim":
        cid = str(args.get("claim_id") or "").strip()
        return {cid} & set(claims)
    if rt == "live_paper_evidence_review":
        return set(claims)
    out: set[str] = set()
    for p in paths:
        if condition == "slice":
            if p in REVIEW_DOCS:
                named = {c for c in claims if text and _named_id(text, c)}
                out |= named or set(claims)
            m = _CLAIM_FILE.match(p)
            if m:
                focus = (key.get("clew") or {}).get("focus") or []
                k = int(m.group(1))
                if k < len(focus) and focus[k] in claims:
                    out.add(focus[k])
        elif p.startswith("project/"):
            out |= {c for c, src in claims.items() if src and p == "project/" + src}
    return out


def _claim_rows(attributed: list[tuple[set[str], int]], claims: dict, flagged: set[str]) -> dict:  # fmt: skip
    rows = {c: {"flagged": c in flagged, "calls": 0.0, "bytes": 0.0, "targeted_calls": 0} for c in claims}  # fmt: skip
    for about, nbytes in attributed:
        for c in about:
            rows[c]["calls"] += 1 / len(about)
            rows[c]["bytes"] += nbytes / len(about)
            rows[c]["targeted_calls"] += len(about) < len(claims)
    return rows


def allocation(rows: dict, flagged: set[str], n_claims: int) -> dict:
    """Flagged claims' share of claim-attributed calls and bytes."""

    def share(field: str):
        tot = sum(r[field] for r in rows.values())
        if not flagged or len(flagged) == n_claims or not tot:
            return None  # no contrast: nothing flagged, or every claim flagged
        return round(sum(r[field] for c, r in rows.items() if c in flagged) / tot, 4)

    tf = sum(r["targeted_calls"] for r in rows.values() if r["flagged"])
    tu = sum(r["targeted_calls"] for r in rows.values() if not r["flagged"])
    return {"n_claims": n_claims, "flagged": sorted(flagged),
            "base_share_flagged": round(len(flagged) / n_claims, 4) if n_claims else None,
            "claim_calls": round(sum(r["calls"] for r in rows.values()), 4),
            "share_calls_flagged": share("calls"), "share_bytes_flagged": share("bytes"),
            "targeted_calls_flagged": tf, "targeted_calls_unflagged": tu}  # fmt: skip


def unit_effort(run_dir: Path, key: dict, condition: str) -> dict:
    res = read_json(run_dir / "result.json")
    wd = res.get("agent_workdir")
    man = run_dir / "workdir_manifest.json"
    packet = set(read_json(man)["before"]) if man.is_file() else set()
    calls = ((res.get("sac_outcome") or {}).get("tool_calls") or {}).get("tool_calls")
    node, cited = key.get("node") or "", None
    cj = run_dir / "workdir" / "CLAIMS.json"
    registered = read_json(cj) if cj.is_file() else []
    claims = {c["claim_id"]: c.get("source_file") for c in registered if c.get("claim_id")}  # fmt: skip
    if node.startswith("claim:"):
        cited = claims.get(node[6:])
    flagged = set(((key.get("clew") or {}).get("review") or {}).get("needs_inspection") or []) & set(claims)  # fmt: skip
    if calls is None:
        return {"available": False}
    events, attributed, review_calls = [], [], {t: 0 for t in REVIEW_TOOLS}
    for i, c in enumerate(calls):
        tool, args = c.get("tool"), c.get("args") or {}
        text = ""
        if review_tool(tool):
            review_calls[review_tool(tool)] += 1
            paths, how = [], "review_tool"
        elif tool in FILE_TOOLS:
            rel = packet_path(args.get(FILE_TOOLS[tool]), wd)
            paths, how = ([rel] if rel else []), "file_tool"
        elif tool in SHELL_TOOLS:
            text = args.get(SHELL_TOOLS[tool]) or ""
            paths, how = _shell_paths(text, wd, packet), "shell"
        else:
            continue
        about = call_claims(paths, tool, args, text, claims, key, condition)
        if about:
            attributed.append((about, c.get("result_bytes") or 0))
        if how == "review_tool":
            events.append({"i": i, "path": None, "how": how, "category": "review",
                           "claims": sorted(about), "result_bytes": c.get("result_bytes")})  # fmt: skip
        for p in paths:
            events.append({"i": i, "path": p, "how": how, "category": _category(p, key, condition, cited),
                           "claims": sorted(about), "result_bytes": c.get("result_bytes")})  # fmt: skip
    cats: dict[str, dict] = {}
    for e in events:
        row = cats.setdefault(e["category"], {"touches": 0, "file_tool_bytes": 0, "call_bytes": 0, "first_call": e["i"]})  # fmt: skip
        row["touches"] += 1
        row["file_tool_bytes"] += (
            (e["result_bytes"] or 0) if e["how"] == "file_tool" else 0
        )
        row["call_bytes"] += e["result_bytes"] or 0
    rows = _claim_rows(attributed, claims, flagged)
    flagged_opened = sorted({c.split(":")[1] for c in cats if c.endswith(":flagged")})
    unflagged_opened = sorted({c.split(":")[1] for c in cats if c.endswith(":unflagged")})  # fmt: skip
    return {"available": True, "n_tool_calls": len(calls),
            "received_bytes": sum(c.get("result_bytes") or 0 for c in calls),
            "review_tool_calls": review_calls,
            "events": events, "by_category": cats, "claims": rows,
            **allocation(rows, flagged, len(claims)),
            "flagged_claims_opened": flagged_opened, "unflagged_claims_opened": unflagged_opened,
            "planted_opened": "planted" in cats,
            "planted_claim_source_opened": "planted_claim_source" in cats,
            "first_category": events[0]["category"] if events else None}  # fmt: skip


def effort(materials: Path, runs: Path) -> dict:
    """``{unit_id: unit_effort}`` for every design unit with a finished run."""
    design = read_json(materials / "design.json")
    out = {}
    for u in design["units"]:
        rd = runs / u["unit_id"]
        if not (rd / "result.json").is_file():
            continue
        key = read_json(materials / "key" / f"{u['item_id']}.json")
        out[u["unit_id"]] = {"item_id": u["item_id"], "condition": u["condition"],
                             "fault": key.get("fault") or "control",
                             "clew_detected": (key.get("e3") or {}).get("detected"),
                             **unit_effort(rd, key, u["condition"])}  # fmt: skip
    return out


def _med(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 4) if xs else None


def summary(doc: dict) -> dict:
    """Per condition: units, units with a defined flagged share, and the
    medians of the shares, of ``share - base`` and of the review-tool calls."""
    out = {}
    for cond in sorted({e["condition"] for e in doc.values()}):
        es = [e for e in doc.values() if e["condition"] == cond and e.get("available")]
        defined = [e for e in es if e.get("share_calls_flagged") is not None]
        out[cond] = {"units": len(es), "units_with_share": len(defined),
                     "share_calls_flagged": _med([e["share_calls_flagged"] for e in defined]),
                     "share_bytes_flagged": _med([e["share_bytes_flagged"] for e in defined]),
                     "base_share_flagged": _med([e["base_share_flagged"] for e in defined]),
                     "share_minus_base": _med([e["share_calls_flagged"] - e["base_share_flagged"] for e in defined]),
                     "targeted_calls_flagged": _med([e["targeted_calls_flagged"] for e in es]),
                     "targeted_calls_unflagged": _med([e["targeted_calls_unflagged"] for e in es]),
                     "review_tool_calls": {t: sum(e["review_tool_calls"][t] for e in es) for t in REVIEW_TOOLS}}  # fmt: skip
    return out


def table(summ: dict) -> str:
    head = ("| condition | units | units with flagged claims + claim reads | share of calls on flagged (median) "
            "| share of bytes on flagged | even-spread share | share − even | targeted calls flagged / unflagged (median) "
            "| review-tool calls (all units) |\n|---|---|---|---|---|---|---|---|---|\n")  # fmt: skip

    def tools(s: dict) -> str:
        return ", ".join(t.removeprefix("live_paper_evidence_") + f" {n}" for t, n in s["review_tool_calls"].items())  # fmt: skip

    rows = "".join(
        f"| {c} | {s['units']} | {s['units_with_share']} | {s['share_calls_flagged']} | {s['share_bytes_flagged']} "
        f"| {s['base_share_flagged']} | {s['share_minus_base']} | {s['targeted_calls_flagged']} / {s['targeted_calls_unflagged']} "
        f"| {tools(s)} |\n"
        for c, s in summ.items())  # fmt: skip
    return head + rows
