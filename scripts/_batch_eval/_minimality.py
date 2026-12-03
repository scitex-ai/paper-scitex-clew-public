"""E2 MINIMALITY (node ablation) and SIZE of claim slices.

    python -m scripts._batch_eval minimality OUT_DIR... --image SIF
    python -m scripts._batch_eval minimality-table OUT_ROOT [--prefix probe- new- ...]

Operates on a finished probe or replay directory (``OUT_DIR/workdir`` is the
project after the replay, ``OUT_DIR/evaluation/slices.json`` its claim
slices, ``OUT_DIR/stage`` the replay's home and /tmp) and writes
``OUT_DIR/evaluation/minimality.json``. Every re-execution goes through the
SAME sandbox path as the sufficiency check (``_e2.sufficiency``: fresh empty
sandbox, network none, fresh private database, the snapshot read-only).

Minimality (decided empirically; Clew's own view of what is needed is never
consulted): for each claim and slice level L (0, 1, 2), the level's slice is
turned into a re-execution plan (``_e2.slice_plan``). Plans equal across
claims or levels are executed once. The unablated plan is re-run first as the
CONTROL; when it does not reproduce the claim, the claim/level is reported as
skipped with that reason (never dropped). Otherwise each ablatable node of
the slice is ablated alone:

====== ============================================ =========================
class  node                                         ablation deciding
====== ============================================ =========================
run    a slice run (a recorded session)             ``skip``: not executed, so
                                                    its outputs are absent
input  a slice file no slice run produced, inside   ``perturbed`` (values
       the project                                  rotated, syntax kept) and
                                                    ``truncated`` (first half
                                                    kept): hash-different
                                                    placeholders (``_perturb``)
external  the same, outside the project             ``perturbed``, ``truncated``
code   a file a slice run loaded as code            ``absent``: not copied
script a run's own script that is also a slice file ``absent``
====== ============================================ =========================

``input``/``external`` are also ablated ``absent``: a node whose absence
breaks the claim but whose placeholders do not is reported as
``exec_only`` (read, but its content does not reach the claim). A node is
NECESSARY when ANY of its deciding ablations breaks the claim, i.e. the target is not
re-produced with the recorded hash and the claim value (when a locator
exists) does not re-read. Files a slice run produced (the target and
intermediates) are not ablated: they are re-produced, never copied, and are
counted separately. The ablation count per plan is capped (``cap``); nodes
over the cap are listed with the reason, never silently dropped.

Size: per claim and level, Clew's own counts (nodes, edges, files, runs) and
the REVIEWER view of the slice: the distinct files a reader opens (slice
files plus the slice runs' scripts) and their bytes. The raw material a
reviewer would otherwise read is every regular file in the project after the
run (symlinks not followed), excluding the VCS directory ``.git/`` and the
SciTeX runtime directory ``.scitex/``; it contains the session logs
(``<script>_out/<state>/<id>/logs/``: stdout and stderr), the rest of the
session run directories, and the project's code, configs, data and outputs,
reported separately. Ratios are slice / L0 closure and slice / raw.

Two further raw VIEWS separate the provenance material a reviewer reads from
bulk that is the same with or without Clew (``views``; every view removes the
SAME files from the slice and from the raw material, so slice/raw stays <= 1
inside the project):

=============== ==============================================================
view            files removed from both sides
=============== ==============================================================
``all``         none (the original slice/raw, kept unchanged)
``no_run_dirs`` session run directories (``<script>_out/<state>/<id>/``: the
                logs, ``CONFIGS/`` and the rest); their size depends on the
                scitex-session version, not on the slice
``no_inputs``   the project's input data: files inside the project, outside
                the session run directories, that the INDEPENDENT syscall
                trace (``evaluation/e1.json``, truth items only) saw a run
                read as ``input`` and that no traced run wrote
``neither``     both of the above: the code, configs, outputs and documents
                a reviewer reads, against the slice's share of them
=============== ==============================================================

``no_inputs`` and ``neither`` are undefined (``None``) when the directory has
no ``e1.json``.
External slice files (outside the project) are in every view's slice but in
no raw view, as in ``all``. ``minimality-size`` recomputes the size part of a
kept ``minimality.json`` from its directory without re-running any ablation.
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import statistics as st
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts._runner._files import read_json, write_json
from scripts._runner._layout import STAGE_ROOT

from ._e2 import _image_packages, slice_plan, sufficiency
from ._replay_plan import C_PROJECT, external_host_path

LEVELS = ("0", "1", "2")
#: the ablations that decide necessity, per node class (necessary when ANY breaks the claim)
DECIDING = {"run": ("skip",), "input": ("perturbed", "truncated"), "external": ("perturbed", "truncated"),
            "code": ("absent",), "script": ("absent",)}  # fmt: skip
#: every ablation run per node class
MODES = {k: (*v, "absent") if "absent" not in v and k in ("input", "external") else v for k, v in DECIDING.items()}  # fmt: skip
CAP = 80
_STATE_DIR = re.compile(r"^(RUNNING|FINISHED_[A-Z]+)$")
_RAW_EXCLUDED = (".git", ".scitex")
#: raw views (module doc); ``all`` is the original raw material
VIEWS = ("all", "no_run_dirs", "no_inputs", "neither")


def _rel(path: str) -> str:
    return (
        os.path.relpath(path, C_PROJECT) if path.startswith(C_PROJECT + "/") else path
    )


def node_units(plan: dict, j: dict) -> tuple[list[dict], list[str]]:
    """The ablatable nodes of a level's slice and its produced files.

    Returns ``(units, produced)``: ``units`` are ``{"name", "class", "path" or
    "session_id"}``; ``produced`` are the slice files a slice run wrote.
    """
    produced = sorted({e["target"][5:] for e in j.get("edges") or [] if e["kind"] == "output"})  # fmt: skip
    ext = {x["path"] for x in plan.get("externals") or []}
    code = set(plan.get("code_inputs") or [])
    scripts = plan.get("scripts") or {}
    script_files = {p for p in scripts.values() if p}
    units: list[dict] = []
    names: set[str] = set()
    for r in plan["runs"]:
        sid = r["session_id"]
        s = scripts.get(sid) or ""
        name = "run:" + (_rel(s) if s else (r.get("argv") or ["?"])[0])
        if name in names:
            name += f"@{sid}"
        names.add(name)
        units.append({"name": name, "class": "run", "session_id": sid})
    for f in sorted({x["path"] for x in j.get("files") or []} - set(produced)):
        cls = ("external" if f in ext else "code" if f in code
               else "script" if f in script_files else "input")  # fmt: skip
        units.append({"name": _rel(f), "class": cls, "path": f})
    return units, produced


def ablated(plan: dict, unit: dict, mode: str) -> dict:
    """``plan`` with ONE node ablated (``skip`` / ``absent`` / ``perturbed``)."""
    p = copy.deepcopy(plan)
    if mode == "skip":
        p["runs"] = [r for r in p["runs"] if r["session_id"] != unit["session_id"]]
    elif mode == "absent":
        p["files"] = [f for f in p["files"] if f != unit["path"]]
        p["externals"] = [
            x for x in p.get("externals") or [] if x["path"] != unit["path"]
        ]
    elif mode in ("perturbed", "truncated"):
        p["perturb"] = [unit["path"]]
        p["perturb_how"] = "rotate" if mode == "perturbed" else "truncate"
    else:
        raise ValueError(f"unknown ablation mode {mode!r}")
    return p


def reproduces(rerun: dict, claim_id: str) -> bool:
    """The claim is re-produced: the target's recorded hash, or its value."""
    v = (rerun.get("values") or {}).get(claim_id) or {}
    return bool(rerun.get("hash_match") or (v.get("checked") and v.get("match")))


