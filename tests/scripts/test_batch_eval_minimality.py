"""scripts._batch_eval minimality: placeholders, node units, ablated plans,
verdicts, size accounting, probe judging — and the decoy probe end to end
through the real solver image (skipped where apptainer, the image or the
private Postgres is unavailable)."""

import csv
import io
import os
import shutil
from pathlib import Path

import pytest
from scripts._batch_eval._e2 import place_externals, slice_plan
from scripts._batch_eval._minimality import (
    ablated,
    build_groups,
    input_data,
    node_units,
    raw_material,
    reproduces,
    resize,
    slice_size,
    summarize,
    table,
    verdicts,
)
from scripts._batch_eval._perturb import perturb_bytes
from scripts._batch_eval._probes import judge_minimality, load_probe
from scripts._runner._files import read_json, write_json

P = "/work/project"


# ------------------------------------------------------------ placeholder --


def test_text_placeholder_keeps_csv_shape_and_changes_every_value():
    # Arrange
    data = b"id,score\n1,0.25\n2,0.75\n"
    # Act
    out, kind = perturb_bytes(data)
    rows = list(csv.reader(io.StringIO(out.decode())))
    # Assert
    assert (kind, [len(r) for r in rows], rows[0], rows[1]) == ("text", [2, 2, 2], ["vq", "fpber"], ["2", "1.36"])  # fmt: skip


def test_binary_placeholder_is_the_complement():
    # Arrange
    data = bytes([0x00, 0xFF, 0x80, 0xC3])
    # Act
    out, kind = perturb_bytes(data)
    # Assert
    assert (kind, out) == ("binary", bytes([0xFF, 0x00, 0x7F, 0x3C]))


def test_truncated_placeholder_keeps_the_first_half_of_the_lines():
    # Arrange
    data = b"n\n10\n20\n30\n"
    # Act
    out, kind = perturb_bytes(data, "truncate")
    # Assert
    assert (kind, out) == ("text", b"n\n10\n")


@pytest.mark.parametrize("how", ["rotate", "truncate"])
@pytest.mark.parametrize("data", [b"", b"{}\n", b"--- []\n", b"x"])
def test_placeholder_always_differs_from_the_input(data, how):
    # Arrange
    original = bytes(data)
    # Act
    out, _ = perturb_bytes(data, how)
    # Assert
    assert out != original


# ------------------------------------------------------- units and plans --


def _run(sid, script, code=(), started="1"):
    return {"session_id": sid, "script_path": f"{P}/{script}" if script else "", "started_at": started,
            "metadata": {"argv": [script or "-c"], "cwd": P, "python": {"executable": "/v/bin/python"},
                         "capture": {"code_inputs": [f"{P}/{c}" for c in code]}}}  # fmt: skip


def _slice(runs, inputs, outputs, ext=(), counts=None):
    files = [{"path": f"{P}/{f}", "hash": f"h-{f}"} for f in (*inputs, *outputs)]
    files += [{"path": x, "hash": "h-ext", "external": True} for x in ext]
    edges = [{"source": f"file:{P}/{f}", "target": f"run:{runs[0]}", "kind": "input"} for f in inputs]  # fmt: skip
    edges += [{"source": f"run:{runs[-1]}", "target": f"file:{P}/{f}", "kind": "output"} for f in outputs]  # fmt: skip
    return {"targets": [f"{P}/{outputs[-1]}"], "runs": list(runs), "files": files, "edges": edges, "links": [],
            "required_not_bundled": [{"path": x, "hash": "h-ext"} for x in ext],
            "counts": counts or {"runs": len(runs), "files": len(files), "nodes": len(runs) + len(files), "edges": len(edges)}}  # fmt: skip


def _two_step():
    runs = {"s1": _run("s1", "scripts/a.py", started="1"), "s2": _run("s2", "scripts/b.py", code=["lib/h.py"], started="2")}  # fmt: skip
    j = _slice(["s1", "s2"], ["data/x.csv", "lib/h.py"], ["scripts/a_out/m.csv", "scripts/b_out/r.json"],
               ext=["/home/agent/shared/t.csv"])  # fmt: skip
    return runs, j


