"""`make self-proof`'s receipt judges drift and Box 1 the way the paper states them.

The comparisons are pure functions over the committed and regenerated files;
the receipt is built from a run directory laid out as scripts/make/self-proof.sh
writes it. Nothing here clones, starts a cluster, or opens a store.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import scitex_io

from scripts._self_proof import _compare, _receipt

REPO = Path(__file__).resolve().parents[2]
LINE = (
    r"\@namedef{v@claim@e1ninspectedmisses@nature}{\expandafter\ifx\csname "
    r"v@claim@e1ninspectedmisses@anchored\endcsname\relax\global\@namedef"
    r"{v@claim@e1ninspectedmisses@anchored}{}\hypertarget{vclaim-e1ninspectedmisses}{7}\else 7\fi}"
)
META = dict(repo="r", ref="develop", work="/scratch/x", store="throwaway")
STEPS = ("clone", "store", "paper-evidence", "verify-paper", "compile", "box1-slice",
         "box1-slice-compare", "box1-tamper", "box1-restore", "box1-bundle-verify", "cleanup")  # fmt: skip
BOX_TEXT = dict(
    claim_id="e3_reached_correct",
    slice_rc=0,
    slice_text=(
        "slice level=1 runs=1 files=33 nodes=34 edges=33\n"
        "  run X  script: scripts/paper/summarise_e3_claims.py\n"
        "    -> data/paper_e3_faults/e3_claim_states.csv\n"
        "  dropped outputs of X: 1\n"
        "  REQUIRED BUT NOT BUNDLED: 2 external input(s)\n"
    ),
    compare_rc=0,
    compare_text="".join(
        f"level {n}: runs=1 files=33 nodes=34 edges=33\n" for n in (0, 1, 2)
    ),
    bundle_rc=0,
    bundle_text="OK",
)


def _claims(**values: str) -> dict:
    return {
        "version": "2.0",
        "claims": {k: {"type": "value", "value": v} for k, v in values.items()},
    }


def _verify(outcome: str) -> dict:
    return {
        "exit_code": 0,
        "claims": [{"claim_id": "e3_reached_correct", "outcome": outcome}],
    }


def _save(obj, path: Path) -> None:
    scitex_io.save(obj, str(path), verbose=False)


def _run_dir(tmp: Path, *, regenerated_value: str) -> Path:
    run = tmp / "run"
    (run / "logs").mkdir(parents=True)
    (run / "steps.jsonl").write_text(
        "".join(f'{{"step": "{s}", "rc": 0, "seconds": 1}}\n' for s in STEPS)
    )
    (run / "sha").write_text("abc123\n")
    (run / "total_seconds").write_text("42\n")
    _save(_claims(e3_reached_correct="476/476"), run / "committed_claims.json")
    _save(
        _claims(e3_reached_correct=regenerated_value), run / "regenerated_claims.json"
    )
    (run / "committed_claims_rendered.tex").write_text(LINE + "\n")
    (run / "compiled_claims_rendered.tex").write_text(LINE + "\n")
    _save(_verify("OK"), run / "verify-paper.json")
    _save(_verify("HASH_MISMATCH"), run / "box1_tampered.json")
    _save(_verify("OK"), run / "box1_restored.json")
    (run / "logs/box1-slice.log").write_text(BOX_TEXT["slice_text"])
    (run / "logs/box1-slice-compare.log").write_text(BOX_TEXT["compare_text"])
    (run / "logs/box1-bundle-verify.log").write_text("OK")
    (run / "tracked_changes.txt").write_text(" M config/claims.json\n")
    for pdf in ("manuscript.pdf", "supplementary.pdf"):
        (run / pdf).write_bytes(b"%PDF-1.5\n")
    return run


def test_claim_drift_ignores_a_new_session_id():
    # Arrange
    committed = _claims(x="7", y="51/51")
    regenerated = copy.deepcopy(committed)
    regenerated["claims"]["x"]["session_id"] = "new-session"
    # Act
    drift = _compare.claim_drift(committed, regenerated)
    # Assert
    assert drift == []


def test_claim_drift_names_changed_missing_and_added_claims():
    # Arrange
    committed, regenerated = _claims(x="7", y="2"), _claims(x="8", z="1")
    # Act
    drift = _compare.claim_drift(committed, regenerated)
    # Assert
    assert {d["claim_id"]: d["kind"] for d in drift} == {
        "x": "value",
        "y": "missing",
        "z": "added",
    }


def test_rendered_claim_count_matches_the_committed_claims():
    # Arrange
    tex = (REPO / ".scitex/writer/00_shared/claims_rendered.tex").read_text()
    committed = scitex_io.load(str(REPO / "config/claims.json"), verbose=False)[
        "claims"
    ]
    # Act
    n = _compare.rendered_claim_count(tex)
    # Assert
    assert n == len(committed)


def test_rendered_values_keep_the_printed_value():
    # Arrange
    line = LINE
    # Act
    values = _compare.rendered_values(line)
    # Assert
    assert values["e1ninspectedmisses@nature"].endswith(r"{7}\else 7\fi")


@pytest.mark.parametrize(
    ("compiled", "keys"),
    [(LINE, []), (LINE.replace("7", "8"), ["e1ninspectedmisses@nature"])],
)
def test_rendered_drift_flags_only_a_changed_value(compiled, keys):
    # Arrange
    committed = LINE
    # Act
    drift = _compare.rendered_drift(committed, compiled)
    # Assert
    assert [d["key"] for d in drift] == keys


def test_tracked_changes_treat_a_changed_data_file_as_drift():
    # Arrange
    porcelain = " M config/claims.json\n M .scitex/writer/01_manuscript/manuscript.tex\n M data/paper_e3_faults/summary.json\n M .scitex/clew/evidence-bundle.json\n"
    # Act
    out = _compare.tracked_changes(porcelain)
    # Assert
    assert out == {
        "regenerated": [
            ".scitex/clew/evidence-bundle.json",
            ".scitex/writer/01_manuscript/manuscript.tex",
            "config/claims.json",
        ],
        "new_run_ids": [],
        "drift": ["data/paper_e3_faults/summary.json"],
    }


@pytest.mark.parametrize(
    ("tampered", "restored", "expected"),
    [
        ("HASH_MISMATCH", "OK", [True] * 5),
        ("OK", "OK", [True, True, False, True, True]),
        ("HASH_MISMATCH", "HASH_MISMATCH", [True, True, True, False, True]),
    ],
)
def test_box1_requires_hash_mismatch_after_tamper_and_ok_after_restore(
    tampered, restored, expected
):
    # Arrange
    kw = dict(BOX_TEXT, tampered=_verify(tampered), restored=_verify(restored))
    # Act
    rows = _compare.box1(**kw)
    # Assert
    assert [r["ok"] for r in rows] == expected


def test_receipt_passes_a_clean_run(tmp_path):
    # Arrange
    run = _run_dir(tmp_path, regenerated_value="476/476")
    # Act
    receipt = _receipt.build(run, **META)
    # Assert
    assert (receipt["verdict"], receipt["failures"]) == ("PASS", [])


def test_receipt_summary_states_claims_rederived(tmp_path):
    # Arrange
    receipt = _receipt.build(_run_dir(tmp_path, regenerated_value="476/476"), **META)
    # Act
    text = _receipt.render(receipt)
    # Assert
    assert "self-proof: 1/1 claims re-derived from a fresh checkout on" in text


def test_receipt_hashes_both_pdfs(tmp_path):
    # Arrange
    run = _run_dir(tmp_path, regenerated_value="476/476")
    # Act
    receipt = _receipt.build(run, **META)
    # Assert
    assert [len(p["sha256"]) for p in receipt["pdfs"]] == [64, 64]


def test_receipt_fails_on_value_drift(tmp_path):
    # Arrange
    run = _run_dir(tmp_path, regenerated_value="475/476")
    # Act
    receipt = _receipt.build(run, **META)
    # Assert
    assert "claim values drifted" in receipt["failures"]


RUN_ID_DIFF = (
    "diff " + "--git a/data/x/slice.json b/data/x/slice.json\n"
    "--- a/data/x/slice.json\n"
    "+++ b/data/x/slice.json\n"
    "@@ -1 +1 @@\n"
    '-    "2026Y-11M-26D-19h00m37s_IrfT"\n'
    '+    "2026Y-11M-26D-23h46m25s_Osqs"\n'
)


def test_an_output_changed_only_by_its_run_id_is_not_drift():
    # Arrange
    porcelain = " M data/x/slice.json\n"
    # Act
    out = _compare.tracked_changes(porcelain, RUN_ID_DIFF)
    # Assert
    assert (out["new_run_ids"], out["drift"]) == (["data/x/slice.json"], [])


def test_an_output_with_a_changed_value_is_drift():
    # Arrange
    diff = RUN_ID_DIFF + '-  "files": 33\n+  "files": 34\n'
    # Act
    out = _compare.tracked_changes(" M data/x/slice.json\n", diff)
    # Assert
    assert out["drift"] == ["data/x/slice.json"]