def _frozen(x):
    if isinstance(x, dict):
        return tuple(sorted((k, _frozen(v)) for k, v in x.items()))
    if isinstance(x, list):
        return tuple(_frozen(v) for v in x)
    return x


def _plan_key(plan: dict) -> tuple:
    """Identity of a plan regardless of the claims it serves."""
    return _frozen({k: v for k, v in plan.items() if k != "claims"})


def build_groups(sl: dict, image_pkgs: dict) -> tuple[list[dict], dict]:
    """Distinct level plans across claims and levels.

    Returns ``(groups, index)``; ``index[cid][level]`` is a group number or
    ``{"skipped": reason}``.
    """
    runs = {r["session_id"]: r for r in sl.get("runs") or []}
    groups: dict[str, dict] = {}
    index: dict = {}
    for c in sl.get("claims") or []:
        cid = c["claim_id"]
        index[cid] = {}
        for lvl in LEVELS:
            j = ((sl["slices"].get(cid) or {}).get(lvl) or {}).get("json")
            if not j:
                index[cid][lvl] = {"skipped": "no slice at this level"}
                continue
            plan = slice_plan(j, runs, image_pkgs)
            if not plan or not plan["runs"]:
                index[cid][lvl] = {"skipped": "slice has no recorded run"}
                continue
            key = _plan_key(plan)
            g = groups.setdefault(
                key, {"plan": plan, "slice": j, "levels": set(), "claims": {}}
            )
            g["levels"].add(lvl)
            g["claims"][cid] = {k: c.get(k) for k in ("claim_id", "claim_value", "source_keys", "tolerance")}  # fmt: skip
            index[cid][lvl] = list(groups).index(key)
    out = []
    for g in groups.values():
        g["plan"]["claims"] = list(g["claims"].values())
        out.append({**g, "levels": sorted(g["levels"])})
    return out, index


