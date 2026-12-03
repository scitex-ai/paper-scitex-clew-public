"""Markdown comparison of replays (``OUT_ROOT/<label>-<cell>/evaluation``)."""

from __future__ import annotations

import re
import statistics as st
from pathlib import Path

from scripts._runner._files import read_json

_PROJ = re.compile(r"-(p\d+)-r\d+$")


def failure_class(suff: dict, rerun: dict) -> str:
    """One GENERAL class for an insufficient claim (no task detail)."""
    if suff.get("externals_unavailable"):
        return "external input not available at its recorded path"
    pip_fail = bool((rerun.get("pip_result") or {}).get("rc"))
    bad = [r for r in rerun.get("runs") or [] if r.get("rc") != 0]
    if bad:
        tail = bad[0].get("tail") or ""
        if "Argument expected for the -c option" in tail:
            return "session started from `python -c`: no code in the record"
        if "ModuleNotFoundError" in tail or "ImportError" in tail:
            if pip_fail:
                return "recorded package not installable from the index"
            return "imported package absent from the record"
        if re.search(r"FileNotFoundError|No such file|does not exist|not found", tail):
            return "file the code reads is not in the slice"
        if bad[0].get("rc") == 124:
            return "re-execution timed out"
        return "slice run fails for another reason"
    if not rerun.get("runs"):
        return "no slice run re-executed"
    if rerun.get("target_hash_after") is None:
        return "re-execution does not produce the claimed path"
    return "re-produced file differs from the recorded hash"


def _rows(out_root: Path, label: str):
    for p in sorted(out_root.glob(f"{label}-*/evaluation/summary.json")):
        yield p.parent, read_json(p)


def _ms(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return "–"
    return f"{st.mean(xs):.2f} ± {st.stdev(xs):.2f}" if len(xs) > 1 else f"{xs[0]:.2f}"


def collect(out_root: Path, label: str) -> dict:
    per: dict = {}
    for ev, s in _rows(out_root, label):
        proj = _PROJ.search(s["cell"]).group(1)
        d = per.setdefault(proj, {"runs": 0, "recall": [], "precision": [], "verify": 0, "feas": 0, "suff": 0,
                                  "infeasible": 0, "ext": 0, "ext_suff": 0, "classes": {}, "steps_agree": 0,
                                  "steps": 0, "claims_rereg": 0, "claims_by_scripts": 0})  # fmt: skip
        d["runs"] += 1
        rp = s.get("replay") or {}
        d["verify"] += rp.get("verify_strict_rc") == 0
        d["steps"] += rp.get("n_ran") or 0
        d["steps_agree"] += rp.get("n_outcome_agrees") or 0
        d["claims_rereg"] += rp.get("n_claims_reregistered_ok") or 0
        d["claims_by_scripts"] += rp.get("n_claims_by_scripts") or 0
        ss = ((s.get("e1") or {}).get("session_scripts")) or {}
        d["recall"].append(ss.get("recall"))
        d["precision"].append(ss.get("precision"))
        for cid, row in ((s.get("e2") or {}).get("claims") or {}).items():
            suff = row.get("sufficiency") or {}
            if not suff.get("feasible"):
                d["infeasible"] += 1
                continue
            d["feas"] += 1
            d["suff"] += bool(suff.get("sufficient"))
            if suff.get("externals"):
                d["ext"] += 1
                d["ext_suff"] += bool(suff.get("sufficient"))
            if not suff.get("sufficient"):
                rr = read_json(ev / f"rerun_{row['group']}.json")
                c = failure_class(suff, rr)
                d["classes"][c] = d["classes"].get(c, 0) + 1
    return per


def table(out_root: Path, labels: list[str]) -> str:
    lines = ["| stack | proj | runs | replay steps agreeing with original outcome | claims re-registered by scripts / by replay | "
             "verify --strict pass | E1 session-script R / P | sufficiency | claims needing externals (sufficient) |",
             "|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    classes: dict = {}
    for lab in labels:
        per = collect(out_root, lab)
        tot = {"feas": 0, "suff": 0, "ext": 0, "ext_suff": 0, "runs": 0, "verify": 0, "recall": [], "precision": []}  # fmt: skip
        for proj in sorted(per):
            d = per[proj]
            for k in ("feas", "suff", "ext", "ext_suff", "runs", "verify"):
                tot[k] += d[k]
            tot["recall"] += d["recall"]
            tot["precision"] += d["precision"]
            for c, n in d["classes"].items():
                classes.setdefault(c, {}).setdefault(lab, 0)
                classes[c][lab] += n
            inf = f" (+{d['infeasible']} infeasible)" if d["infeasible"] else ""
            lines.append(f"| {lab} | {proj} | {d['runs']} | {d['steps_agree']}/{d['steps']} | "
                         f"{d['claims_by_scripts']} / {d['claims_rereg']} | {d['verify']}/{d['runs']} | "
                         f"{_ms(d['recall'])} / {_ms(d['precision'])} | {d['suff']}/{d['feas']}{inf} | "
                         f"{d['ext']} ({d['ext_suff']}) |")  # fmt: skip
        rate = tot["suff"] / tot["feas"] if tot["feas"] else float("nan")
        lines.append(f"| **{lab}** | all | {tot['runs']} | | | {tot['verify']}/{tot['runs']} | "
                     f"{_ms(tot['recall'])} / {_ms(tot['precision'])} | **{tot['suff']}/{tot['feas']} = {rate:.2f}** | "
                     f"{tot['ext']} ({tot['ext_suff']}) |")  # fmt: skip
    lines += ["", "| remaining failure class | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]  # fmt: skip
    for c in sorted(classes, key=lambda c: -sum(classes[c].values())):
        lines.append(f"| {c} | " + " | ".join(str(classes[c].get(lab, 0)) for lab in labels) + " |")  # fmt: skip
    return "\n".join(lines)
