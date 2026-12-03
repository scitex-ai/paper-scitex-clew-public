"""Fault classes, their candidate targets in a completed project, and plans.

Ground truth is what the plan PLANTS — never Clew's report. Candidates are
read from the base's own record (``inventory.json``: claims, runs and each
claim's level-1 slice), so every class is defined generally, for any project:

=====================  ===========================================  ==============  ==========
fault                  plant (one per copy)                          planted node    expected
=====================  ===========================================  ==============  ==========
altered_input          change bytes of a leaf DATA input of a claim  file            18
stale_output           hand-edit a claim's source file               file            12
wrong_binding          run a broken twin of the producing script;    claim           21
                       re-register the claim on the twin's output
value_transcription    change only the claimed number (the claim's   claim           21
                       text ``claim_value`` and, when registered,
                       its structured ``value``, consistently)
transcription_text     change only the claim's TEXT (``claim_value``) claim          21
                       where a structured ``value`` is also
                       registered (the manuscript number drifts from
                       the registration)
capture_loss          write the result with raw I/O in a plain      claim           13
                       (non-session) process; claim re-registered
                       on that file
external_changed       change bytes of an input OUTSIDE the project  file            18
external_missing       delete an input outside the project           file            22
code_edited            edit a code input: an entry script, an        file            18
                       imported/exec'd module or a notebook cell
control_copy           nothing (unmodified copy)                     -               0
control_touch          bump mtimes of every slice file, no bytes     -               0
=====================  ===========================================  ==============  ==========

Target choice is random with a recorded seed: per (project, class), up to
``per_class`` distinct candidates are drawn without replacement by
``random.Random(f"{seed}|{project}|{class}")``.
"""

from __future__ import annotations

import os
import random

from scripts._batch_eval._e2 import run_argv

from ._plantlib import _NUM, is_code, perturb_value, raw_path, stated_number, twin_path

C_PROJECT = "/work/project"
FAULTS = ("altered_input", "stale_output", "wrong_binding", "value_transcription", "transcription_text",
          "capture_loss", "external_changed", "external_missing", "code_edited")  # fmt: skip
CONTROLS = ("control_copy", "control_touch")
#: Clew exit code(s) the class should produce (the published contract).
EXPECTED = {"altered_input": {18}, "stale_output": {12}, "wrong_binding": {21},
            "value_transcription": {21}, "transcription_text": {21}, "capture_loss": {13},
            "external_changed": {18}, "external_missing": {22}, "code_edited": {18},
            "control_copy": {0}, "control_touch": {0}}  # fmt: skip
#: Classes whose planted node is a claim (all others: a file).
CLAIM_NODE = {
    "wrong_binding",
    "value_transcription",
    "transcription_text",
    "capture_loss",
}
#: Classes Clew can only detect through a value locator (``source_keys``).
NEEDS_LOCATOR = {"wrong_binding", "value_transcription", "transcription_text"}


def in_project(path: str) -> bool:
    return path.startswith(C_PROJECT + "/")


def abs_path(path: str | None) -> str:
    """A recorded path as an absolute container path (relative = project-relative)."""
    if not path:
        return ""
    return path if os.path.isabs(path) else os.path.normpath(os.path.join(C_PROJECT, path))  # fmt: skip


def _states_number(claim: dict) -> bool:
    """The claim text holds a number that is not part of a label."""
    return bool(_NUM.search(claim.get("claim_value") or ""))


def _has_digit(claim: dict) -> bool:
    """Candidacy for a transcription plant: any digit in the text (a label
    digit included, so a claim whose value cannot be located in its text is
    planned as refused and counted)."""
    return any(ch.isdigit() for ch in claim.get("claim_value") or "")


def perturbed_fields(claim: dict, text_only: bool = False) -> dict | None:
    """The transcription plant's changed claim fields; ``None`` if the number
    that states the claim's value cannot be identified in its text
    (``stated_number``) — then the plant is refused, never guessed: changing
    the first number of the text is a no-op when that number is a label."""
    text = claim.get("claim_value") or ""
    m = stated_number(text, claim.get("value"))
    new = perturb_value(text, m) if m else None
    if text_only:
        return {"claim_value": new} if new is not None and claim.get("value") is not None else None  # fmt: skip
    if new is None and _states_number(claim):
        return None  # the text states a number, but which one is the value is unknown
    fields = {"claim_value": new} if new is not None else {}
    v = claim.get("value")
    if v is not None and not isinstance(v, bool):
        pv = perturb_value(str(v))
        if pv is not None:
            fields["value"] = float(pv) if isinstance(v, float) else int(float(pv)) if isinstance(v, int) else pv  # fmt: skip
    return fields or None