def test_node_units_classify_runs_inputs_code_and_externals_and_skip_produced():
    # Arrange
    runs, j = _two_step()
    plan = slice_plan(j, runs, {})
    # Act
    units, produced = node_units(plan, j)
    # Assert
    assert ([(u["name"], u["class"]) for u in units], produced) == (
        [("run:scripts/a.py", "run"), ("run:scripts/b.py", "run"), ("/home/agent/shared/t.csv", "external"),
         ("data/x.csv", "input"), ("lib/h.py", "code")],
        [f"{P}/scripts/a_out/m.csv", f"{P}/scripts/b_out/r.json"])  # fmt: skip


def test_ablated_plans_change_exactly_one_node():
    # Arrange
    runs, j = _two_step()
    plan = slice_plan(j, runs, {})
    units = {u["name"]: u for u in node_units(plan, j)[0]}
    # Act
    skip = ablated(plan, units["run:scripts/a.py"], "skip")
    absent = ablated(plan, units["data/x.csv"], "absent")
    ext = ablated(plan, units["/home/agent/shared/t.csv"], "absent")
    pert = ablated(plan, units["data/x.csv"], "truncated")
    # Assert
    assert ([r["session_id"] for r in skip["runs"]], sorted(set(plan["files"]) - set(absent["files"])),
            ext["externals"], pert["perturb"], pert["perturb_how"], plan.get("perturb"), len(plan["runs"])) == (
        ["s2"], [f"{P}/data/x.csv"], [], [f"{P}/data/x.csv"], "truncate", None, 2)  # fmt: skip


def test_build_groups_runs_a_plan_shared_by_levels_and_claims_once():
    # Arrange
    runs, j = _two_step()
    sl = {"runs": list(runs.values()),
          "claims": [{"claim_id": "c1", "claim_value": "1"}, {"claim_id": "c2", "claim_value": "2"}],
          "slices": {c: {lvl: {"json": j} for lvl in "012"} for c in ("c1", "c2")}}  # fmt: skip
    # Act
    groups, index = build_groups(sl, {})
    # Assert
    assert (len(groups), groups[0]["levels"], [c["claim_id"] for c in groups[0]["plan"]["claims"]], index["c2"]) == (
        1, ["0", "1", "2"], ["c1", "c2"], {"0": 0, "1": 0, "2": 0})  # fmt: skip


def test_build_groups_reports_a_level_without_runs_as_skipped():
    # Arrange
    runs, j = _two_step()
    sl = {"runs": list(runs.values()), "claims": [{"claim_id": "c1"}],
          "slices": {"c1": {"0": {"json": j}, "1": {"json": {**j, "runs": []}}, "2": {"rc": 2}}}}  # fmt: skip
    # Act
    _, index = build_groups(sl, {})
    # Assert
    assert index["c1"] == {"0": 0, "1": {"skipped": "slice has no recorded run"}, "2": {"skipped": "no slice at this level"}}  # fmt: skip


@pytest.mark.parametrize(
    "rerun, ok",
    [({"hash_match": True}, True), ({"hash_match": False, "values": {"c": {"checked": True, "match": True}}}, True),
     ({"hash_match": False, "values": {"c": {"checked": False}}}, False), ({}, False)],
)  # fmt: skip
def test_reproduces_by_hash_or_value(rerun, ok):
    # Arrange
    claim_id = "c"
    # Act
    got = reproduces(rerun, claim_id)
    # Assert
    assert got is ok


def test_verdicts_mark_decoy_unnecessary_and_exec_only():
    # Arrange
    units = [{"name": "run:a.py", "class": "run"}, {"name": "x.csv", "class": "input"},
             {"name": "decoy.csv", "class": "input"}, {"name": "big.csv", "class": "input"}]  # fmt: skip
    ab = [("run:a.py", "skip", False), ("x.csv", "perturbed", True), ("x.csv", "truncated", False),
          ("x.csv", "absent", False), ("decoy.csv", "perturbed", True), ("decoy.csv", "truncated", True),
          ("decoy.csv", "absent", False)]  # fmt: skip
    group = {"units": units, "produced": ["out.json"], "over_cap": [{"name": "big.csv", "mode": "perturbed"}],
             "ablations": [{"name": n, "mode": m, "reproduces": {"c": r}} for n, m, r in ab]}  # fmt: skip
    # Act
    v = verdicts(group, "c")
    # Assert
    assert (v["n_ablatable"], v["n_decided"], v["n_necessary"], v["unnecessary"], v["exec_only"],
            [n.get("reason") for n in v["nodes"]][-1]) == (
        4, 3, 2, [{"name": "decoy.csv", "class": "input"}], ["decoy.csv"], "over the ablation cap")  # fmt: skip


