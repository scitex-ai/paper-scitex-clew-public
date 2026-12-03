"""Scoring one copy against its PLANTED ground truth, and the summary table.

Definitions (fixed before any run; ``P`` = the planted node of the copy):

* **Detected** — the verdict exits non-zero: ``clew verify --strict`` for a
  project whose untouched baseline passes it, the default ``clew verify``
  for one whose baseline fails only ``--strict`` (``_run.verify_mode``;
  both verdicts are scored and kept per copy).
* **Expected code** — the exit code is in the class's contract (``_faults.EXPECTED``).
* **Outcome** — every scored copy falls in exactly ONE of four categories,
  reported side by side and never pooled into one number:

  ================ ==========================================================
  ``contract``     detected with a code in the class's contract (e.g. 21
                   VALUE_MISMATCH for the value classes: "detected as
                   mismatch")
  ``unverifiable`` flagged as unverifiable: exit 24 VALUE_UNCHECKED, 24 not
                   in the contract. Clew says the value could not be checked
                   (no locator, ambiguous in its source); it does not say the
                   value is wrong
  ``other``        any other non-zero code
  ``missed``       exit 0
  ================ ==========================================================

  ``Detected`` (non-zero) = ``contract`` + ``unverifiable`` + ``other``; it is
  kept as defined above, next to the split.
* **Reported nodes** — over every claim whose verify outcome is not ``OK``:
  the claim (``claim:<id>``) and the files Clew blames: ``mismatched_files``,
  ``missing_files`` and ``missing_external_files`` of every run in
  ``clew chain <source>`` (localisation over the full chain) or
  ``clew chain <source> --minimal`` (over the level-1 slice), plus the
  claim's source file when the outcome is ``HASH_MISMATCH`` or
  ``SOURCE_MISSING`` (Clew names that file in the outcome itself).
* **Localised** — file node ``P``: ``P`` is among the reported files AND
  every reported file is ``P`` or downstream of ``P`` in the recorded graph
  (a downstream node is legitimately affected; anything else is a wrong
  blame). Claim node ``P``: the failing claims are exactly ``{P}`` and no
  file is blamed. A copy that is not detected is not localised.
* **False alarm** — a control copy (no plant) with a non-zero exit.
"""

from __future__ import annotations

from ._faults import CLAIM_NODE, CONTROLS, EXPECTED, FAULTS, NEEDS_LOCATOR, abs_path

_SOURCE_OUTCOMES = {"HASH_MISMATCH", "SOURCE_MISSING"}
#: verify output key per scoring mode (``_run.verify_mode``).
VERDICT = {"strict": "verify_strict", "default": "verify_default"}


def _blamed(chain: dict | None) -> set[str]:
    out: set[str] = set()
    for run in ((chain or {}).get("json") or {}).get("runs") or []:
        for k in ("mismatched_files", "missing_files", "missing_external_files"):
            out |= {abs_path(p) for p in run.get(k) or []}
    return out


def reported(ver: dict, which: str = "chain", mode: str = "strict") -> dict:
    """Claims and files Clew reports as failing in one copy's verify output
    (``mode``: the ``--strict`` verdict, or the default verify's)."""
    vs = ver.get(VERDICT[mode]) or {}
    rows = ((vs.get("json") or {}).get("claims")) or []
    # A claim fails when its outcome is an ERROR under this verdict's
    # severities; a warning (e.g. 24 VALUE_UNCHECKED under the default verify)
    # is reported by Clew but is not a failure, so it is not a blame.
    failing = {
        r["claim_id"]: r.get("outcome")
        for r in rows
        if r.get("outcome") != "OK" and r.get("severity") != "warning"
    }
    files: set[str] = set()
    for cid, outcome in failing.items():
        per = (ver.get("claims") or {}).get(cid) or {}
        files |= _blamed(per.get(which))
        if outcome in _SOURCE_OUTCOMES and per.get("source_file"):
            files.add(abs_path(per["source_file"]))
    return {"rc": vs.get("rc"), "failing": failing, "files": sorted(files)}