class Graph:
    """The recorded provenance of a completed project (union of every active
    claim's level-1 slice)."""

    def __init__(self, inv: dict):
        self.claims = {c["claim_id"]: c for c in inv.get("claims") or [] if c.get("status") != "superseded"}  # fmt: skip
        self.runs = {r["session_id"]: r for r in inv.get("runs") or []}
        self.slice = {cid: ((inv.get("slices") or {}).get(cid) or {}).get("json") or {} for cid in self.claims}  # fmt: skip
        self.inputs: dict[str, set[str]] = {}  # run -> files read
        self.outputs: dict[str, set[str]] = {}  # run -> files written
        self.external: set[str] = set()
        self.claim_files: dict[str, set[str]] = {}
        for cid, sl in self.slice.items():
            self.claim_files[cid] = {f["path"] for f in sl.get("files") or []}
            self.external |= {f["path"] for f in sl.get("files") or [] if f.get("external")}  # fmt: skip
            for e in sl.get("edges") or []:
                src, dst = e.get("source", ""), e.get("target", "")
                if e.get("kind") == "input" and src.startswith("file:"):
                    self.inputs.setdefault(dst[4:], set()).add(src[5:])
                elif e.get("kind") == "output" and dst.startswith("file:"):
                    self.outputs.setdefault(src[4:], set()).add(dst[5:])
        self.produced = set().union(*self.outputs.values()) if self.outputs else set()

    def slice_runs(self, cid: str) -> list[str]:
        return list(self.slice[cid].get("runs") or [])

    def claim_inputs(self, cid: str) -> set[str]:
        return set().union(*(self.inputs.get(r, set()) for r in self.slice_runs(cid))) if self.slice_runs(cid) else set()  # fmt: skip

    def producer(self, path: str, cid: str) -> str | None:
        hits = [r for r in self.slice_runs(cid) if path in self.outputs.get(r, set())]
        return hits[-1] if hits else None

    def descendants(self, path: str) -> set[str]:
        """Every file downstream of ``path`` (outputs of runs that read it, transitively)."""
        seen, todo = set(), [path]
        while todo:
            f = todo.pop()
            for run, ins in self.inputs.items():
                if f in ins:
                    for o in self.outputs.get(run, set()) - seen:
                        seen.add(o)
                        todo.append(o)
        return seen

    def claims_on(self, path: str) -> set[str]:
        return {cid for cid, files in self.claim_files.items() if path in files}

    def script(self, run: str) -> str | None:
        return (self.runs.get(run) or {}).get("script_path") or None


def _file_candidates(g: Graph, fault: str) -> list[str]:
    nodes: set[str] = set()
    for cid in g.claims:
        ins = g.claim_inputs(cid)
        if fault == "altered_input":
            nodes |= {p for p in ins if in_project(p) and p not in g.produced and not is_code(p) and p not in g.external}  # fmt: skip
        elif fault == "stale_output":
            src = abs_path(g.claims[cid].get("source_file"))
            if in_project(src):
                nodes.add(src)
        elif fault in ("external_changed", "external_missing"):
            nodes |= {p for p in ins if p in g.external or not in_project(p)}
        elif fault == "code_edited":
            nodes |= {p for p in ins if in_project(p) and is_code(p)}
            nodes |= {s for r in g.slice_runs(cid) if (s := g.script(r)) and in_project(s)}  # fmt: skip
    return sorted(nodes)


def code_subtype(g: Graph, path: str) -> str:
    if path.endswith(".ipynb"):
        return "notebook"
    return "entry_script" if any(g.script(r) == path for r in g.runs) else "module"


def twin_spec(g: Graph, cid: str) -> dict | None:
    """How to run the broken twin of the script that produced claim ``cid``'s
    source; ``None`` when there is no replayable Python script producer."""
    src = abs_path(g.claims[cid].get("source_file"))
    run = g.producer(src, cid)
    script = g.script(run) if run else None
    if not script or not script.endswith(".py") or not in_project(script):
        return None
    meta = g.runs[run].get("metadata") or {}
    argv, cwd = run_argv(meta), meta.get("cwd") or C_PROJECT
    tw = twin_path(script)
    guard = sorted(set().union(*g.claim_files.values()) | {abs_path(c.get("source_file")) for c in g.claims.values()} - {""})  # fmt: skip
    for i, a in enumerate(argv):
        if os.path.normpath(os.path.join(cwd, a)) == script:
            argv = [*argv[:i], tw if os.path.isabs(a) else os.path.relpath(tw, cwd), *argv[i + 1 :]]  # fmt: skip
            return {"op": "twin", "claim_id": cid, "script": script, "twin": tw, "argv": argv,
                    "cwd": cwd, "source": src, "producer": run, "guard_files": guard}  # fmt: skip
    return None