# ------------------------------------------------------------------- size --


def _tree(root: Path, files: dict[str, int]):
    for rel, n in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * n)


def test_raw_material_counts_logs_run_dirs_and_project_but_not_vcs_or_runtime(
    tmp_path: Path,
):
    # Arrange
    _tree(tmp_path, {"data/x.csv": 10, "scripts/a.py": 5, "scripts/a_out/m.csv": 3,
                     "scripts/a_out/FINISHED_SUCCESS/s1-main/logs/stdout.log": 7,
                     "scripts/a_out/FINISHED_SUCCESS/s1-main/logs/stderr.log": 2,
                     "scripts/a_out/FINISHED_SUCCESS/s1-main/CONFIGS/CONFIG.yaml": 4,
                     ".git/objects/ab": 100, ".scitex/clew/db": 100})  # fmt: skip
    os.symlink("data/x.csv", tmp_path / "alias.csv")
    # Act
    raw = raw_material(tmp_path)
    # Assert
    assert (raw["files"], raw["bytes"], raw["parts"]) == (6, 31, {
        "session_logs": {"files": 2, "bytes": 9}, "run_dirs_other": {"files": 1, "bytes": 4},
        "project_other": {"files": 3, "bytes": 18}})  # fmt: skip


def test_slice_size_counts_slice_files_plus_scripts_and_measures_externals(
    tmp_path: Path,
):
    # Arrange
    runs, j = _two_step()
    wd, home = tmp_path / "wd", tmp_path / "home"
    _tree(wd, {"data/x.csv": 10, "lib/h.py": 4, "scripts/a.py": 5, "scripts/b.py": 6,
               "scripts/a_out/m.csv": 3, "scripts/b_out/r.json": 2})  # fmt: skip
    _tree(home, {"shared/t.csv": 8})
    # Act
    s = slice_size(j, runs, wd, {"/home/agent": home})
    # Assert
    assert (s["reviewer_files"], s["bytes"], s["unmeasured"], s["nodes"]) == (
        7,
        38,
        [],
        7,
    )


def _e1(items):
    return {"items": [{"path": p, "role": r, "status": st, "scope": sc} for p, r, st, sc in items]}


def test_input_data_is_traced_reads_no_traced_run_wrote_outside_run_dirs():
    # Arrange
    e1 = _e1([("data/x.csv", "input", "RECORDED", "project"), ("data/missed.csv", "input", "MISSED", "project"),
              ("data/extra.csv", "input", "EXTRA", "project"), ("/home/agent/t.csv", "input", "RECORDED", "external"),
              ("scripts/a_out/m.csv", "output", "RECORDED", "project"), ("scripts/a_out/m.csv", "input", "RECORDED", "project"),
              ("scripts/a_out/FINISHED_SUCCESS/s1-main/CONFIGS/CONFIG.yaml", "input", "RECORDED", "project"),
              ("scripts/a.py", "script", "RECORDED", "project")])  # fmt: skip
    # Act
    got = input_data(e1)
    # Assert
    assert (got, input_data(None)) == ({"data/x.csv", "data/missed.csv"}, None)


def test_raw_views_remove_run_dirs_and_input_data(tmp_path: Path):
    # Arrange
    _tree(tmp_path, {"data/x.csv": 10, "scripts/a.py": 5, "scripts/a_out/m.csv": 3,
                     "scripts/a_out/FINISHED_SUCCESS/s1-main/logs/stdout.log": 7,
                     "scripts/a_out/FINISHED_SUCCESS/s1-main/CONFIGS/CONFIG.yaml": 4})  # fmt: skip
    # Act
    raw = raw_material(tmp_path, {"data/x.csv", "data/gone.csv"})
    # Assert
    assert (raw["files"], raw["bytes"], raw["views"], raw["input_data"]) == (5, 29, {
        "no_run_dirs": {"files": 3, "bytes": 18}, "no_inputs": {"files": 4, "bytes": 19},
        "neither": {"files": 2, "bytes": 8}}, ["data/x.csv"])  # fmt: skip


