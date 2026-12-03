#!/usr/bin/env python3
"""Guard: the cohort-A capsule-corpus path has ONE source of truth.

Card ``docs-corpus-path-drift`` (2026-07-28). The docs named the cohort-A
corpus as ``data/cohort_a_corebench/src/capsules/`` (~13 GB of tarballs) and
claimed capsules "are not pre-cached". Both were false: the corpus is at
``$HOME/.scitex/dataset/ai-for-science/corebench/`` and all 90 upstream
tarballs are cached there. The cost was not the stale path -- it was that the
false path got repeated as the PREMISE for authorizing a deletion of storage
elsewhere. A wrong doc became a wrong safety argument.

So this file is a mechanical barrier, not a written warning:

  SSoT   scripts/cohorts/_shared/spec/_config.py
         COHORTS["A"].capsule_root_rel
  copy   scripts/cohorts/_shared/launcher/local_one_capsule_tui.sh  (hardcoded)
  prose  docs/COHORT_LAYOUT.md
         docs/benchmark_datasets/01_core_bench.md
         docs/adr/0003-off-volume-staging-convention.md

The AGREEMENT tests are host-independent and ALWAYS run as hard assertions --
they need no corpus on disk, only the repo. The on-disk EXISTENCE tests are
the one thing that legitimately cannot run everywhere (CI has no corpus), so
they are gated -- but the gate is LOUD: it prints a banner to stderr naming
exactly what was skipped, why, and how to force it to fail. A silent skip is
the same class of defect this file exists to prevent.

Set ``CLEW_REQUIRE_COREBENCH_CORPUS=1`` to turn the skip into a failure (use
this on any host that is supposed to have the corpus staged).

WHY THE LAUNCHER STILL HARDCODES ITS COPY: ``local_one_capsule_tui.sh`` runs
on Spartan compute nodes where no python import path is guaranteed, so
sourcing the constant at runtime would add a new failure mode to the launch
path for no functional gain. The duplication is kept, and kept HONEST by
``test_launcher_capsule_suffix_matches_ssot`` below.

KNOWN DIVERGENCE (documented, deliberately not "fixed" here): the SUFFIX is
shared, but the ANCHOR is not. ``_spec_paths._resolve_paths`` and
``stage_capsule._resolve_canonical`` anchor ``capsule_root_rel`` at their
``repo_root`` argument, while the launcher and the emitted ``spec.yaml``
binds anchor it at ``$HOME``. On operator-laptop only the ``$HOME`` anchor
resolves (the repo has no ``.scitex/dataset`` at all). Reconciling them
changes Spartan launch behaviour and is out of scope for a docs-drift fix;
these tests therefore assert on the shared suffix and check existence at the
``$HOME`` anchor, which is the one the live launcher uses.

stdlib + pytest. Run via:
    <abs-python> -m pytest tests/scripts/cohorts/dataset/test_corpus_path_ssot.py
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
import warnings
from pathlib import Path

import pytest

# tests/scripts/cohorts/dataset/test_corpus_path_ssot.py -> parents[4] == repo root.
REPO_ROOT = Path(__file__).resolve().parents[4]

CONFIG_PY = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "spec" / "_config.py"
LAUNCHER = (
    REPO_ROOT
    / "scripts"
    / "cohorts"
    / "_shared"
    / "launcher"
    / "local_one_capsule_tui.sh"
)

DOC_COHORT_LAYOUT = REPO_ROOT / "docs" / "COHORT_LAYOUT.md"
DOC_CORE_BENCH = REPO_ROOT / "docs" / "benchmark_datasets" / "01_core_bench.md"
DOC_ADR_0003 = REPO_ROOT / "docs" / "adr" / "0003-off-volume-staging-convention.md"

# Docs that must spell out the full for_solver suffix (they document the corpus).
DOCS_REQUIRING_SUFFIX = (DOC_COHORT_LAYOUT, DOC_CORE_BENCH)
# Docs that need only point at the corebench root (ADR-0003 is a pointer note).
DOCS_REQUIRING_ROOT = (DOC_COHORT_LAYOUT, DOC_CORE_BENCH, DOC_ADR_0003)

# Retracted statements. If any of these comes back, the drift is back.
# Each is the DISTINCTIVE fragment of the original false sentence, chosen so
# the surviving *quotation* of the old claim (kept in 01_core_bench.md as
# provenance for the correction) does not match.
RETRACTED = (
    (
        DOC_CORE_BENCH,
        "fetched on demand from princeton.edu and can be deleted between runs",
        "the false 'capsules are not pre-cached' claim",
    ),
    (
        DOC_COHORT_LAYOUT,
        "`data/cohort_a_corebench/src/capsules/` (tarballs, ~13 GB)",
        "the nonexistent cohort-A corpus path in the off-volume staging table",
    ),
)

REQUIRE_ENV = "CLEW_REQUIRE_COREBENCH_CORPUS"

# Banners already shown this session (the gate fires once per gated test).
_ANNOUNCED: set[str] = set()

# CAPSULE="$HOME/<suffix>/$CAPSULE_ID"
_CAPSULE_RE = re.compile(
    r'^CAPSULE="\$HOME/(?P<suffix>[^"]+)/\$CAPSULE_ID"\s*$', re.MULTILINE
)
# EVAL_DIR="$HOME/<suffix>"
_EVAL_RE = re.compile(r'^EVAL_DIR="\$HOME/(?P<suffix>[^"]+)"\s*$', re.MULTILINE)


# ---------------------------------------------------------------------------
# Helpers + fixtures (not tests).
# ---------------------------------------------------------------------------


def _load_ssot_suffix() -> str:
    """COHORTS['A'].capsule_root_rel, imported by path (scripts/ isn't a pkg)."""
    spec = importlib.util.spec_from_file_location("_clew_spec_config", CONFIG_PY)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise AssertionError(f"could not build an import spec for {CONFIG_PY}")
    mod = importlib.util.module_from_spec(spec)
    # Register BEFORE exec: @dataclass resolves annotations via
    # sys.modules[cls.__module__], which is None for an unregistered module
    # and raises AttributeError inside dataclasses._is_type.
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception:  # pragma: no cover - don't leave a half-built module
        sys.modules.pop(spec.name, None)
        raise
    return mod.COHORTS["A"].capsule_root_rel


def _announce(config: pytest.Config | None, banner: str) -> None:
    """Put ``banner`` on the real terminal, bypassing pytest's capture.

    A plain ``print`` here is NOT enough: pytest captures stdout/stderr for
    passing and skipped tests, so the banner would be swallowed and the skip
    would be silent -- the very failure mode this file exists to prevent
    (observed on the first run of this test: "17 passed, 4 skipped" with no
    banner). The terminal reporter holds the pre-capture stream, so writing
    through it always reaches the operator. ``warnings.warn`` is the belt to
    that braces: warnings appear in pytest's end-of-run summary even when
    output is captured, and survive ``-q``.
    """
    if banner in _ANNOUNCED:  # once per session; the skip reasons cover the rest
        return
    _ANNOUNCED.add(banner)

    reporter = None
    if config is not None:
        reporter = config.pluginmanager.getplugin("terminalreporter")
    if reporter is not None:
        reporter.write_line(banner)
    else:  # no terminal reporter (e.g. -p no:terminal): stderr is all we have
        print(banner, file=sys.stderr, flush=True)
    warnings.warn(banner, UserWarning, stacklevel=2)


def _skip_or_fail_without_corpus(corpus: Path, config: pytest.Config | None) -> None:
    """Skip LOUDLY when the corpus is absent, or fail if the host demands it."""
    if corpus.is_dir():
        return

    banner = (
        "\n"
        "=================================================================\n"
        "SKIPPED: cohort-A CORE-Bench corpus existence checks\n"
        "=================================================================\n"
        f"  expected at  : {corpus}\n"
        f"  anchor       : $HOME = {Path.home()}\n"
        f"  suffix (SSoT): {_load_ssot_suffix()}\n"
        f"    declared in: {CONFIG_PY.relative_to(REPO_ROOT)} "
        "COHORTS['A'].capsule_root_rel\n"
        "  reason       : that directory does not exist on this host.\n"
        "\n"
        "  EXPECTED in CI, and in any container whose $HOME is not the\n"
        "  operator's home. NOT expected on a host that is supposed to have\n"
        "  the corpus staged -- there, this skip means the corpus is missing\n"
        "  or moved, which is the drift this file exists to catch.\n"
        "\n"
        f"  Make it a HARD FAILURE : {REQUIRE_ENV}=1\n"
        "  Stage the corpus       : scripts/dataset/stage_corebench_full.sh\n"
        "\n"
        "  The launcher/SSoT/docs AGREEMENT tests ran normally and are\n"
        "  unaffected by this skip.\n"
        "=================================================================\n"
    )
    _announce(config, banner)

    if os.environ.get(REQUIRE_ENV, "").strip() not in ("", "0", "false", "no"):
        pytest.fail(
            f"{REQUIRE_ENV} is set, so the cohort-A corpus is REQUIRED, but "
            f"{corpus} does not exist."
        )
    pytest.skip(
        f"cohort-A corpus absent at {corpus} (see banner above; set "
        f"{REQUIRE_ENV}=1 to make this a failure)"
    )


@pytest.fixture(scope="module")
def ssot_suffix() -> str:
    return _load_ssot_suffix()


@pytest.fixture(scope="module")
def corpus_root_suffix(ssot_suffix: str) -> str:
    """`.../corebench/for_solver` -> `.../corebench`. Derived, never hardcoded."""
    return ssot_suffix.rsplit("/", 1)[0]


@pytest.fixture(scope="module")
def launcher_text() -> str:
    return LAUNCHER.read_text(errors="replace")


@pytest.fixture(scope="module")
def capsule_match(launcher_text: str) -> re.Match[str] | None:
    return _CAPSULE_RE.search(launcher_text)


@pytest.fixture(scope="module")
def eval_match(launcher_text: str) -> re.Match[str] | None:
    return _EVAL_RE.search(launcher_text)


@pytest.fixture(scope="module")
def capsule_suffix(capsule_match: re.Match[str] | None) -> str:
    """The launcher's hardcoded corpus suffix.

    Fails (rather than asserting inside the test) so the agreement test body
    holds exactly one assertion; the missing-line case has its own test,
    ``test_launcher_declares_a_home_anchored_capsule_path``.
    """
    if capsule_match is None:
        pytest.fail(
            f'no `CAPSULE="$HOME/<suffix>/$CAPSULE_ID"` line in '
            f"{LAUNCHER.relative_to(REPO_ROOT)}"
        )
    return capsule_match.group("suffix")


@pytest.fixture(scope="module")
def eval_suffix(eval_match: re.Match[str] | None) -> str:
    """The launcher's hardcoded scoring-ground-truth suffix."""
    if eval_match is None:
        pytest.fail(
            f'no `EVAL_DIR="$HOME/..."` line in {LAUNCHER.relative_to(REPO_ROOT)}'
        )
    return eval_match.group("suffix")


@pytest.fixture()
def staged_corpus(ssot_suffix: str, pytestconfig: pytest.Config) -> Path:
    """The corpus dir at the $HOME anchor; skips loudly when absent."""
    corpus = Path.home() / ssot_suffix
    _skip_or_fail_without_corpus(corpus, pytestconfig)
    return corpus


@pytest.fixture()
def staged_index(staged_corpus: Path) -> Path:
    """The corpus index.jsonl; presence is asserted by its own test."""
    index = staged_corpus / "index.jsonl"
    if not index.is_file():
        pytest.skip(
            f"{index} absent; see test_staged_corpus_has_index_jsonl for the "
            "assertion that names this as a failure"
        )
    return index


# ---------------------------------------------------------------------------
# Agreement -- host-independent, ALWAYS hard assertions.
# ---------------------------------------------------------------------------


def test_ssot_suffix_is_not_empty(ssot_suffix: str):
    """The SSoT constant must actually carry a value."""
    # Arrange
    where = f"{CONFIG_PY.relative_to(REPO_ROOT)} COHORTS['A'].capsule_root_rel"

    # Act
    value = ssot_suffix

    # Assert
    assert value, f"{where} is empty"


def test_ssot_suffix_is_relative(ssot_suffix: str):
    """It is a suffix; each caller supplies its own anchor."""
    # Arrange
    where = f"{CONFIG_PY.relative_to(REPO_ROOT)} COHORTS['A'].capsule_root_rel"

    # Act
    starts_absolute = ssot_suffix.startswith("/")

    # Assert
    assert not starts_absolute, (
        f"{where} must be a relative suffix (each caller supplies its own "
        f"anchor), got absolute path {ssot_suffix!r}"
    )


def test_ssot_suffix_targets_the_for_solver_layout(ssot_suffix: str):
    """Cohort A must point at the leak-stripped solver copies, not raw/."""
    # Arrange
    expected_tail = "/for_solver"

    # Act
    tail_ok = ssot_suffix.endswith(expected_tail)

    # Assert
    assert tail_ok, (
        f"cohort A is expected to be on the leak-stripped for_solver layout; "
        f"capsule_root_rel is {ssot_suffix!r}. If the layout genuinely changed, "
        f"update this test AND every doc listed in this file's docstring."
    )


def test_launcher_declares_a_home_anchored_capsule_path(
    capsule_match: re.Match[str] | None,
):
    """The guard must still be able to find the line it polices."""
    # Arrange
    where = LAUNCHER.relative_to(REPO_ROOT)

    # Act
    found = capsule_match is not None

    # Assert
    assert found, (
        f'could not find a `CAPSULE="$HOME/<suffix>/$CAPSULE_ID"` line in '
        f"{where}. Either the launcher stopped anchoring the corpus at $HOME, "
        f"or the assignment was reshaped -- in both cases this guard must be "
        f"updated deliberately, not allowed to silently stop matching."
    )


def test_launcher_capsule_suffix_matches_ssot(capsule_suffix: str, ssot_suffix: str):
    """THE assertion the drift defect needed and did not have."""
    # Arrange
    launcher_suffix = capsule_suffix

    # Act
    agree = launcher_suffix == ssot_suffix

    # Assert
    assert agree, (
        "LAUNCHER AND SSoT DISAGREE about the cohort-A capsule corpus.\n"
        f"  launcher: {LAUNCHER.relative_to(REPO_ROOT)} -> "
        f"$HOME/{launcher_suffix}/$CAPSULE_ID\n"
        f"  SSoT    : {CONFIG_PY.relative_to(REPO_ROOT)} "
        f"COHORTS['A'].capsule_root_rel -> {ssot_suffix}\n"
        "Fix _config.py FIRST, then mirror the literal into the launcher."
    )


def test_launcher_declares_an_eval_dir(eval_match: re.Match[str] | None):
    """The scoring-ground-truth line must be present to be checked."""
    # Arrange
    where = LAUNCHER.relative_to(REPO_ROOT)

    # Act
    found = eval_match is not None

    # Assert
    assert found, f'no `EVAL_DIR="$HOME/..."` line in {where}'


def test_launcher_eval_dir_shares_corpus_root(
    eval_suffix: str, corpus_root_suffix: str
):
    """Capsules and scoring ground truth must live under one corebench root."""
    # Arrange
    expected_prefix = corpus_root_suffix + "/"

    # Act
    shares_root = eval_suffix.startswith(expected_prefix)

    # Assert
    assert shares_root, (
        f"EVAL_DIR ({eval_suffix}) is not under the corpus root "
        f"({corpus_root_suffix}); capsules and scoring ground truth have "
        "drifted apart."
    )


@pytest.mark.parametrize("doc", DOCS_REQUIRING_ROOT, ids=lambda p: p.name)
def test_corpus_doc_exists(doc: Path):
    """A doc this guard polices must not simply vanish."""
    # Arrange
    where = doc

    # Act
    present = where.is_file()

    # Assert
    assert present, f"missing doc: {where}"


@pytest.mark.parametrize("doc", DOCS_REQUIRING_ROOT, ids=lambda p: p.name)
def test_doc_names_the_real_corpus_root(doc: Path, corpus_root_suffix: str):
    """Docs must name the path that exists."""
    # Arrange
    body = doc.read_text(errors="replace")

    # Act
    mentions_root = corpus_root_suffix in body

    # Assert
    assert mentions_root, (
        f"{doc.relative_to(REPO_ROOT)} does not mention the real corpus root "
        f"{corpus_root_suffix!r}. Docs must name the path that exists."
    )


@pytest.mark.parametrize("doc", DOCS_REQUIRING_SUFFIX, ids=lambda p: p.name)
def test_corpus_doc_spells_out_the_ssot_suffix(doc: Path, ssot_suffix: str):
    """The two corpus-documenting docs must carry the full for_solver path."""
    # Arrange
    body = doc.read_text(errors="replace")

    # Act
    mentions_suffix = ssot_suffix in body

    # Assert
    assert mentions_suffix, (
        f"{doc.relative_to(REPO_ROOT)} documents the cohort-A corpus but does "
        f"not contain the SSoT suffix {ssot_suffix!r}."
    )


@pytest.mark.parametrize(
    ("doc", "fragment", "what"), RETRACTED, ids=lambda v: getattr(v, "name", None)
)
def test_retracted_claim_stays_retracted(doc: Path, fragment: str, what: str):
    """Statements verified FALSE on 2026-07-28 must not reappear."""
    # Arrange
    body = doc.read_text(errors="replace")

    # Act
    regressed = fragment in body

    # Assert
    assert not regressed, (
        f"{doc.relative_to(REPO_ROOT)} has regressed: {what} is back.\n"
        f"  offending fragment: {fragment!r}\n"
        "  This statement was verified FALSE against both hosts on 2026-07-28 "
        "(card docs-corpus-path-drift)."
    )


# ---------------------------------------------------------------------------
# On-disk existence -- gated on the corpus being present, but LOUDLY.
# ---------------------------------------------------------------------------


def test_documented_corpus_path_resolves(staged_corpus: Path):
    """The documented corpus root must actually be a directory."""
    # Arrange
    corpus = staged_corpus

    # Act
    is_dir = corpus.is_dir()

    # Assert
    assert is_dir, f"documented corpus path is not a directory: {corpus}"


def test_staged_corpus_holds_capsules(staged_corpus: Path):
    """The corpus must hold capsule-NNN dirs, not merely exist."""
    # Arrange
    corpus = staged_corpus

    # Act
    capsules = sorted(p for p in corpus.glob("capsule-*") if p.is_dir())

    # Assert
    assert capsules, (
        f"{corpus} exists but holds no `capsule-*` directories -- the corpus is "
        "present but empty or half-staged."
    )


def test_staged_corpus_has_index_jsonl(staged_corpus: Path):
    """index.jsonl (friendly_id <-> native_id) is promised by the docs."""
    # Arrange
    index = staged_corpus / "index.jsonl"

    # Act
    present = index.is_file()

    # Assert
    assert present, (
        f"missing {index} -- the friendly_id <-> native_id mapping the docs "
        "describe is not there."
    )


def test_staged_corpus_index_jsonl_is_not_empty(staged_index: Path):
    """An empty index is a half-staged corpus, not a usable mapping."""
    # Arrange
    index = staged_index

    # Act
    size = index.stat().st_size

    # Assert
    assert size > 0, f"{index} is empty"


# EOF