def _claim_ok(g: Graph, fault: str, cid: str) -> bool:
    c = g.claims[cid]
    # Transcription classes: every claim that states a number is a candidate;
    # one whose value-stating number cannot be identified is planned as
    # REFUSED (counted, not scored), never dropped.
    if fault == "value_transcription":
        return _has_digit(c) or c.get("value") is not None
    if fault == "transcription_text":
        return _has_digit(c) and c.get("value") is not None
    if fault == "capture_loss":
        return in_project(abs_path(c.get("source_file")))
    return twin_spec(g, cid) is not None  # wrong_binding


def candidates(g: Graph, fault: str) -> list[str]:
    if fault in CLAIM_NODE:
        return [cid for cid in sorted(g.claims) if _claim_ok(g, fault, cid)]
    return _file_candidates(g, fault)


def has_locator(claim: dict) -> bool:
    """Whether Clew can re-read the claimed value at its source: a structured
    locator (``source_keys``) is registered."""
    return bool(claim.get("source_keys"))


def plan_one(g: Graph, fault: str, target: str) -> dict:
    """The plant of ``fault`` on ``target`` (a file path or a claim id)."""
    if fault in CLAIM_NODE:
        c = g.claims[target]
        row = {"fault": fault, "node": f"claim:{target}", "claim_id": target,
               "has_locator": has_locator(c), "targets_claims": [target]}  # fmt: skip
        if fault in ("value_transcription", "transcription_text"):
            fields = perturbed_fields(c, text_only=fault == "transcription_text")
            if fields is None:
                row["ops"] = []
                row["refused"] = (
                    "the number stating the claim's value cannot be identified in its text"
                )
                row["detail"] = {
                    "before": {k: c.get(k) for k in ("claim_value", "value")}
                }
                return row
            row["ops"] = [{"op": "rebind", "claim_id": target, "fields": fields}]
            row["detail"] = {"before": {k: c.get(k) for k in fields}, "planted": fields}
        elif fault == "capture_loss":
            src = abs_path(c["source_file"])
            dest = raw_path(src)
            row["ops"] = [{"op": "raw", "claim_id": target, "source": src, "dest": dest}]  # fmt: skip
            row["detail"] = {"raw_file": dest}
        else:
            tw = twin_spec(g, target)
            row["ops"] = [tw]
            row["detail"] = {"script": tw["script"], "twin": tw["twin"]}
        return row
    row = {"fault": fault, "node": f"file:{target}", "path": target,
           "targets_claims": sorted(g.claims_on(target)),
           "descendants": sorted(g.descendants(target))}  # fmt: skip
    mode = {"external_missing": "delete", "code_edited": "code"}.get(fault, "data")
    row["ops"] = [{"op": "mutate", "path": target, "mode": mode}]
    if fault == "code_edited":
        row["detail"] = {"subtype": code_subtype(g, target)}
    return row


def plan_project(g: Graph, key: str, seed: int, per_class: int, n_controls: int = 1) -> tuple[list[dict], dict]:  # fmt: skip
    """All copies of one project: drawn faults + controls; and per-class
    candidate counts (so not-applicable classes are reported, not dropped)."""
    copies, avail = [], {}
    for fault in FAULTS:
        cands = candidates(g, fault)
        avail[fault] = len(cands)
        rng = random.Random(f"{seed}|{key}|{fault}")
        for i, t in enumerate(rng.sample(cands, min(per_class, len(cands)))):
            copies.append({"copy_id": f"{fault}-{i}", **plan_one(g, fault, t)})
    every = sorted(set().union(*g.claim_files.values())) if g.claim_files else []
    for kind in CONTROLS:
        for i in range(n_controls):
            ops = [{"op": "touch", "paths": every}] if kind == "control_touch" else []
            copies.append({"copy_id": f"{kind}-{i}", "fault": kind, "node": None, "ops": ops, "targets_claims": []})  # fmt: skip
    return copies, avail