def localised(plant: dict, rep: dict) -> bool:
    if rep["rc"] in (0, None):
        return False
    node = plant["node"]
    if plant["fault"] in CLAIM_NODE:
        return set(rep["failing"]) == {node[len("claim:") :]} and not rep["files"]
    p = node[len("file:") :]
    allowed = {p, *(plant.get("descendants") or [])}
    return p in rep["files"] and set(rep["files"]) <= allowed


#: exit code of clew's VALUE_UNCHECKED (a value claim that could not be checked)
VALUE_UNCHECKED = 24
#: outcome categories (module doc), in table order
OUTCOMES = ("contract", "unverifiable", "other", "missed")


def outcome(fault: str, rc: int | None) -> str:
    """The one outcome category of a scored copy (module doc)."""
    if rc in (0, None):
        return "missed"
    if rc in EXPECTED[fault]:
        return "contract"
    return "unverifiable" if rc == VALUE_UNCHECKED else "other"


def score(plant: dict, ver: dict, mode: str = "strict") -> dict:
    full, sl = reported(ver, "chain", mode), reported(ver, "chain_slice", mode)
    rc = full["rc"]
    targets = set(plant.get("targets_claims") or [])
    return {
        "rc": rc,
        "mode": mode,
        "exit_name": ((ver.get(VERDICT[mode]) or {}).get("json") or {}).get(
            "exit_name"
        ),
        "detected": rc not in (0, None),
        "expected_code": rc in EXPECTED[plant["fault"]],
        "outcome": outcome(plant["fault"], rc),
        "target_claim_failed": bool(targets & set(full["failing"]))
        if targets
        else None,
        "localised_chain": localised(plant, full) if plant["node"] else None,
        "localised_slice": localised(plant, sl) if plant["node"] else None,
        "reported": full,
        "reported_slice": sl,
    }


def _pct(k: int, n: int) -> str:
    return "n/a" if not n else f"{k}/{n} = {k / n:.2f}"


def _qualifier(r: dict) -> str:
    """The breakdown key of a copy: locator presence for value-dependent
    classes, the code subtype for edited code, else ``-``."""
    if r["fault"] in NEEDS_LOCATOR:
        if not r.get("has_locator"):
            return "no locator"
        if r["fault"] == "wrong_binding" and r.get("status") == "scored":
            d = (r.get("plant") or {}).get("located_value_differs")
            return "with locator, " + {True: "twin value differs", False: "twin value equal"}.get(d, "twin value not compared")  # fmt: skip
        return "with locator"
    if r["fault"] == "code_edited":
        return (r.get("detail") or {}).get("subtype") or "-"
    return "-"


def _kind(r: dict) -> str:
    kind = "probe" if r["project"].startswith("probe_") else "agent project"
    return kind + (" (default verify)" if r.get("verify_mode") == "default" else "")


def baseline_table(projects: list[dict]) -> str:
    """Untouched projects: pass rate of ``verify --strict`` and of the default
    verify, with the exit codes (reasons) of every failure, and the verdict
    each project's copies are scored on."""

    def rcs(key):
        return [
            (p.get("build") or {}).get(f"baseline_verify_{key}_rc") for p in projects
        ]

    def reasons(key):
        c: dict = {}
        for p in projects:
            b = p.get("build") or {}
            if b.get(f"baseline_verify_{key}_rc") not in (0, None):
                k = f"{b.get(f'baseline_verify_{key}_rc')} {b.get(f'baseline_verify_{key}_exit') or ''}".strip()
                c.setdefault(k, []).append(p["key"])
        return "; ".join(f"{k}: {', '.join(v)}" for k, v in sorted(c.items())) or "–"

    rows = [
        "| verdict on the untouched project | pass | failures by exit code |",
        "|---|---|---|",
    ]
    for key, label in (
        ("strict", "`clew verify --strict`"),
        ("default", "`clew verify` (default)"),
    ):
        r = [x for x in rcs(key) if x is not None]
        rows.append(
            f"| {label} | {_pct(sum(1 for x in r if x == 0), len(r))} | {reasons(key)} |"
        )
    modes: dict = {}
    for p in projects:
        modes.setdefault(p.get("verify_mode") or "excluded", []).append(p["key"])
    rows.append("")
    rows += [(f"- excluded (both verdicts fail): {len(v)} ({', '.join(v)})" if m == "excluded" else
              f"- scored on **{m}** verify: {len(v)} ({', '.join(v) if m != 'strict' else 'all others'})")
             for m, v in sorted(modes.items())]  # fmt: skip
    return "\n".join(rows) + "\n"


