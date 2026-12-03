"""scripts._cost_eval (E5): synthetic projects, the no-Clew baseline, storage
classification, statistics, and small real projects through the real stack.

Nothing is mocked. The pure tests act on real files and real numbers; the
baseline tests execute the synthetic project's SciTeX form and its plain twin
under the test venv, and the ``noclew`` shim in a real interpreter; the stack
tests run a small synthetic project through every condition and through the
verify-cost harness in the solver image with private PostgreSQL databases.
Those are skipped only when the image or the private PostgreSQL socket is
absent on this host.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from scripts._cost_eval import _measure, _report, _synth
from scripts._cost_eval._overhead import schedule
from scripts._shared._subenv import child_env

SHIM = (
    Path(__file__).resolve().parents[2] / "scripts" / "_cost_eval" / "shim" / "noclew"
)


# ---------------------------------------------------------------- synthetic
def test_npy_bytes_reads_back_with_numpy(tmp_path: Path):
    # Arrange
    np = pytest.importorskip("numpy")
    vals = [0.0, 1.5, -2.25, 1e-300, 3.0]
    (tmp_path / "a.npy").write_bytes(_synth.npy_bytes(vals))
    # Act
    arr = np.load(tmp_path / "a.npy")  # stx-allow: STX-IO002
    # Assert
    assert (arr.dtype.str, arr.tolist()) == ("<f8", vals)


@pytest.mark.parametrize(
    "spec, err",
    [
        ("N10-K0-small", "1 <= K <= N"),
        ("N4-K5-small", "1 <= K <= N"),
        ("N10-K1-huge", "look like"),
    ],  # fmt: skip
)
def test_parse_rejects_impossible_specs(spec, err):
    # Arrange
    bad = spec
    # Act
    # Assert
    with pytest.raises(ValueError, match=err):
        _synth.parse(bad)


def test_steps_run_k_parts_then_the_total_and_plain_runs_the_twins():
    # Arrange
    spec = "N9-K3-small"
    # Act
    full = _synth.steps(spec, "full", claims=True)
    plain = _synth.steps(spec, "plain")
    # Assert
    assert ([s["argv"] for s in full], [s["argv"][0] for s in plain]) == (
        [["scripts/calc_part_sum.py", "--part", "0", "--nparts", "3"],
         ["scripts/calc_part_sum.py", "--part", "1", "--nparts", "3"],
         ["scripts/calc_part_sum.py", "--part", "2", "--nparts", "3"],
         ["scripts/calc_total.py"], ["scripts/register_claims.py"]],
        ["plain/calc_part_sum.py"] * 3 + ["plain/calc_total.py"])  # fmt: skip


def test_dataset_is_deterministic_and_linked_not_copied(tmp_path: Path):
    # Arrange
    a = _synth.make_dataset(tmp_path / "c1", 5, "small", seed=3)
    b = _synth.make_dataset(tmp_path / "c2", 5, "small", seed=3)
    _synth.stage_code(tmp_path / "proj")
    # Act
    n = _synth.link_data(a, tmp_path / "proj")
    # Assert
    same = all((a / f.name).read_bytes() == f.read_bytes() for f in b.glob("f_*.npy"))
    inode = os.stat(a / "f_00000.npy").st_ino == os.stat(tmp_path / "proj" / "data" / "f_00000.npy").st_ino  # fmt: skip
    tracked = subprocess.run(["git", "-C", str(tmp_path / "proj"), "ls-files"], capture_output=True, text=True, env=child_env()).stdout.split()  # fmt: skip
    assert (n, same, inode, any(t.startswith("data/") for t in tracked), "scripts/calc_part_sum.py" in tracked) == (
        5, True, True, False, True)  # fmt: skip


def _venv_env(tmp_path: Path, **extra) -> dict:
    """An explicit allowlist environment for a child interpreter."""
    return {"PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin", "HOME": str(tmp_path / "home"),
            "SCITEX_DIR": str(tmp_path / ".scitex"), "MPLBACKEND": "Agg", **extra}  # fmt: skip


def test_plain_twin_computes_what_the_scitex_form_computes(tmp_path: Path):
    """The baseline is only honest if it does the same work: run both forms of a
    real 6-file, 2-part project and compare every output number."""
    # Arrange
    pytest.importorskip("scitex_session")
    out = {}
    for form in ("scripts", "plain"):
        proj = tmp_path / form
        _synth.stage_code(proj)
        _synth.link_data(
            _synth.make_dataset(tmp_path / "cache", 6, "small", seed=1), proj
        )
        # Act
        for st in _synth.steps("N6-K2-small", "plain" if form == "plain" else "full"):
            subprocess.run([sys.executable, *st["argv"]], cwd=proj, env=_venv_env(tmp_path), check=True, capture_output=True, timeout=600)  # fmt: skip
        found = sorted((proj / "scripts").glob("calc_*_out/*.json"))
        out[form] = [json.loads(p.read_text()) for p in found]  # stx-allow: STX-IO006
    # Assert
    assert (len(out["scripts"]), out["scripts"]) == (3, out["plain"])


def test_noclew_shim_serves_an_inert_clew(tmp_path: Path):
    # Arrange
    code = ("import scitex_clew as c, scitex_clew._observers as o\n"
            "r = c.add_claim('p.tex', 'value', claim_value='1', source_file='x', claim_id='k')\n"
            "print(c.__version__, bool(r), list(c.list_claims()), bool(o.register_with_scitex_io()))\n")  # fmt: skip
    # Act
    p = subprocess.run([sys.executable, "-c", code], env=_venv_env(tmp_path, PYTHONPATH=str(SHIM)),
                       capture_output=True, text=True, timeout=120)  # fmt: skip
    # Assert
    assert (p.returncode, p.stdout.split()) == (
        0,
        ["0+e5-noclew-stub", "False", "[]", "False"],
    )


# ---------------------------------------------------------------- measuring
def test_written_files_are_classified_as_recording_or_outputs(tmp_path: Path):
    # Arrange
    w = tmp_path / "w"
    (w / "data").mkdir(parents=True)
    (w / "data" / "in.npy").write_bytes(b"x" * 10)
    before = _measure.snapshot(w)
    # Act
    rd = w / "scripts" / "a_out" / "FINISHED_SUCCESS" / "sid-main" / "logs"
    rd.mkdir(parents=True)
    (rd / "stdout.log").write_bytes(b"y" * 7)
    (w / "scripts" / "a_out" / "r.json").write_bytes(b"z" * 3)
    (w / ".scitex" / "clew").mkdir(parents=True)
    (w / ".scitex" / "clew" / "project-id").write_bytes(b"q" * 5)
    os.symlink("scripts/a_out/r.json", w / "r.json")
    got = _measure.written(before, _measure.snapshot(w), "workdir")
    # Assert
    assert got == {"rundir": {"files": 1, "bytes": 7}, "outputs": {"files": 2, "bytes": 3},
                   "clew_project": {"files": 1, "bytes": 5}}  # fmt: skip


def test_quartiles_and_ols_on_known_numbers():
    # Arrange
    xs = list(range(1, 9))
    # Act
    q = _report.quartiles([5.0, 1.0, 3.0, 2.0, 4.0])
    fit = _report.ols([[x, x * x % 7] for x in xs], [2 + 0.5 * x - 0.25 * (x * x % 7) for x in xs])  # fmt: skip
    # Assert
    assert (q, [round(b, 9) for b in fit["beta"]], round(fit["r2"], 9)) == ((2.0, 3.0, 4.0), [2.0, 0.5, -0.25], 1.0)  # fmt: skip


def test_schedule_is_seeded_warmups_first_and_complete():
    # Arrange
    recs = [
        {"key": "a", "conditions": ["plain", "full"]},
        {"key": "b", "conditions": ["full"]},
    ]
    # Act
    s1, s2 = schedule(recs, 3, seed=5), schedule(recs, 3, seed=5)
    # Assert
    timed = sorted((u["key"], u["cond"], u["rep"]) for u in s1 if u["rep"] >= 0)
    assert (s1 == s2, [u["rep"] for u in s1[:3]], len(timed), len(set(timed))) == (True, [-1, -1, -1], 9, 9)  # fmt: skip


def test_checks_flag_rc_parity_and_a_leaky_baseline():
    # Arrange: noclew rep 0 wrote only a claim (explicit call), rep 1 recorded a run
    def row(cond, rep, rc, by):
        return {"key": "k", "kind": "synth", "cond": cond, "rep": rep, "steps_rc": rc, "container_rc": 0,
                "db": {"rows": sum(by.values())}, "db_rows_by_table": by}  # fmt: skip

    rows = [row("full", 0, [0, 0], {"public.runs_rows": 9}), row("noclew", 0, [0, 0], {"public.claims_rows": 1, "public.runs_rows": 0}),
            row("noclew", 1, [0, 1], {"public.runs_rows": 4}), row("noclewstub", 0, [0, 0], {"public.claims_oplog": 1}),
            row("full", -1, [1], {})]  # fmt: skip
    # Act
    ck = _report.checks(rows)
    # Assert
    got = (ck["units"], len(ck["rc_parity_violations"]), ck["noclew_units_with_recording_rows"],
           ck["noclew_units_with_claim_rows"], ck["noclewstub_units_with_store_rows"])  # fmt: skip
    assert got == (4, 1, 1, 1, 1)


def test_extra_condition_runs_the_noclew_steps_and_never_excludes_a_workload():
    # Arrange
    from scripts._cost_eval._overhead import with_extra

    rec = {"key": "x", "conditions": ["noclew", "full"], "steps": {"noclew": [{"argv": ["a"]}], "full": [{"argv": ["a"]}]}}  # fmt: skip

    def row(cond, rc, wall):
        return {"key": "x", "kind": "run", "cond": cond, "rep": 0, "steps_rc": rc, "container_rc": 0,
                "wall_s": wall, "cpu_s": wall, "maxrss_kb": 1, "n_steps": 1, "files": {},
                "db": {"rows": 0, "bytes": 0}}  # fmt: skip

    rows = [
        row("full", [0], 11.0),
        row("noclew", [0], 10.0),
        row("noclewstub", [1], 9.0),
    ]
    # Act
    got = with_extra(rec, ("noclewstub",))
    md, xc = _report.overhead_tables(rows), _report.stub_crosscheck(rows)
    # Assert
    assert (got["conditions"], got["steps"]["noclewstub"], "| x †" in md, "DIFFERS" in xc, "+10.0 %" in xc) == (
        ["noclew", "full", "noclewstub"], [{"argv": ["a"]}], False, True, True)  # fmt: skip


def test_a_workload_whose_conditions_did_different_work_gets_no_ratio():
    # Arrange: in workload "x" the noclew run failed a step the full run passed
    def row(key, cond, rc, wall):
        return {"key": key, "kind": "run", "cond": cond, "rep": 0, "steps_rc": rc, "container_rc": 0,
                "wall_s": wall, "cpu_s": wall, "maxrss_kb": 1, "n_steps": 1, "files": {},
                "db": {"rows": 0, "bytes": 0}}  # fmt: skip

    rows = [row("x", "full", [0], 10.0), row("x", "noclew", [1], 2.0),
            row("y", "full", [0], 11.0), row("y", "noclew", [0], 10.0)]  # fmt: skip
    # Act
    md = _report.overhead_tables(rows)
    pool = _report.pooled(rows)
    # Assert
    line_x = next(ln for ln in md.splitlines() if ln.startswith("| x †"))
    assert ("excluded †" in line_x, "| run | 1 | 10.0 %" in pool) == (True, True)


# ---------------------------------------------------------------- real stack
def _image() -> Path | None:
    try:
        from scripts._runner._files import read_json
        from scripts._runner._layout import IMAGE_MANIFEST, PG_SOCKET_DIR

        img = Path(read_json(IMAGE_MANIFEST)["image_path"])
    except (OSError, KeyError, ValueError):
        return None
    ok = img.is_file() and Path(PG_SOCKET_DIR).is_dir() and shutil.which("apptainer")
    return img if ok else None


@pytest.mark.skipif(_image() is None, reason="solver image or private PostgreSQL absent on this host")  # fmt: skip
def test_real_overhead_units_under_every_condition(tmp_path: Path):
    """A 4-file, 2-part synthetic project, once per condition, in the image."""
    # Arrange
    from scripts._cost_eval._overhead import run

    # Act
    rows = [r for r in run(["synth:N4-K2-small"], _image(), tmp_path, repeats=1, seed=0, jobs=4) if r["rep"] == 0]  # fmt: skip
    # Assert
    by = {r["cond"]: r for r in rows}
    files = lambda c, k: (by[c]["files"].get(k) or {}).get("files", 0)
    got = {c: (by[c]["container_rc"], by[c]["steps_rc"], by[c]["db"]["rows"] > 0, files(c, "rundir") > 0, files(c, "outputs"))
           for c in by}  # fmt: skip
    assert got == {"plain": (0, [0, 0, 0], False, False, 3), "noclew": (0, [0, 0, 0], False, True, 3),
                   "noaudit": (0, [0, 0, 0], True, True, 3), "full": (0, [0, 0, 0], True, True, 3)}  # fmt: skip


@pytest.mark.skipif(_image() is None, reason="solver image or private PostgreSQL absent on this host")  # fmt: skip
def test_real_verify_cost_per_claim_follows_the_slice(tmp_path: Path):
    """Both claims of a 4-file, 2-part project verify (rc 0); the part claim's
    slice holds fewer runs and inputs than the total's."""
    # Arrange
    from scripts._cost_eval._verify import drop_bases, run

    # Act
    try:
        out = run(["synth:N4-K2-small"], _image(), tmp_path, repeats=1, seed=0, max_claims=3, jobs=1)[0]  # fmt: skip
    finally:
        drop_bases(tmp_path)
    # Assert
    c = {r["claim_id"]: r for r in out["claims"]}
    rcs = {
        k: sorted({t["rc"] for t in r["timings"] if t["cmd"] != "cli_floor"})
        for k, r in c.items()
    }
    s = {k: (r["slice1"]["runs"], r["slice1"]["files"] < c["total"]["slice1"]["files"] or k == "total") for k, r in c.items()}  # fmt: skip
    assert (out.get("excluded"), rcs, s) == (None, {"part_0000": [0], "total": [0]},
                                             {"part_0000": (1, True), "total": (3, True)})  # fmt: skip