def ablate_group(
    rd: Path, ev: Path, image: Path, gi: int, g: dict, run_id: str,
    ext_roots: dict[str, Path], jobs: int = 4, cap: int = CAP,
) -> dict:  # fmt: skip
    """Control re-run of a group's plan, then one re-run per (node, mode)."""
    plan = g["plan"]
    cids = [c["claim_id"] for c in plan["claims"]]
    base = sufficiency(rd, ev, image, f"m{gi}_base", plan, run_id, ext_roots)
    base_ok = {cid: bool(base.get("runs_ok") and reproduces(base, cid)) for cid in cids}
    units, produced = node_units(plan, g["slice"])
    res: dict = {"levels": g["levels"], "target": plan["target"], "claims": cids,
                 "base": {"runs_ok": base.get("runs_ok"), "hash_match": base.get("hash_match"), "sufficient": base_ok},
                 "units": units, "produced": [_rel(p) for p in produced], "ablations": [], "over_cap": []}  # fmt: skip
    if not any(base_ok.values()):
        res["skipped"] = (
            "control re-run of the unablated slice does not reproduce the claim"
        )
        return res
    work = [(u, m) for u in units for m in MODES[u["class"]]]
    work, over = work[:cap], work[cap:]
    res["over_cap"] = [{"name": u["name"], "mode": m} for u, m in over]

    def one(k_um):
        k, (u, m) = k_um
        out = sufficiency(
            rd, ev, image, f"m{gi}_{k}", ablated(plan, u, m), run_id, ext_roots
        )
        return {"name": u["name"], "class": u["class"], "mode": m, "runs_ok": out.get("runs_ok"),
                "rc": [r.get("rc") for r in out.get("runs") or []], "hash_match": out.get("hash_match"),
                "reproduces": {cid: reproduces(out, cid) for cid in cids}}  # fmt: skip

    with ThreadPoolExecutor(max(1, jobs)) as pool:
        res["ablations"] = list(pool.map(one, enumerate(work)))
    return res


def verdicts(group: dict, cid: str) -> dict:
    """Per-node verdicts of one claim in an ablated group."""
    by = {(a["name"], a["mode"]): a["reproduces"].get(cid) for a in group["ablations"]}
    nodes, over = [], {x["name"] for x in group.get("over_cap") or []}
    for u in group["units"]:
        dec = DECIDING[u["class"]]
        if any((u["name"], m) not in by for m in dec):
            nodes.append({"name": u["name"], "class": u["class"], "necessary": None,
                          "reason": "over the ablation cap" if u["name"] in over else "not ablated"})  # fmt: skip
            continue
        row = {"name": u["name"], "class": u["class"], "necessary": not all(by[(u["name"], m)] for m in dec),
               "broken_by": [m for m in dec if not by[(u["name"], m)]]}  # fmt: skip
        if (u["name"], "absent") in by and "absent" not in dec:
            row["absent_breaks"] = not by[(u["name"], "absent")]
        nodes.append(row)
    decided = [n for n in nodes if n["necessary"] is not None]
    nec = [n for n in decided if n["necessary"]]
    return {"n_ablatable": len(nodes), "n_decided": len(decided), "n_necessary": len(nec),
            "fraction_necessary": len(nec) / len(decided) if decided else None,
            "n_produced": len(group["produced"]), "nodes": nodes,
            "unnecessary": [{"name": n["name"], "class": n["class"]} for n in decided if not n["necessary"]],
            "exec_only": [n["name"] for n in decided if not n["necessary"] and n.get("absent_breaks")]}  # fmt: skip