def _row(label: str, rs: list[dict], n_proj: str) -> str:
    ok = [r for r in rs if r["status"] == "scored"]
    n = len(ok)
    codes: dict = {}
    oc = dict.fromkeys(OUTCOMES, 0)
    for r in ok:
        codes[r["score"]["rc"]] = codes.get(r["score"]["rc"], 0) + 1
        oc[r["score"].get("outcome") or outcome(r["fault"], r["score"]["rc"])] += 1
    code_s = ", ".join(
        f"{k}×{v}" for k, v in sorted(codes.items(), key=lambda kv: str(kv[0]))
    )
    refused = sum(1 for r in rs if r["status"] == "plant_refused")
    return (f"| {label} | {n_proj} | {n} | {len(rs) - n - refused} / {refused} | {_pct(sum(r['score']['detected'] for r in ok), n)} "
            f"| {_pct(oc['contract'], n)} | {_pct(oc['unverifiable'], n)} | {_pct(oc['other'], n)} | {_pct(oc['missed'], n)} "
            f"| {_pct(sum(bool(r['score']['localised_chain']) for r in ok), n)} "
            f"| {_pct(sum(bool(r['score']['localised_slice']) for r in ok), n)} | {code_s} |")  # fmt: skip


_HEAD = ["| {first} | projects with a candidate | planted (scored) | plant failed / refused | detected (non-zero, any code) "
         "| detected, contract code (= expected exit code) | flagged as unverifiable (24) | detected, other code | missed (0) "
         "| localised (chain) | localised (slice) | exit codes |",  # fmt: skip
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip


def table(results: list[dict], avail: dict[str, dict[str, int]]) -> str:
    """Per-class markdown table over every scored copy of every project.

    ``results`` rows: ``{"project", "fault", "status", "score", ...}``;
    ``status`` is ``scored``, or ``plant_failed`` / ``verify_failed`` (never
    scored, counted).
    """
    rows = [_HEAD[0].format(first="class"), _HEAD[1]]
    for f in FAULTS:
        n_proj = f"{sum(1 for a in avail.values() if a.get(f))}/{len(avail)}"
        rows.append(_row(f, [r for r in results if r["fault"] == f], n_proj))
    ctl = [r for r in results if r["fault"] in CONTROLS and r["status"] == "scored"]
    fa = sum(r["score"]["detected"] for r in ctl)
    rows.append(f"| **controls** ({', '.join(CONTROLS)}) | {len(avail)}/{len(avail)} | {len(ctl)} | "
                f"{sum(1 for r in results if r['fault'] in CONTROLS and r['status'] != 'scored')} "
                f"| false alarms {_pct(fa, len(ctl))} | {_pct(len(ctl) - fa, len(ctl))} "
                f"| {_pct(sum(r['score']['rc'] == VALUE_UNCHECKED for r in ctl), len(ctl))} | – | – | – | – | "
                f"{', '.join(sorted({str(r['score']['rc']) for r in ctl}))} |")  # fmt: skip
    return "\n".join(rows) + "\n"


def breakdown(results: list[dict]) -> str:
    """The same measures per (class, material, qualifier)."""
    rows = [_HEAD[0].format(first="class · material · qualifier"), _HEAD[1]]
    keys = sorted({(r["fault"], _kind(r), _qualifier(r)) for r in results if r["fault"] in FAULTS},
                  key=lambda k: (FAULTS.index(k[0]), k[1], k[2]))  # fmt: skip
    for f, kind, q in keys:
        rs = [
            r for r in results if (r["fault"], _kind(r), _qualifier(r)) == (f, kind, q)
        ]
        rows.append(
            _row(f"{f} · {kind} · {q}", rs, str(len({r["project"] for r in rs})))
        )
    return "\n".join(rows) + "\n"