def test_slice_views_remove_the_same_files_as_the_raw_views(tmp_path: Path):
    # Arrange
    runs, j = _two_step()
    wd, home = tmp_path / "wd", tmp_path / "home"
    _tree(wd, {"data/x.csv": 10, "lib/h.py": 4, "scripts/a.py": 5, "scripts/b.py": 6,
               "scripts/a_out/m.csv": 3, "scripts/b_out/r.json": 2})  # fmt: skip
    _tree(home, {"shared/t.csv": 8})
    # Act
    s = slice_size(j, runs, wd, {"/home/agent": home}, {"data/x.csv"})
    # Assert
    assert (s["bytes"], s["views"]) == (38, {"no_run_dirs": {"files": 7, "bytes": 38},
                                             "no_inputs": {"files": 6, "bytes": 28},
                                             "neither": {"files": 6, "bytes": 28}})  # fmt: skip


def test_resize_recomputes_size_and_keeps_the_minimality_verdicts(tmp_path: Path):
    # Arrange
    runs, j = _two_step()
    rd = tmp_path / "probe-x"
    _tree(rd / "workdir", {"data/x.csv": 10, "lib/h.py": 4, "scripts/a.py": 5, "scripts/b.py": 6,
                           "scripts/a_out/m.csv": 3, "scripts/b_out/r.json": 2,
                           "scripts/b_out/FINISHED_SUCCESS/s2-main/CONFIGS/CONFIG.yaml": 70})  # fmt: skip
    _tree(rd / "stage" / "home", {"shared/t.csv": 8})
    verdict = {"n_decided": 1, "n_necessary": 1, "fraction_necessary": 1.0, "exec_only": [], "unnecessary": [], "nodes": []}  # fmt: skip
    write_json(rd / "evaluation" / "slices.json", {"claims": [{"claim_id": "c"}], "runs": list(runs.values()),
                                                   "slices": {"c": {lvl: {"json": j} for lvl in "012"}}})  # fmt: skip
    write_json(rd / "evaluation" / "e1.json", _e1([("data/x.csv", "input", "RECORDED", "project")]))
    write_json(rd / "evaluation" / "minimality.json", {"raw": {"files": 1, "bytes": 1},
                                                       "claims": {"c": {lvl: {"minimality": verdict} for lvl in "012"}}})  # fmt: skip
    # Act
    m = resize(rd)
    md = table(tmp_path, ["probe-"])
    # Assert
    r = m["claims"]["c"]["1"]
    assert (m["raw"]["bytes"], r["minimality"], r["size"]["bytes"], round(r["ratios"]["bytes_vs_raw"], 3),
            round(r["ratios"]["bytes_vs_raw_no_run_dirs"], 3), round(r["ratios"]["bytes_vs_raw_no_inputs"], 3),
            "| **all** | L1 | 1 / 1.17 / 1 / 1.2 | **0.38 / 1.27 / 0.311 / 1.4** | | | | |" in md,
            "| probe-x | L1 | 1 / 1.17 / 1 / 1.2 | 0.38 / 1.27 / 0.311 / 1.4 | 7 / 100 | 6 / 30 | 6 / 90 | 5 / 20 |" in md) == (
        100, verdict, 38, 0.38, 1.267, 0.311, True, True)  # fmt: skip


def test_place_externals_perturbs_a_copy_and_leaves_the_source(tmp_path: Path):
    # Arrange
    src = tmp_path / "replay_home" / "shared" / "t.csv"
    src.parent.mkdir(parents=True)
    src.write_text("n\n1\n")
    stage = tmp_path / "stage"
    # Act
    placed = place_externals([{"path": "/home/agent/shared/t.csv"}], {"/home/agent": tmp_path / "replay_home"},
                             stage, perturb={"/home/agent/shared/t.csv"})  # fmt: skip
    # Assert
    assert (placed["available"], (stage / "home/shared/t.csv").read_text(), src.read_text()) == (
        ["/home/agent/shared/t.csv"], "a\n2\n", "n\n1\n")  # fmt: skip


# ----------------------------------------------------------------- judging --


def _m(nodes, exec_only=()):
    return {"claims": {"c": {"1": {"minimality": {"nodes": [{"name": n, "necessary": v} for n, v in nodes.items()],
                                                  "exec_only": list(exec_only)}}}}}  # fmt: skip


def _decoy_slices(extra_file=None):
    files = [{"path": f"{P}/data/signal.csv"}, {"path": f"{P}/data/decoy.csv"}]
    if extra_file:
        files.append({"path": f"{P}/{extra_file}"})
    return {"runs": [{"session_id": "s1", "script_path": f"{P}/scripts/01_prep.py"},
                     {"session_id": "s2", "script_path": f"{P}/scripts/02_stat.py"}],
            "slices": {"c": {"1": {"json": {"files": files, "runs": ["s1", "s2"]}}}}}  # fmt: skip