# --------------------------------------------------------------------- size --


def _host_path(p: str, workdir: Path, ext_roots: dict[str, Path]) -> Path | None:
    if p == C_PROJECT or p.startswith(C_PROJECT + "/"):
        return workdir / os.path.relpath(p, C_PROJECT)
    return external_host_path(p, ext_roots)


def _in_run_dir(rel: str) -> bool:
    """``rel`` (project-relative) lies in a session run directory."""
    return any(_STATE_DIR.match(x) for x in Path(rel).parts)


def input_data(e1: dict | None) -> set[str] | None:
    """Project-relative input-data paths from the syscall trace (module doc)."""
    if e1 is None:
        return None
    truth = [it for it in e1.get("items") or []
             if it.get("status") in ("RECORDED", "MISSED") and it.get("scope") == "project"]  # fmt: skip
    written = {it["path"] for it in truth if it.get("role") == "output"}
    return {it["path"] for it in truth if it.get("role") == "input"
            and it["path"] not in written and not _in_run_dir(it["path"])}  # fmt: skip


def _views(sizes: dict[str, int], inputs: set[str] | None) -> dict:
    """Files/bytes of ``{rel: bytes}`` under each view (module doc)."""

    def tot(keep):
        kept = [b for r, b in sizes.items() if keep(r)]
        return {"files": len(kept), "bytes": sum(kept)}

    return {"no_run_dirs": tot(lambda r: not _in_run_dir(r)),
            "no_inputs": None if inputs is None else tot(lambda r: r not in inputs),
            "neither": None if inputs is None else tot(lambda r: r not in inputs and not _in_run_dir(r))}  # fmt: skip


def raw_material(workdir: Path, inputs: set[str] | None = None) -> dict:
    """Files/bytes a reviewer would otherwise read (see the module doc)."""
    parts = {k: {"files": 0, "bytes": 0} for k in ("session_logs", "run_dirs_other", "project_other")}  # fmt: skip
    sizes: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(workdir):
        rel = Path(dirpath).relative_to(workdir).parts
        if not rel:
            dirnames[:] = [d for d in dirnames if d not in _RAW_EXCLUDED]
        in_run = any(_STATE_DIR.match(x) for x in rel)
        in_logs = in_run and "logs" in rel[next(i for i, x in enumerate(rel) if _STATE_DIR.match(x)):]  # fmt: skip
        part = (
            "session_logs"
            if in_logs
            else "run_dirs_other"
            if in_run
            else "project_other"
        )
        for f in filenames:
            p = Path(dirpath) / f
            if p.is_symlink() or not p.is_file():
                continue
            n = p.stat().st_size
            parts[part]["files"] += 1
            parts[part]["bytes"] += n
            sizes[str(p.relative_to(workdir))] = n
    return {"files": sum(v["files"] for v in parts.values()),
            "bytes": sum(v["bytes"] for v in parts.values()), "parts": parts,
            "views": _views(sizes, inputs),
            "input_data": None if inputs is None else sorted(inputs & set(sizes))}  # fmt: skip


def slice_size(
    j: dict, runs: dict, workdir: Path, ext_roots: dict[str, Path],
    inputs: set[str] | None = None,
) -> dict:  # fmt: skip
    """Clew's counts plus the reviewer files (slice files + run scripts)."""
    files = {f["path"] for f in j.get("files") or []}
    files |= {runs[r]["script_path"] for r in j.get("runs") or [] if r in runs and runs[r].get("script_path")}  # fmt: skip
    total, unmeasured, sizes = 0, [], {}
    for p in sorted(files):
        hp = _host_path(p, workdir, ext_roots)
        if hp is not None and hp.is_file():
            n = hp.stat().st_size
            total += n
            sizes[_rel(p)] = n
        else:
            unmeasured.append(_rel(p))
            sizes[_rel(p)] = 0
    c = j.get("counts") or {}
    return {**{k: c.get(k) for k in ("nodes", "edges", "files", "runs")},
            "reviewer_files": len(files), "bytes": total, "unmeasured": unmeasured,
            "views": _views(sizes, inputs)}  # fmt: skip


