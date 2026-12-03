"""scripts._read_eval SAC side (E4): declared spec patches, reader spec
emission, and one real E3 project through the whole E4 pipeline
(materials -> design -> specs -> dry-run oracle/random readers -> scores).

Nothing is mocked. The stack test builds a real probe project in the solver
image with the private PostgreSQL (E3's own ``run_project``), re-plants its
copies and exports Clew's real output. It is skipped only when the image or
the private PostgreSQL socket is absent.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from scripts._read_eval import _design, _launch, _readers
from scripts._read_eval._question import (
    EVIDENCE_REPORT,
    QUESTION,
    REVIEW_FILE,
    REVIEW_TOOLS,
)
from scripts._runner._files import read_json, read_yaml, write_json
from scripts._sac_runner._spec import fill_patch, patch_spec, render_spec, write_spec


# ------------------------------------------------------------- spec patch
def test_spec_patch_sets_a_declared_field():
    # Arrange
    doc = {"metadata": {"labels": {"role": "solver"}}}
    # Act
    patched = patch_spec(doc, {"metadata.labels.role": "reader"})
    # Assert
    assert patched["metadata"]["labels"]["role"] == "reader"


def test_spec_patch_refuses_a_field_the_base_spec_lacks():
    # Arrange
    doc = {"metadata": {"labels": {"role": "solver"}}}
    # Act
    call = lambda: patch_spec(doc, {"metadata.labels.extra": "x"})
    # Assert
    with pytest.raises(KeyError):
        call()


def test_spec_patch_merge_adds_declared_keys_to_a_mapping():
    # Arrange
    doc = {"spec": {"env": {"A": "1"}}}
    # Act
    patched = patch_spec(doc, {"spec.env+": {"B": "2"}})
    # Assert
    assert patched["spec"]["env"] == {"A": "1", "B": "2"}


def test_spec_patch_merge_never_overwrites_a_base_key():
    # Arrange
    doc = {"spec": {"env": {"A": "1"}}}
    # Act
    call = lambda: patch_spec(doc, {"spec.env+": {"A": "2"}})
    # Assert
    with pytest.raises(KeyError):
        call()


def test_spec_patch_merge_appends_declared_entries_to_a_list():
    # Arrange
    doc = {"spec": {"binds": ["/a:/a:rw"]}}
    # Act
    patched = patch_spec(doc, {"spec.binds+": ["/a/x:/a/x:ro"]})
    # Assert
    assert patched["spec"]["binds"] == ["/a:/a:rw", "/a/x:/a/x:ro"]


def test_spec_patch_merge_never_repeats_a_list_entry():
    # Arrange
    doc = {"spec": {"binds": ["/a:/a:rw"]}}
    # Act
    call = lambda: patch_spec(doc, {"spec.binds+": ["/a:/a:rw"]})
    # Assert
    with pytest.raises(KeyError):
        call()


def test_fill_patch_fills_per_run_placeholders_in_values_only():
    # Arrange
    patch = {
        "spec.binds+": ["{{ WORKDIR }}/Q.md:{{ WORKDIR }}/Q.md:ro"],
        "a.b": {"cwd": "{{ WORKDIR }}", "n": 1},
    }
    # Act
    got = fill_patch(patch, {"WORKDIR": "/w"})
    # Assert
    assert got == {"spec.binds+": ["/w/Q.md:/w/Q.md:ro"], "a.b": {"cwd": "/w", "n": 1}}


def test_fill_patch_refuses_a_placeholder_it_cannot_fill():
    # Arrange
    patch = {"a": "{{ NOPE }}"}
    # Act
    call = lambda: fill_patch(patch, {"WORKDIR": "/w"})
    # Assert
    with pytest.raises(ValueError):
        call()


# ------------------------------------------------------------- SAC adapter
UNIT = {"unit_id": "u0123456789ab", "reader_id": "r00", "item_id": "i0123456789", "condition": "slice", "stratum": "x", "position": 0}  # fmt: skip


PACKETS = {"slice": ["QUESTION.md", "CLAIMS.json", REVIEW_FILE, EVIDENCE_REPORT],
           "raw": ["QUESTION.md", "CLAIMS.json", "project/a.py"]}  # fmt: skip


def _emit(tmp_path: Path, unit: dict):
    manifest = tmp_path / "image.lock.json"
    write_json(
        manifest, {"image_path": "/scratch/u/images/solver-x.sif", "image_sha256": "ab"}
    )
    pkt = tmp_path / "mat" / "items" / unit["item_id"] / unit["condition"]
    for rel in PACKETS[unit["condition"]]:
        (pkt / rel).parent.mkdir(parents=True, exist_ok=True)
        (pkt / rel).write_text("x\n")
    plan = _launch.emit(tmp_path / "mat", {"units": [unit]}, tmp_path / "specs", 900, manifest, Path("/scratch/u/reader-runs"))  # fmt: skip
    d = tmp_path / "specs" / unit["unit_id"]
    return plan, read_yaml(d / "spec.yaml"), read_json(d / "unit.json")


@pytest.fixture
def emitted(tmp_path):
    return _emit(tmp_path, UNIT)


RAW_UNIT = {**UNIT, "unit_id": "u0123456789cd", "condition": "raw"}


@pytest.mark.parametrize("unit", [UNIT, RAW_UNIT], ids=["slice", "raw"])
def test_reader_spec_differs_from_the_solver_spec_only_by_the_declared_patch(
    tmp_path, unit
):
    # Arrange
    _, spec, _ = _emit(tmp_path, unit)
    vals = _launch.unit_values(
        unit, "/scratch/u/images/solver-x.sif", 900, Path("/scratch/u/reader-runs")
    )
    solver = write_spec(tmp_path / "solver.yaml", render_spec(vals))
    pkt = tmp_path / "mat" / "items" / unit["item_id"] / unit["condition"]
    patch = fill_patch(_launch.reader_patch(unit["condition"], pkt), vals)
    # Act
    for dotted, value in patch.items():
        *path, last = dotted.rstrip("+").split(".")
        a, b = spec, solver
        for k in path:
            a, b = a[k], b[k]
        if dotted.endswith("+") and isinstance(value, list):  # appended entries only
            a[last] = [v for v in a[last] if v not in value]
        elif dotted.endswith("+"):  # a merge: only the declared keys are new
            for k in value:
                a[last].pop(k)
        else:
            a.pop(last), b.pop(last)
    # Assert
    assert spec == solver


def test_reader_packet_is_bound_read_only_entry_by_entry_after_the_repo_bind(emitted):
    # Arrange
    _, spec, unit = emitted
    wt = unit["stage"]["worktree"]
    # Act
    binds = spec["spec"]["apptainer"]["binds"]
    ro = [b for b in binds if b.endswith(":ro") and b.startswith(wt + "/")]
    # Assert
    assert (ro, binds.index(ro[0]) > binds.index(f"{unit['stage']['repo']}:{unit['stage']['repo']}:rw")) == (
        [f"{wt}/{n}:{wt}/{n}:ro" for n in sorted(["CLAIMS.json", "QUESTION.md", REVIEW_FILE, EVIDENCE_REPORT])], True)  # fmt: skip


def test_only_the_clew_condition_gets_the_review_tools_and_only_those(tmp_path):
    # Arrange
    _, slice_spec, unit = _emit(tmp_path / "s", UNIT)
    _, raw_spec, _ = _emit(tmp_path / "r", RAW_UNIT)
    # Act
    lp = slice_spec["spec"]["mcp_servers"]["live-paper"]
    # Assert
    assert lp["inherit_env"] is False
    assert "env" not in lp
    assert (sorted(slice_spec["spec"]["mcp_servers"]), lp["tools"], lp["cwd"], lp["alwaysLoad"],
            lp["command"], raw_spec["spec"]["mcp_servers"]) == (
        ["live-paper"], {"include": list(REVIEW_TOOLS), "resources": False, "prompts": False},
        unit["stage"]["worktree"], True, "/opt/venv-agent/bin/scitex-live-paper", {})  # fmt: skip


def test_a_unit_without_its_packet_is_refused(tmp_path):
    # Arrange
    missing = tmp_path / "no" / "slice"
    # Act
    call = lambda: _launch.reader_patch("slice", missing)
    # Assert
    with pytest.raises(FileNotFoundError):
        call()


def test_reader_clew_cannot_write_a_project_id_into_the_packet(emitted):
    # Arrange
    _, spec, _ = emitted
    # Act
    env = spec["spec"]["apptainer"]["env"]
    # Assert
    assert env.get("SCITEX_CLEW_PROJECT") == "review"


def test_reader_spec_keeps_the_solver_jail_capsule_scope_and_an_empty_private_store(
    emitted,
):
    # Arrange
    _, spec, unit = emitted
    # Act
    got = (spec["metadata"]["labels"]["groups"], spec["metadata"]["labels"]["role"], spec["spec"]["secret_scope"],
           spec["spec"]["apptainer"]["env"]["SCITEX_STORE_DSN"], unit["store"]["db"])  # fmt: skip
    # Assert
    assert got == (["solver"], "reader", "capsule", f"postgresql://:55999/rd_{UNIT['unit_id']}?host=/run/stxpg&user=rd_{UNIT['unit_id']}",
                   f"rd_{UNIT['unit_id']}")  # fmt: skip


def test_reader_prompt_is_the_question_plus_the_finish_protocol_and_names_no_condition(
    emitted,
):
    # Arrange
    _, spec, unit = emitted
    # Act
    prompt = spec["spec"]["startup_prompts"][0]
    # Assert
    assert (prompt == _launch.prompt(), QUESTION.strip() in prompt, "slice" in unit["agent_name"] or "raw" in unit["agent_name"]) == (True, True, False)  # fmt: skip


def test_launch_plan_reports_qualified_review_tools(emitted):
    # Arrange
    plan, _, unit = emitted
    # Act
    review = next(r for r in plan["requirements"] if r["id"] == "review_tools")
    # Assert
    observed = (plan["launched"], unit["launched"], review["blocking"],
                unit["requires"], plan["sac_version_spec_format"])
    assert observed == (False, False, False, [], "0.42.0")


def test_a_blocking_requirement_holds_back_only_its_condition(monkeypatch):
    # Arrange
    review_block = {"id": "review_tools", "blocking": True, "condition": "slice"}
    monkeypatch.setattr(_launch, "SAC_REQUIREMENTS", (review_block,))
    conds = ("slice", "raw")
    # Act
    got = [_launch.blocking_for(c) for c in conds]
    # Assert
    assert got == [["review_tools"], []]


def test_launch_refuses_a_blocked_unit_before_staging_anything(tmp_path, monkeypatch):
    # Arrange
    review_block = {"id": "review_tools", "blocking": True, "condition": "slice"}
    monkeypatch.setattr(_launch, "SAC_REQUIREMENTS", (review_block,))
    design = {"units": [UNIT]}
    # Act
    rows = _launch.launch(
        tmp_path / "mat", design, [UNIT["unit_id"]], tmp_path / "runs"
    )
    # Assert
    assert (
        rows[0]["error"].startswith("BLOCKED"),
        (tmp_path / "runs" / UNIT["unit_id"]).exists(),
    ) == (True, False)


# ---------------------------------------------------------------- real stack
def _image() -> Path | None:
    try:
        from scripts._runner._layout import IMAGE_MANIFEST, PG_SOCKET_DIR

        img = Path(read_json(IMAGE_MANIFEST)["image_path"])
    except (OSError, KeyError, ValueError):
        return None
    ok = img.is_file() and Path(PG_SOCKET_DIR).is_dir() and shutil.which("apptainer")
    return img if ok else None


@pytest.mark.skipif(
    _image() is None, reason="solver image or private PostgreSQL absent on this host"
)
def test_real_e3_project_through_the_e4_pipeline(tmp_path: Path):
    """probe ``external_input`` planted by E3 (every applicable class + both
    controls), then E4: items re-made and re-planted from the E3 base,
    Clew's real output exported, two packets per item, a 2-reader
    crossover, SAC specs (not launched), and the oracle / random dry runs."""
    # Arrange
    from scripts._fault_eval._build import drop_base
    from scripts._fault_eval._run import run_project
    from scripts._read_eval.__main__ import calibrate, keys, materials, score_outcomes

    e3, mat = tmp_path / "e3", tmp_path / "e4"
    # Act
    try:
        run_project(
            "probe:external_input",
            _image(),
            e3,
            seed=0,
            per_class=1,
            n_controls=1,
            jobs=4,
        )
        doc = materials(
            e3,
            mat,
            seed=0,
            per_class=1,
            n_controls=2,
            image=None,
            jobs=4,
            keep_work=False,
        )
    finally:
        drop_base(e3, "probe_external_input")
    units = _design.assign(doc["items"], 2, seed=0)
    write_json(mat / "design.json", {"seed": 0, "units": units})
    plan = _launch.emit(mat, {"units": units}, mat / "sac_specs")
    ks = keys(mat)
    an = {}
    for reader in _readers.READERS:
        outs = [_readers.run_unit(reader, u, ks[u["item_id"]], mat / "dry" / reader / u["unit_id"], 0) for u in units]  # fmt: skip
        an[reader] = score_outcomes(mat, outs, 0, mat / "dry" / reader)
    cal = calibrate(mat, 5)
    # Assert
    some = ks[doc["items"][0]["item_id"]]
    pkt = mat / "items" / some["item_id"]
    o = an["oracle"]["summary"]
    assert (doc["n_built"], doc["failed"], doc["not_reproducing_e3"], doc["leaks"],
            (pkt / "slice" / EVIDENCE_REPORT).is_file() and (pkt / "slice" / REVIEW_FILE).is_file(), (pkt / "raw" / "project").is_dir(),
            (pkt / "raw" / "project" / ".git").exists(), (pkt / "slice" / "project").exists(),
            (pkt / "slice" / "QUESTION.md").read_text() == (pkt / "raw" / "QUESTION.md").read_text(),
            [o[c]["localised"]["rate"] for c in ("slice", "raw")], [o[c]["false_alarm"]["rate"] for c in ("slice", "raw")],
            plan["launched"], len(list((mat / "sac_specs").glob("u*/spec.yaml"))),
            list((mat / "work").glob("*/workdir")), all(0 <= v <= 1 for v in cal["type1_rate"].values())) == (
        9, [], [], {}, True, True, False, False, True, [1.0, 1.0], [0.0, 0.0], False, len(units), [], True)  # fmt: skip
