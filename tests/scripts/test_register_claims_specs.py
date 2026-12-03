"""Guard the manuscript claim declarations against the chain breaks S2 found.

S2 (docs/dev-runs/2026-11-25-s2-claim-coverage.md) measured 0/68 manuscript
claim occurrences resolving through clew. Three of its blockers were silent
reference rot that a store-free test can catch:

(a) the producers moved from ``scripts/exp_*.py`` to
    ``scripts/{scitex_packages,clew_demos}/`` and nothing in the claim corpus
    recorded where they went;
(b) ``data/cohort_scope/summary.json`` has no producing script at all;
(c) the abstract cited ``\\vclaim`` ids that had no writer claim, so the PDF
    printed ``[claim:...]`` placeholders.

None of these tests opens a clew store or runs a producer.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from scripts._register_claims._core import Ctx
from scripts._register_claims._specs import EXPERIMENTS

REPO = Path(__file__).resolve().parents[2]
CTX = Ctx(str(REPO))
WRITER = REPO / ".scitex" / "writer"
CONTENT_DIRS = (
    WRITER / "01_manuscript" / "contents",
    WRITER / "02_supplementary" / "contents",
)

#: Specs that are KNOWN to have no producing script. Adding to this set is a
#: decision to ship a claim nothing can regenerate; it must be argued in review.
#: (cohort_scope was its one member until it was retired, 2026-11-25.)
NO_PRODUCER = set()

PRODUCED = [s for s in EXPERIMENTS if s.name not in NO_PRODUCER]


def _evidence_path(spec):
    if spec.path_of:
        return spec.path_of(CTX)
    return os.path.join(CTX.data_dir, spec.name, "summary.json")


def _experiment_dir(path):
    """The directory under the LAST ``data`` segment, e.g. exp_07_grouper_dedup."""
    parts = Path(path).parts
    idx = len(parts) - 1 - parts[::-1].index("data")
    return parts[idx + 1]


def _tex_sources(roots=CONTENT_DIRS):
    for root in roots:
        for tex in root.rglob("*.tex"):
            if tex.is_file() and not {"legacy", "compiled"} & set(tex.parts):
                yield tex


def _vclaim_ids_in_sources(roots=CONTENT_DIRS):
    found = {}
    pattern = re.compile(r"\\(?:vclaim|stxclaim)(?:\[[^\]]*\])?\{([^}]*)\}")
    for tex in _tex_sources(roots):
        where = tex.relative_to(REPO) if tex.is_relative_to(REPO) else tex
        for lineno, line in enumerate(tex.read_text().splitlines(), 1):
            code = re.split(r"(?<!\\)%", line, maxsplit=1)[0]
            for cid in pattern.findall(code):
                found.setdefault(cid, []).append(f"{where}:{lineno}")
    return found


def test_spec_table_lists_at_least_six_produced_experiments():
    # Arrange: E1/E2, E3 (summary + states), E5, no-harm, Fig. 1
    floor = 6
    # Act
    n_produced = len(PRODUCED)
    # Assert
    assert n_produced >= floor, f"only {n_produced} produced specs found"


def test_specs_without_a_producer_are_exactly_the_known_set():
    # Arrange
    expected = NO_PRODUCER
    # Act
    unproduced = {s.name for s in EXPERIMENTS if s.producer is None}
    # Assert
    assert unproduced == expected


@pytest.mark.parametrize("spec", PRODUCED, ids=[s.test_label for s in PRODUCED])
def test_declared_producer_exists_at_its_current_path(spec):
    # Arrange
    producer = REPO / spec.producer
    # Act
    exists = producer.is_file()
    # Assert
    assert exists, (
        f"{spec.test_label}: declared producer {spec.producer} does not exist. "
        "If it moved, update producer= in scripts/_register_claims/_specs.py."
    )


@pytest.mark.parametrize("spec", PRODUCED, ids=[s.test_label for s in PRODUCED])
def test_declared_producer_names_the_evidence_directory(spec):
    # Arrange
    exp_dir = _experiment_dir(_evidence_path(spec))
    # Act
    source = (REPO / spec.producer).read_text()
    # Assert
    assert f'"{exp_dir}"' in source, (
        f"{spec.test_label}: {spec.producer} never names its output directory "
        f'"{exp_dir}", so it is not the producer of {_evidence_path(spec)}'
    )


def test_vclaim_source_scan_reads_the_manuscript_sources():
    """Non-vacuity of the cite check: the scan must see the built sources.

    The 2026-11-25 rewrite rebuilds the text section by section, so the number
    of cited claims is not a stable floor; the scanned sources are.
    """
    # Arrange
    required = {"abstract.tex", "methods.tex", "results.tex", "discussion.tex"}
    # Act
    names = {tex.name for tex in _tex_sources()}
    # Assert
    assert required <= names


def test_vclaim_source_scan_finds_cites_and_skips_comments_and_legacy(tmp_path):
    # Arrange
    (tmp_path / "legacy").mkdir()
    (tmp_path / "a.tex").write_text(
        "x \\vclaim{e3_reached_correct} y \\vclaim[plain]{e1_n_runs}\n"
        "% \\vclaim{commented_out}\n"
    )
    (tmp_path / "legacy" / "b.tex").write_text("\\vclaim{legacy_only}\n")
    # Act
    found = _vclaim_ids_in_sources(roots=(tmp_path,))
    # Assert
    assert set(found) == {"e3_reached_correct", "e1_n_runs"}


def test_every_vclaim_cites_a_claims_json_id_verbatim():
    """A \\vclaim whose id is not a claims.json key prints ``[claim:ID]``.

    scitex-writer >= 2.44 resolves ``\\vclaim{<id>}`` by the REAL claim id,
    underscores included (``cohorta_inter_allq_rate``). The sanitised form
    that writer <= 2.32 needed (``cohortainterallqrate``) no longer resolves,
    so the id must match a key of claims.json exactly.
    """
    # Arrange
    claims_json = WRITER / "00_shared" / "claims.json"
    claims = json.loads(claims_json.read_text())["claims"]  # stx-allow: STX-IO006
    # Act
    unresolved = {
        cid: where
        for cid, where in _vclaim_ids_in_sources().items()
        if cid not in claims
    }
    # Assert
    assert not unresolved, f"\\vclaim ids not in claims.json verbatim: {unresolved}"


def test_every_declared_claim_is_cited_by_a_vclaim():
    """The spec table mints only claims the manuscript cites.

    The whole-paper ``clew verify --strict`` checks every claim in the store,
    so an uncited claim left behind by a rewrite fails the paper's own check
    (rewrite log 2026-11-25, items 3 and 13). Remove its spec, then retire it
    with ``register_claims.py --retire-undeclared``.
    """
    # Arrange
    cited = set(_vclaim_ids_in_sources())
    # Act
    uncited = sorted(
        c.claim_id for spec in EXPERIMENTS for c in spec.claims if c.claim_id not in cited
    )
    # Assert
    assert not uncited, f"declared but never cited by a \\vclaim: {uncited}"


def test_select_specs_returns_only_the_named_specs_in_table_order():
    # Arrange
    from scripts._register_claims._specs import select_specs

    names = ["paper_noharm", "paper_e3_faults"]
    # Act
    picked = select_specs(EXPERIMENTS, names)
    # Assert
    assert [s.name for s in picked] == ["paper_e3_faults", "paper_noharm"]


def test_select_specs_refuses_an_unknown_name():
    # Arrange
    from scripts._register_claims._specs import select_specs

    # Act / Assert
    with pytest.raises(SystemExit, match="no ExperimentSpec named"):
        select_specs(EXPERIMENTS, ["no_such_spec"])