def _ratio(a, b):
    return a / b if a is not None and b else None


def _view_ratios(s: dict, raw: dict) -> dict:
    out = {}
    for v in VIEWS[1:]:
        sv, rv = (s.get("views") or {}).get(v), (raw.get("views") or {}).get(v)
        for k in ("files", "bytes"):
            out[f"{k}_vs_raw_{v}"] = _ratio(sv[k], rv[k]) if sv and rv else None
    return out


def _ext_roots(rd: Path) -> dict[str, Path]:
    stage = rd / "stage"
    return {"/tmp": stage / "work" / "tmp", "/var/tmp": stage / "work" / "var_tmp", "/home/agent": stage / "home"}  # fmt: skip


def sizes(rd: Path, sl: dict, ext_roots: dict[str, Path]) -> tuple[dict, dict]:
    """``(raw, {cid: {level: {"size", "ratios"}}})`` of one directory."""
    e1p = rd / "evaluation" / "e1.json"
    inputs = input_data(read_json(e1p) if e1p.is_file() else None)
    runs = {r["session_id"]: r for r in sl.get("runs") or []}
    raw = raw_material(rd / "workdir", inputs)
    out: dict = {}
    for c in sl.get("claims") or []:
        cid = c["claim_id"]
        sz = {}
        for lvl in LEVELS:
            j = ((sl["slices"].get(cid) or {}).get(lvl) or {}).get("json")
            sz[lvl] = slice_size(j, runs, rd / "workdir", ext_roots, inputs) if j else None
        row: dict = {}
        for lvl in LEVELS:
            s, s0 = sz[lvl], sz["0"]
            row[lvl] = {"size": s}
            if s:
                row[lvl]["ratios"] = {
                    "nodes_vs_L0": _ratio(s["nodes"], (s0 or {}).get("nodes")),
                    "files_vs_L0": _ratio(s["reviewer_files"], (s0 or {}).get("reviewer_files")),
                    "bytes_vs_L0": _ratio(s["bytes"], (s0 or {}).get("bytes")),
                    "files_vs_raw": _ratio(s["reviewer_files"], raw["files"]),
                    "bytes_vs_raw": _ratio(s["bytes"], raw["bytes"]),
                    **_view_ratios(s, raw),
                }  # fmt: skip
        out[cid] = row
    return raw, out


def resize(rd: Path, ext_roots: dict[str, Path] | None = None) -> dict:
    """Recompute the size part of a kept ``minimality.json`` (no re-execution)."""
    ev = rd / "evaluation"
    m = read_json(ev / "minimality.json")
    if "claims" not in m:
        return m
    raw, sz = sizes(rd, read_json(ev / "slices.json"), ext_roots or _ext_roots(rd))
    m["raw"] = raw
    for cid, row in m["claims"].items():
        for lvl in LEVELS:
            new = (sz.get(cid) or {}).get(lvl) or {"size": None}
            row.setdefault(lvl, {})["size"] = new["size"]
            if "ratios" in new:
                row[lvl]["ratios"] = new["ratios"]
            else:
                row[lvl].pop("ratios", None)
    write_json(ev / "minimality.json", m)
    return m


# --------------------------------------------------------------- top level --


def minimality(
    rd: Path, image: Path, run_id: str, ext_roots: dict[str, Path] | None = None,
    jobs: int = 4, cap: int = CAP,
) -> dict:  # fmt: skip
    """Minimality + size of every claim of one probe/replay directory."""
    ev = rd / "evaluation"
    if ext_roots is None:
        ext_roots = _ext_roots(rd)
    if not (ev / "slices.json").is_file():
        out = {"error": "no slices.json"}
        write_json(ev / "minimality.json", out)
        return out
    sl = read_json(ev / "slices.json")
    pk = _image_packages(image, STAGE_ROOT / "_ev_image_pkgs" / f"{image.stem}.json")
    mev = ev / "minimality"
    shutil.rmtree(mev, ignore_errors=True)
    mev.mkdir(parents=True)
    groups, index = build_groups(sl, pk)
    done = [ablate_group(rd, mev, image, gi, g, run_id, ext_roots, jobs, cap) for gi, g in enumerate(groups)]  # fmt: skip
    raw, sz = sizes(rd, sl, ext_roots)
    claims: dict = {}
    for cid, lv in index.items():
        row: dict = {}
        for lvl in LEVELS:
            ent = lv[lvl]
            if isinstance(ent, dict):
                m = dict(ent)
            else:
                g = done[ent]
                if g.get("skipped"):
                    m = {"skipped": g["skipped"], "group": ent}
                elif not g["base"]["sufficient"].get(cid):
                    m = {
                        "skipped": "control re-run does not reproduce this claim",
                        "group": ent,
                    }
                else:
                    m = {**verdicts(g, cid), "group": ent}
            row[lvl] = {"minimality": m, **sz[cid][lvl]}
        claims[cid] = row
    out = {
        "run_id": run_id,
        "image": str(image),
        "cap": cap,
        "raw": raw,
        "claims": claims,
        "groups": done,
    }
    write_json(ev / "minimality.json", out)
    return out


