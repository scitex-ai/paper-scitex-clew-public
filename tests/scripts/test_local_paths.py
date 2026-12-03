"""Rule 11 (docs/ENFORCEMENT.md): tracked compile outputs name no build-host path."""

from __future__ import annotations

import pytest

from scripts._enforce import _local_paths
from scripts._enforce._common import read_levels


@pytest.mark.parametrize(
    "line",
    [
        r"\@namedef{clew@link@x}{/home/someone/proj/paper/.worktrees/agent-a1/data/s.json}",
        r"\includegraphics[width=0.9\textwidth]{/home/some\_one/proj/p/01_manuscript/f.jpg}",
        "% File: /scratch/someone/runs/x.tex",
        "%DIF DEL /tmp/tmp.2QGwpDfMY8.tex   Sat Apr 18 18:03:47 2026",
        "%DIF DEL /Users/someone/Library/Caches/tmp.tex",
        r"\input{/run/user/1000/stxpg/x.tex}",
        "data at .worktrees/agent-a1/data/s.json",
    ],
)
def test_build_host_path_is_a_finding(line):
    # Arrange
    text = f"prefix\n{line}\n"
    # Act
    findings = _local_paths.scan("x.tex", text)
    # Assert
    assert [f.line for f in findings] == [2]


@pytest.mark.parametrize(
    "line",
    [
        r"\@namedef{clew@link@x}{data/paper\_e1/summary.json}",
        r"\includegraphics{./01_manuscript/contents/figures/f.jpg}",
        "% File: ./01_manuscript/contents/tables/compiled/FINAL.tex",
        "%DIF DEL abc1234:01_manuscript/manuscript.tex   Sat Apr 18 2026",
        r"\url{https://example.org/home/page}",
        "see data/tmp/notes and scripts/home/",
        # latexdiff quoting the previous version's (removed) text
        r"%DIF < \@namedef{clew@link@x}{/home/someone/p/.worktrees/a/s.json}",
        r"  \DIFdelbeginFL %DIFDELCMD < \includegraphics{/home/someone/p/f.jpg}",
    ],
)
def test_project_relative_path_or_url_is_not_a_finding(line):
    # Arrange
    text = f"{line}\n"
    # Act
    findings = _local_paths.scan("x.tex", text)
    # Assert
    assert findings == []


def test_tracked_compile_outputs_name_no_build_host_path():
    # Arrange: the real checkout (what `make check-local-paths` scans).
    # Act
    findings = _local_paths.check()
    # Assert
    assert [f"{f.path}:{f.line}" for f in findings] == []


def test_local_paths_rule_is_an_error():
    # Arrange
    levels = read_levels()
    # Act
    level = levels.get(_local_paths.RULE)
    # Assert
    assert level == "error"
