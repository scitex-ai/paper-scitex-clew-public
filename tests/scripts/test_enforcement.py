"""The repository's enforcement rules (docs/ENFORCEMENT.md) do what they claim.

Nothing here opens a database, compiles the paper, or reads held-out data:
the held-out evidence path is checked by its claims.json path string only.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
import scitex_io

from scripts._enforce import (
    _build,
    _drift,
    _evidence,
    _hook,
    _lint,
    _numbers,
    _paper_python,
    _store_cov,
)
from scripts._enforce._common import read_levels
from scripts._enforce._heldout import is_heldout
from scripts._shared._subenv import child_env

REPO = Path(__file__).resolve().parents[2]
FLEET_DSN = "postgresql://u@fleet-store-host:55432/scitex"
PRIVATE_DSN = "postgresql://ywatanabe__cli@/paper_scitex_clew?host=/run/user/1000/stxpg&port=55999"
HELDOUT_EVIDENCE = "data/cohort_b_bixbench/bix-06/summary.json"
MAKE_STORE_TARGETS = sorted(_store_cov.STORE_TARGETS - {"e4-materials", "e4-dryrun"})


def _make(target, dsn):
    return subprocess.run(
        ["make", "--no-print-directory", "-C", str(REPO), target],
        check=False, env=child_env(extra={"SCITEX_STORE_DSN": dsn, "PAPER_PYTHON": sys.executable}),
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip


def _bash(command):
    return {"tool_name": "Bash", "tool_input": {"command": command}}


# ---- incident 3: store guard coverage ------------------------------------


def test_every_make_target_is_classified_for_store_access():
    # Arrange
    classified = set(_store_cov.STORE_TARGETS) | set(_store_cov.STORE_FREE_TARGETS)
    # Act
    unclassified = sorted(set(_store_cov.make_targets()) - classified)
    # Assert
    assert unclassified == [], (
        f"classify in scripts/_enforce/_store_cov.py: {unclassified}"
    )


def test_store_and_store_free_target_lists_are_disjoint():
    # Arrange
    store = set(_store_cov.STORE_TARGETS)
    # Act
    both = store & set(_store_cov.STORE_FREE_TARGETS)
    # Assert
    assert both == set()


@pytest.mark.parametrize("target", sorted(_store_cov.STORE_TARGETS))
def test_store_target_runs_the_guard_as_its_first_recipe_line(target):
    # Arrange
    recipes = _store_cov.make_targets()
    # Act
    first = recipes[target][0] if recipes.get(target) else None
    # Assert
    assert first == _store_cov.GUARD_LINE, f"{target}: first recipe line is {first!r}"


@pytest.mark.parametrize("target", MAKE_STORE_TARGETS)
def test_store_target_refuses_the_fleet_store_before_running(target):
    # Arrange
    dsn = FLEET_DSN
    # Act
    proc = _make(target, dsn)
    # Assert
    assert proc.returncode != 0 and "REFUSED" in proc.stderr, (
        proc.stdout[-1_500:],
        proc.stderr[-1_500:],
    )


def test_register_claims_script_refuses_an_unset_store_dsn():
    # Arrange
    env = child_env()
    env.pop("SCITEX_STORE_DSN", None)
    # Act
    proc = subprocess.run(
        ["python3", str(REPO / "scripts" / "register_claims.py")],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    # Assert
    assert proc.returncode != 0 and "REFUSED" in proc.stderr, proc.stderr[-1_500:]


def test_store_entrypoint_exemptions_all_carry_a_reason():
    # Arrange
    reasons = list(_store_cov.ENTRYPOINT_EXEMPT.values()) + [
        r for _, r in _store_cov.CONTAINER_SIDE
    ]
    # Act
    empty = [r for r in reasons if not r.strip()]
    # Assert
    assert empty == []


# ---- incident 3 / 5: Claude Code PreToolUse hooks ------------------------


@pytest.mark.parametrize(
    "event",
    [
        {
            "tool_name": "Read",
            "tool_input": {"file_path": f"{REPO}/{HELDOUT_EVIDENCE}"},
        },
        {
            "tool_name": "Grep",
            "tool_input": {"pattern": "x", "path": "data/cohort_c_biomysterybench"},
        },
        {"tool_name": "Glob", "tool_input": {"pattern": "runs/cohort_b/**/*.json"}},
        _bash("cat scripts/cohorts/b_bixbench/capsules.txt"),
        _bash("ls ~/.scitex/oracles/cohort_c_biomysterybench/"),
    ],
    ids=["read", "grep", "glob", "bash_cat", "bash_oracles"],
)
def test_heldout_hook_blocks_access_to_heldout_material(event):
    # Arrange
    environ = {}
    # Act
    message = _hook.decide_heldout(event, environ)
    # Assert
    assert message and "held-out" in message


@pytest.mark.parametrize(
    "event",
    [
        {"tool_name": "Read", "tool_input": {"file_path": f"{REPO}/README.md"}},
        _bash("ls data/exp_package_stats runs/cohort_a"),
        {
            "tool_name": "Grep",
            "tool_input": {"pattern": "cohort", "path": "docs/COHORT_LAYOUT.md"},
        },
    ],
    ids=["readme", "cohort_a", "layout_doc"],
)
def test_heldout_hook_allows_development_material(event):
    # Arrange
    environ = {}
    # Act
    message = _hook.decide_heldout(event, environ)
    # Assert
    assert message is None


def test_heldout_hook_operator_unlock_allows_access():
    # Arrange
    environ = {"PAPER_HELDOUT_UNLOCK": "post-freeze evaluation"}
    # Act
    message = _hook.decide_heldout(_bash("cat data/cohort_b_bixbench/x"), environ)
    # Assert
    assert message is None


@pytest.mark.parametrize(
    "command,environ",
    [
        ("clew verify", {}),
        ("cd /x && clew claim list", {"SCITEX_STORE_DSN": FLEET_DSN}),
        ("python3 scripts/register_claims.py", {}),
        (
            "SCITEX_STORE_DSN='postgresql://u@localhost:55432/s' bash paper/compile.sh -m",
            {},
        ),
        ("scitex-writer compile-manuscript", {}),
    ],
    ids=[
        "clew_unset",
        "clew_fleet_env",
        "register_unset",
        "compile_inline_fleet",
        "writer_compile",
    ],
)
def test_store_hook_blocks_store_commands_on_a_non_private_dsn(command, environ):
    # Arrange
    event = _bash(command)
    # Act
    message = _hook.decide_store(event, environ)
    # Assert
    assert message and "fleet store" in message


@pytest.mark.parametrize(
    "command,environ",
    [
        (f"SCITEX_STORE_DSN='{PRIVATE_DSN}' clew verify", {}),
        ("clew verify", {"SCITEX_STORE_DSN": PRIVATE_DSN}),
        ("clew --help", {}),
        ('git commit -m "run clew verify before compile"', {}),
        ("make compile", {}),
    ],
    ids=["inline_private", "env_private", "help", "commit_message", "make_target"],
)
def test_store_hook_allows_private_or_non_store_commands(command, environ):
    # Arrange
    event = _bash(command)
    # Act
    message = _hook.decide_store(event, environ)
    # Assert
    assert message is None


def test_hook_wrapper_blocks_with_exit_code_two():
    # Arrange
    event = '{"tool_name": "Bash", "tool_input": {"command": "head data/cohort_b_bixbench/a.json"}}'
    # Act
    proc = subprocess.run(
        [str(REPO / ".claude" / "hooks" / "paper" / "pretool_guard.sh"), "heldout"],
        input=event, env=child_env(), capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    # Assert
    assert proc.returncode == 2 and "held-out" in proc.stderr, proc.stderr


def test_project_settings_register_both_pretool_guards():
    # Arrange
    settings = scitex_io.load(str(REPO / ".claude" / "settings.json"))
    # Act
    commands = [
        h["command"] for m in settings["hooks"]["PreToolUse"] for h in m["hooks"]
    ]
    # Assert
    assert sorted(c.rsplit(" ", 1)[-1] for c in commands) == ["heldout", "store"]


# ---- incident 1: numbers in prose ----------------------------------------


def test_number_scan_flags_only_literals_outside_allowed_contexts():
    # Arrange
    text = "\n".join([
        r"\documentclass{article}",
        r"\begin{document}",
        r"We ran \vclaim{n_trials} trials in 18\,s (Fig.~\ref{fig:1}, \cite{a2019}).",
        r"SHA-256 hashes, E2 and v2.44; width \includegraphics[width=0.5\textwidth]{f1.png}",
        r"\begin{equation} x = 3 \end{equation}",
        r"% 99 is a comment",
        r"\end{document}",
    ])  # fmt: skip
    # Act
    found = [f.message.split("'")[1] for f in _numbers.scan_text(text, "x.tex")]
    # Assert
    assert found == ["18"]


def test_number_scan_attributes_findings_and_skips_front_matter():
    # Arrange
    text = "\n".join([
        r"% File: ./01_manuscript/contents/authors.tex",
        r"% ====",
        r"\begin{document}",
        r"Postcode 3010.",
        r"% File: ./01_manuscript/contents/results.tex",
        r"% ====",
        r"Overhead was 35 percent.",
        r"\end{document}",
    ])  # fmt: skip
    # Act
    found = [(f.path, f.line) for f in _numbers.scan_text(text, "x.tex")]
    # Assert
    assert found == [(".scitex/writer/01_manuscript/contents/results.tex", 1)]


# ---- incident 4: evidence provenance -------------------------------------


def test_evidence_report_lists_heldout_evidence_first_without_opening_it(tmp_path):
    # Arrange: a corpus citing held-out evidence and an unproduced file. The
    # paper's own corpus no longer cites held-out evidence (the bix-06 claims
    # were retired 2026-11-25), so the rule is exercised on a fixture.
    expected = HELDOUT_EVIDENCE
    corpus = tmp_path / "claims.json"
    corpus.write_text(
        '{"claims": {'
        '"a": {"output_file": "data/zz_unproduced/summary.json"},'
        f'"b": {{"output_file": "{HELDOUT_EVIDENCE}"}}'
        "}}"
    )
    # Act
    findings = _evidence.check(corpus)
    # Assert
    assert findings[0].path == expected and "HELD-OUT" in findings[0].message


def test_evidence_allowlist_rejects_an_entry_without_a_reason(tmp_path):
    # Arrange
    allow = tmp_path / "allow.yaml"
    allow.write_text("data/x/summary.json:\n")
    # Act
    try:
        _evidence.read_allowlist(allow)
        error = None
    except ValueError as exc:
        error = exc
    # Assert
    assert isinstance(error, ValueError)


def test_heldout_matcher_flags_the_cohort_b_evidence_path():
    # Arrange
    path = HELDOUT_EVIDENCE
    # Act
    flagged = is_heldout(path)
    # Assert
    assert flagged


# ---- incident 6: build mutation ------------------------------------------


@pytest.mark.parametrize(
    "rel,generated",
    [
        (".scitex/writer/00_shared/claims.json", False),
        (".scitex/writer/01_manuscript/contents/results.tex", False),
        (".scitex/writer/01_manuscript/manuscript.tex", True),
        (".scitex/writer/01_manuscript/contents/wordcounts/abstract_count.txt", True),
    ],
    ids=["claims_json", "content_tex", "compiled_tex", "wordcount"],
)
def test_build_mutation_classifies_generated_versus_source_files(rel, generated):
    # Arrange
    expected = generated
    # Act
    actual = _build.is_generated(rel)
    # Assert
    assert actual == expected


def test_build_snapshot_compare_reports_nothing_without_a_build():
    # Arrange
    before = _build.snapshot()
    # Act
    findings = _build.compare(before)
    # Assert
    assert findings == []


def test_build_deletion_reports_a_tracked_file_absent_after_the_snapshot():
    # Arrange
    rel = "a/tracked/output/that/is/gone.pdf"
    before = {**_build.snapshot(), rel: "deadbeef"}
    # Act
    findings = _build.deletions(before)
    # Assert
    assert [f.path for f in findings] == [rel]


def test_build_deletion_reports_nothing_without_a_build():
    # Arrange
    before = _build.snapshot()
    # Act
    findings = _build.deletions(before)
    # Assert
    assert findings == []


def test_no_tracked_file_is_missing_from_the_checkout():
    # Arrange
    rule = _build.DELETION_RULE
    # Act
    findings = _build.missing_tracked()
    # Assert
    assert findings == [], rule


# ---- incident 13: the pinned paper interpreter ------------------------------


@pytest.mark.parametrize(
    "installed, ok",
    [("2.47.1", True), ("2.45.3", False), ("2.48.0", False)],
    ids=["pinned", "older", "newer"],
)
def test_paper_python_accepts_only_the_pinned_writer(installed, ok):
    # Arrange
    pinned = "2.47.1"
    # Act
    findings = _paper_python.check(installed=installed, pinned=pinned)
    # Assert
    assert (findings == []) is ok


def test_paper_python_names_an_older_writer_as_below_the_floor():
    # Arrange
    installed, pinned = "2.45.3", "2.47.1"
    # Act
    (finding,) = _paper_python.check(installed=installed, pinned=pinned)
    # Assert
    assert "OLDER than the pin" in finding.message


def test_paper_python_reads_the_pin_from_requirements_dev_in():
    # Arrange
    expected = _drift.versions()["requirements-dev.in pin"]
    # Act
    pinned = _paper_python.pinned_writer()
    # Assert
    assert pinned == expected


def test_this_test_interpreter_carries_the_pinned_writer():
    # Arrange
    pinned = _paper_python.pinned_writer()
    # Act
    findings = _paper_python.check(pinned=pinned)
    # Assert
    assert findings == []


def test_makefile_runs_no_bare_python3_recipe():
    # Arrange
    recipes = _store_cov.make_targets()
    # Act
    bare = sorted(
        t
        for t, lines in recipes.items()
        if t != "env-bootstrap"
        and any(re.search(r"(^|[\s;&(])python3\s", ln) for ln in lines)
    )
    # Assert
    assert bare == []


# ---- incident 7: engine drift --------------------------------------------


def test_vendored_engine_matches_the_pinned_scitex_writer():
    # Arrange
    sources = _drift.versions()
    # Act
    findings = _drift.check()
    # Assert
    assert findings == [], sources


# ---- lint ratchet and levels ---------------------------------------------


def test_lint_ratchet_flags_only_counts_above_the_baseline():
    # Arrange
    old = {"a.py::STX-S001": 2, "b.py::STX-IO006": 1}
    new = {"a.py::STX-S001": 1, "b.py::STX-IO006": 2, "c.py::STX-S002": 1}
    # Act
    rows = _lint.increases(new, old)
    # Assert
    assert rows == [("b.py::STX-IO006", 1, 2), ("c.py::STX-S002", 0, 1)]


def test_lint_baseline_total_equals_the_sum_of_its_counts():
    # Arrange
    data = scitex_io.load(str(_lint.BASELINE))
    # Act
    total = sum(data["counts"].values())
    # Assert
    assert total == data["total"]


def test_every_report_rule_has_a_valid_level():
    # Arrange
    rules = {"numbers_in_prose", "evidence_provenance", "heldout_references", "build_mutation",
             "pdf_placeholders", "store_entrypoints", "engine_drift", "docs_links"}  # fmt: skip
    # Act
    missing = rules - set(read_levels())
    # Assert
    assert missing == set()


# ---- incident 9: docs-only PRs still get checks --------------------------


def test_pr_workflows_have_no_path_filters_that_skip_checks():
    # Arrange
    workflows = sorted((REPO / ".github" / "workflows").glob("*.yml"))
    # Act
    filtered = [
        w.name
        for w in workflows
        if "paths-ignore" in w.read_text() or "\n    paths:" in w.read_text()
    ]
    # Assert
    assert filtered == []