_TRUTH = {"data/signal.csv": True, "run:scripts/01_prep.py": True, "run:scripts/02_stat.py": True, "data/decoy.csv": False}  # fmt: skip


def test_judge_minimality_passes_the_constructed_answer():
    # Arrange
    want = load_probe("minimal_decoy")["expect"]["minimality"]
    # Act
    got = judge_minimality(want, _m(_TRUTH, ["data/decoy.csv"]), _decoy_slices())
    # Assert
    assert all(got.values()) and set(got) == {"minimality_ablated", "minimality_necessary", "minimality_unnecessary",
                                              "minimality_exec_only", "minimality_not_in_slice"}  # fmt: skip


@pytest.mark.parametrize(
    "nodes, slices, failed",
    [({**_TRUTH, "data/decoy.csv": True}, _decoy_slices(), "minimality_unnecessary"),
     ({**_TRUTH, "data/signal.csv": False}, _decoy_slices(), "minimality_necessary"),
     (_TRUTH, _decoy_slices("data/other.csv"), "minimality_not_in_slice")],
)  # fmt: skip
def test_judge_minimality_fails_a_wrong_answer(nodes, slices, failed):
    # Arrange
    want = load_probe("minimal_decoy")["expect"]["minimality"]
    # Act
    got = judge_minimality(want, _m(nodes, ["data/decoy.csv"]), slices)
    # Assert
    assert [k for k, v in got.items() if not v] == [failed]


def test_table_pools_necessity_and_lists_skip_reasons(tmp_path: Path):
    # Arrange
    ok = {"minimality": {"n_decided": 4, "n_necessary": 3, "fraction_necessary": 0.75, "exec_only": ["d"],
                         "unnecessary": [{"name": "d", "class": "input"}], "nodes": []},
          "size": {"nodes": 6, "bytes": 50}, "ratios": {"bytes_vs_raw": 0.05, "files_vs_raw": 0.1, "nodes_vs_L0": 1.0, "bytes_vs_L0": 1.0}}  # fmt: skip
    bad = {"minimality": {"skipped": "control re-run of the unablated slice does not reproduce the claim"}, "size": None}  # fmt: skip
    m = {"raw": {"files": 10, "bytes": 1000}, "claims": {"a": {lvl: ok for lvl in "012"}, "b": {lvl: bad for lvl in "012"}}}  # fmt: skip
    write_json(tmp_path / "probe-x" / "evaluation" / "minimality.json", m)
    # Act
    md = table(tmp_path, ["probe-"])
    per = summarize(m)
    # Assert
    assert ("| **all** | L1 | 1 (1) | **3/4 = 0.75** |" in md, "control re-run of the unablated slice" in md,
            per["1"]["unnecessary"]) == (True, True, {"input": 1})  # fmt: skip


# ------------------------------------------------- end to end (real stack) --

_LOCK = (
    Path(__file__).resolve().parents[2] / "scripts" / "solver_image" / "image.lock.json"
)


def _image() -> Path | None:
    if not shutil.which("apptainer") or not _LOCK.is_file():
        return None
    img = Path(read_json(_LOCK)["image_path"])
    return img if img.is_file() else None


def _e2e_unavailable() -> str | None:
    from scripts._runner._layout import PG_SOCKET_DIR

    if _image() is None:
        return "apptainer or the solver image unavailable"
    if not Path(PG_SOCKET_DIR).exists():
        return f"private Postgres socket dir {PG_SOCKET_DIR} unavailable"
    return None


@pytest.mark.skipif(_e2e_unavailable() is not None, reason=str(_e2e_unavailable()))
def test_decoy_probe_end_to_end_recovers_the_constructed_minimal_answer(tmp_path: Path):
    # Arrange
    from scripts._batch_eval._probes import run_probe

    image = _image()
    # Act
    out = run_probe("minimal_decoy", image, tmp_path)
    m = read_json(tmp_path / "probe-minimal_decoy" / "evaluation" / "minimality.json")
    l1 = m["claims"]["probe_minimal_decoy_mean"]["1"]
    # Assert
    assert (out["judge"]["pass"], l1["minimality"]["fraction_necessary"], l1["minimality"]["exec_only"],
            l1["ratios"]["bytes_vs_raw"] < 1.0) == (True, 0.75, ["data/decoy.csv"], True), out["judge"]  # fmt: skip