#: slice/raw ratios against the raw views (module doc), in table order
VIEW_RATIOS = tuple(f"{k}_vs_raw_{v}" for k in ("files", "bytes") for v in VIEWS[1:])  # fmt: skip


def summarize(m: dict) -> dict:
    """Pooled numbers of one directory's minimality.json, per level."""
    per: dict = {}
    for lvl in LEVELS:
        d = {"claims": 0, "ablated": 0, "skipped": {}, "decided": 0, "necessary": 0, "fractions": [],
             "unnecessary": {}, "exec_only": 0, "bytes_vs_raw": [], "files_vs_raw": [], "nodes_vs_L0": [],
             "bytes_vs_L0": [], "nodes": [], "bytes": [], **{k: [] for k in VIEW_RATIOS}}  # fmt: skip
        for row in (m.get("claims") or {}).values():
            r = row.get(lvl) or {}
            d["claims"] += 1
            mm = r.get("minimality") or {}
            if "skipped" in mm:
                d["skipped"][mm["skipped"]] = d["skipped"].get(mm["skipped"], 0) + 1
            else:
                d["ablated"] += 1
                d["decided"] += mm["n_decided"]
                d["necessary"] += mm["n_necessary"]
                if mm["fraction_necessary"] is not None:
                    d["fractions"].append(mm["fraction_necessary"])
                for u in mm["unnecessary"]:
                    d["unnecessary"][u["class"]] = (
                        d["unnecessary"].get(u["class"], 0) + 1
                    )
                d["exec_only"] += len(mm["exec_only"])
            for k in ("bytes_vs_raw", "files_vs_raw", "nodes_vs_L0", "bytes_vs_L0", *VIEW_RATIOS):
                v = (r.get("ratios") or {}).get(k)
                if v is not None:
                    d[k].append(v)
            if r.get("size"):
                d["nodes"].append(r["size"]["nodes"])
                d["bytes"].append(r["size"]["bytes"])
        per[lvl] = d
    return per


def _med(xs):
    return "–" if not xs else f"{st.median(xs):.3g}"


def table(out_root: Path, prefixes: list[str]) -> str:
    """Markdown: per directory and level, necessity and size ratios."""
    rows = ["| run | level | claims ablated (skipped) | necessary nodes / decided (pooled) | per-claim fraction necessary, median | "
            "unnecessary by class | read-but-content-unused | slice nodes, median | slice/L0 nodes, median | "
            "slice/L0 bytes, median | slice/raw files, median | slice/raw bytes, median | raw files / bytes |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    pooled = {lvl: {"necessary": 0, "decided": 0, "claims": 0, "ablated": 0, "fr": [], "un": {}, "exec": 0,
                    "br": [], "fr_raw": [], "nl0": [], "bl0": [], "nodes": []} for lvl in LEVELS}  # fmt: skip
    skipped: dict = {}
    for prefix in prefixes:
        for p in sorted(out_root.glob(f"{prefix}*/evaluation/minimality.json")):
            m = read_json(p)
            raw = m.get("raw") or {}
            for lvl, d in summarize(m).items():
                P = pooled[lvl]
                for a, b in (("necessary", "necessary"), ("decided", "decided"), ("claims", "claims"), ("ablated", "ablated"), ("exec", "exec_only")):  # fmt: skip
                    P[a] += d[b]
                P["fr"] += d["fractions"]
                P["br"] += d["bytes_vs_raw"]
                P["fr_raw"] += d["files_vs_raw"]
                P["nl0"] += d["nodes_vs_L0"]
                P["bl0"] += d["bytes_vs_L0"]
                P["nodes"] += d["nodes"]
                for k, v in d["unnecessary"].items():
                    P["un"][k] = P["un"].get(k, 0) + v
                for k, v in d["skipped"].items():
                    skipped.setdefault(k, {l: 0 for l in LEVELS})[lvl] += v
                un = (
                    ", ".join(f"{k} {v}" for k, v in sorted(d["unnecessary"].items()))
                    or "–"
                )
                sk = sum(d["skipped"].values())
                rows.append(f"| {p.parent.parent.name} | L{lvl} | {d['ablated']} ({sk}) | {d['necessary']}/{d['decided']} | "
                            f"{_med(d['fractions'])} | {un} | {d['exec_only']} | {_med(d['nodes'])} | {_med(d['nodes_vs_L0'])} | "
                            f"{_med(d['bytes_vs_L0'])} | {_med(d['files_vs_raw'])} | {_med(d['bytes_vs_raw'])} | "
                            f"{raw.get('files')} / {raw.get('bytes')} |")  # fmt: skip
    for lvl in LEVELS:
        P = pooled[lvl]
        frac = (
            f"{P['necessary']}/{P['decided']} = {P['necessary'] / P['decided']:.2f}"
            if P["decided"]
            else "–"
        )
        un = ", ".join(f"{k} {v}" for k, v in sorted(P["un"].items())) or "–"
        rows.append(f"| **all** | L{lvl} | {P['ablated']} ({P['claims'] - P['ablated']}) | **{frac}** | {_med(P['fr'])} | {un} | "
                    f"{P['exec']} | {_med(P['nodes'])} | {_med(P['nl0'])} | {_med(P['bl0'])} | {_med(P['fr_raw'])} | "
                    f"**{_med(P['br'])}** | |")  # fmt: skip
    if skipped:
        rows += ["", "| skip reason (claims) | L0 | L1 | L2 |", "|---|---|---|---|"]
        for k, v in sorted(skipped.items()):
            rows.append(f"| {k} | {v['0']} | {v['1']} | {v['2']} |")
    return "\n".join(rows) + "\n\n" + views_table(out_root, prefixes)


def _view(raw: dict, v: str) -> str:
    x = raw if v == "all" else (raw.get("views") or {}).get(v)
    return "–" if not x else f"{x['files']} / {x['bytes']}"


def views_table(out_root: Path, prefixes: list[str]) -> str:
    """Markdown: slice/raw against each raw view (``VIEWS``, module doc)."""
    trip = " / ".join(v.replace("_", " ") for v in VIEWS)
    rows = [f"| run | level | slice/raw files, median: {trip} | slice/raw bytes, median: {trip} | "
            "raw files / bytes: " + " | ".join(v.replace("_", " ") for v in VIEWS) + " |",
            "|---|---|---|---|" + "---|" * (len(VIEWS) - 1)]  # fmt: skip
    keys = {w: (f"{w}_vs_raw", *(f"{w}_vs_raw_{v}" for v in VIEWS[1:])) for w in ("files", "bytes")}
    pooled = {lvl: {k: [] for ks in keys.values() for k in ks} for lvl in LEVELS}
    for prefix in prefixes:
        for p in sorted(out_root.glob(f"{prefix}*/evaluation/minimality.json")):
            m = read_json(p)
            raw = m.get("raw") or {}
            for lvl, d in summarize(m).items():
                for ks in keys.values():
                    for k in ks:
                        pooled[lvl][k] += d[k]
                cells = [" / ".join(_med(d[k]) for k in keys[w]) for w in ("files", "bytes")]
                rows.append(f"| {p.parent.parent.name} | L{lvl} | {cells[0]} | {cells[1]} | "
                            + " | ".join(_view(raw, v) for v in VIEWS) + " |")  # fmt: skip
    for lvl in LEVELS:
        P = pooled[lvl]
        cells = [" / ".join(_med(P[k]) for k in keys[w]) for w in ("files", "bytes")]
        rows.append(f"| **all** | L{lvl} | {cells[0]} | **{cells[1]}** |" + " |" * len(VIEWS))
    return "\n".join(rows) + "\n"
