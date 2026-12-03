#!/usr/bin/env python3
"""Fairness contract for the scitex-arm vs plain-arm cohort prompts.

fair-shared-prompt (operator requirement 2026-07-03): within a cohort the
two arms' prompts MUST be byte-identical EXCEPT for ONE block — the method
injection (the treatment). Any other wording / answer-spec / keying /
submission-contract difference is a CONFOUND (a prior per-arm
submission-contract divergence scored scitex 0/12 vs plain 12/12). These
tests pin that contract structurally:

  * both arms compose from the SAME ``prompt_base.tmpl`` with a single
    ``{{METHOD_BLOCK}}`` slot; the ONLY difference is the per-arm
    ``method_<arm>.tmpl`` inlined at that slot;
  * both describe the SAME canonical BARE-ARRAY submission contract, and
    NEITHER instructs the out-of-spec ``{"claims": [...]}`` /
    ``"question":`` wrapper (the base names the wrapper only as REJECTED);
  * no unsubstituted ``{{...}}`` placeholder survives a full render;
  * the standalone ``prompt.tmpl`` / ``prompt_plain.tmpl`` are exactly the
    composed base+partial (a drift guard).

stdlib unittest, real fixtures, no mocks (mirrors test_spec_emitter.py);
one assertion per test.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[5]
SPEC_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "spec"
SHARED_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared"

BASE = SHARED_DIR / "prompt_base.tmpl"
METHOD_SCITEX = SHARED_DIR / "method_scitex.tmpl"
METHOD_PLAIN = SHARED_DIR / "method_plain.tmpl"
STANDALONE_SCITEX = SHARED_DIR / "prompt.tmpl"
STANDALONE_PLAIN = SHARED_DIR / "prompt_plain.tmpl"

METHOD_HEADER_SCITEX = "## Method — SciTeX / Clew provenance (this arm)"
METHOD_HEADER_PLAIN = "## Method — solve it your own way (this arm)"
SUFFIX_ANCHOR = "## Agentic Iterations"
METHOD_TOKEN = "{{METHOD_BLOCK}}"
CONTRACT_MARKERS = (
    '{"task_id":',  # the bare-array element shape
    "type: array",  # the schema is a JSON array
    "submission/submission.json",
    "dataset-submission-format",
)


def _load(name: str):
    """Import a sibling spec module by absolute file path (no package init)."""
    if str(SPEC_DIR) not in sys.path:
        sys.path.insert(0, str(SPEC_DIR))
    spec = importlib.util.spec_from_file_location(name, SPEC_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


CFG = _load("_config")
EMIT = _load("_emit")
GEN = _load("generate")


def _compose(arm: str) -> str:
    """Compose the base with the per-arm method partial via the emitter."""
    return GEN._compose_prompt(REPO_ROOT, arm, BASE.read_text())


def _stamp(arm: str) -> str:
    """Stamp a composed prompt with all host paths absent (marker render)."""
    return EMIT._stamp_prompt(
        _compose(arm),
        capsule_id="capsule-001",
        cohort=CFG.get_cohort("A"),
        capsule_dir=None,
        questions_dir=None,
        prompts_dir=None,
        workdir=None,
        workdir_example_dir=None,
    )


# ---------------------------------------------------------------------------
# Source files present + shaped for composition
# ---------------------------------------------------------------------------


class TestFairSharedPromptFiles(unittest.TestCase):
    def test_base_template_exists(self):
        # Arrange
        target = BASE
        # Act
        exists = target.is_file()
        # Assert
        assert exists, f"missing base template: {target}"

    def test_base_declares_single_method_slot(self):
        # Arrange
        base_text = BASE.read_text()
        # Act
        slot_count = base_text.count(METHOD_TOKEN)
        # Assert
        assert slot_count == 1, "base must carry EXACTLY one {{METHOD_BLOCK}} slot"

    def test_method_scitex_partial_exists(self):
        # Arrange
        target = METHOD_SCITEX
        # Act
        exists = target.is_file()
        # Assert
        assert exists, f"missing scitex method partial: {target}"

    def test_method_plain_partial_exists(self):
        # Arrange
        target = METHOD_PLAIN
        # Act
        exists = target.is_file()
        # Assert
        assert exists, f"missing plain method partial: {target}"


# ---------------------------------------------------------------------------
# The fairness contract — base identical, ONLY the method block differs
# ---------------------------------------------------------------------------


class TestFairnessContract(unittest.TestCase):
    def test_removing_method_partial_yields_identical_base_skeleton(self):
        # Arrange
        scitex = _compose("scitex")
        plain = _compose("plain")
        scitex_method = METHOD_SCITEX.read_text().rstrip("\n")
        plain_method = METHOD_PLAIN.read_text().rstrip("\n")
        # Act
        scitex_skeleton = scitex.replace(scitex_method, "", 1)
        plain_skeleton = plain.replace(plain_method, "", 1)
        # Assert
        # Excise each arm's method partial → both collapse to the IDENTICAL
        # base skeleton, so the method block is the ONLY difference.
        assert scitex_skeleton == plain_skeleton

    def test_scitex_prompt_is_base_prefix_method_suffix(self):
        # Arrange
        prefix, suffix = BASE.read_text().split(METHOD_TOKEN)
        scitex_method = METHOD_SCITEX.read_text().rstrip("\n")
        # Act
        rebuilt = prefix + scitex_method + suffix
        # Assert
        assert _compose("scitex") == rebuilt

    def test_plain_prompt_is_base_prefix_method_suffix(self):
        # Arrange
        prefix, suffix = BASE.read_text().split(METHOD_TOKEN)
        plain_method = METHOD_PLAIN.read_text().rstrip("\n")
        # Act
        rebuilt = prefix + plain_method + suffix
        # Assert
        assert _compose("plain") == rebuilt

    def test_method_block_actually_differs_between_arms(self):
        # Arrange
        scitex_method = METHOD_SCITEX.read_text()
        plain_method = METHOD_PLAIN.read_text()
        # Act
        same = scitex_method == plain_method
        # Assert
        assert not same, "the two method partials must differ (the treatment)"

    def test_line_prefix_before_method_is_identical(self):
        # Arrange
        scitex_lines = _compose("scitex").splitlines()
        plain_lines = _compose("plain").splitlines()
        # Act
        s_pre = scitex_lines[: scitex_lines.index(METHOD_HEADER_SCITEX)]
        p_pre = plain_lines[: plain_lines.index(METHOD_HEADER_PLAIN)]
        # Assert
        assert s_pre == p_pre, "base prefix differs between arms (confound)"

    def test_line_suffix_after_method_is_identical(self):
        # Arrange
        scitex_lines = _compose("scitex").splitlines()
        plain_lines = _compose("plain").splitlines()
        # Act
        s_suf = scitex_lines[scitex_lines.index(SUFFIX_ANCHOR) :]
        p_suf = plain_lines[plain_lines.index(SUFFIX_ANCHOR) :]
        # Assert
        assert s_suf == p_suf, "base suffix differs between arms (confound)"

    def test_scitex_stamp_has_no_unsubstituted_placeholder(self):
        # Arrange
        arm = "scitex"
        # Act
        stamped = _stamp(arm)
        # Assert
        assert "{{" not in stamped, f"{arm}: unsubstituted placeholder remains"

    def test_plain_stamp_has_no_unsubstituted_placeholder(self):
        # Arrange
        arm = "plain"
        # Act
        stamped = _stamp(arm)
        # Assert
        assert "{{" not in stamped, f"{arm}: unsubstituted placeholder remains"

    def test_stamped_arms_share_base_prefix(self):
        # Arrange
        scitex = _stamp("scitex")
        plain = _stamp("plain")
        # Act
        equal = (
            scitex.split(METHOD_HEADER_SCITEX)[0] == plain.split(METHOD_HEADER_PLAIN)[0]
        )
        # Assert
        assert equal, "stamped base prefix differs across arms"

    def test_stamped_arms_share_base_suffix(self):
        # Arrange
        scitex = _stamp("scitex")
        plain = _stamp("plain")
        # Act
        equal = scitex.split(SUFFIX_ANCHOR)[-1] == plain.split(SUFFIX_ANCHOR)[-1]
        # Assert
        assert equal, "stamped base suffix differs across arms"


# ---------------------------------------------------------------------------
# Shared submission contract — bare array in BOTH; no claims wrapper in either
# ---------------------------------------------------------------------------


class TestSharedSubmissionContract(unittest.TestCase):
    def test_scitex_arm_describes_bare_array_contract(self):
        # Arrange
        text = _compose("scitex")
        # Act
        missing = [m for m in CONTRACT_MARKERS if m not in text]
        # Assert
        assert missing == [], f"scitex arm missing contract markers: {missing}"

    def test_plain_arm_describes_bare_array_contract(self):
        # Arrange
        text = _compose("plain")
        # Act
        missing = [m for m in CONTRACT_MARKERS if m not in text]
        # Assert
        assert missing == [], f"plain arm missing contract markers: {missing}"

    def test_scitex_arm_omits_the_old_question_key(self):
        # Arrange
        text = _compose("scitex")
        # Act
        present = '"question":' in text
        # Assert
        assert not present, "scitex arm still keys answers by 'question'"

    def test_plain_arm_omits_the_old_question_key(self):
        # Arrange
        text = _compose("plain")
        # Act
        present = '"question":' in text
        # Assert
        assert not present, "plain arm still keys answers by 'question'"

    def test_scitex_arm_names_claims_wrapper_at_most_once(self):
        # Arrange
        text = _compose("scitex")
        # Act
        count = text.count('"claims"')
        # Assert
        assert count <= 1, "scitex arm over-references the rejected claims wrapper"

    def test_plain_arm_names_claims_wrapper_at_most_once(self):
        # Arrange
        text = _compose("plain")
        # Act
        count = text.count('"claims"')
        # Assert
        assert count <= 1, "plain arm over-references the rejected claims wrapper"


# ---------------------------------------------------------------------------
# generate.py composition wiring (resolve + compose by --arm; back-compat)
# ---------------------------------------------------------------------------


class TestGenerateComposition(unittest.TestCase):
    def test_default_resolves_to_prompt_base(self):
        # Arrange
        arg = None
        # Act
        resolved = GEN._resolve_base_tmpl_path(REPO_ROOT, arg)
        # Assert
        assert resolved == BASE

    def test_explicit_prompt_tmpl_is_honored(self):
        # Arrange
        explicit = Path("/some/where/custom_prompt.tmpl")
        # Act
        resolved = GEN._resolve_base_tmpl_path(REPO_ROOT, explicit)
        # Assert
        assert resolved == explicit

    def test_scitex_compose_inlines_scitex_method_header(self):
        # Arrange
        base_text = BASE.read_text()
        # Act
        composed = GEN._compose_prompt(REPO_ROOT, "scitex", base_text)
        # Assert
        assert METHOD_HEADER_SCITEX in composed

    def test_scitex_compose_excludes_plain_method_header(self):
        # Arrange
        base_text = BASE.read_text()
        # Act
        composed = GEN._compose_prompt(REPO_ROOT, "scitex", base_text)
        # Assert
        assert METHOD_HEADER_PLAIN not in composed

    def test_plain_compose_inlines_plain_method_header(self):
        # Arrange
        base_text = BASE.read_text()
        # Act
        composed = GEN._compose_prompt(REPO_ROOT, "plain", base_text)
        # Assert
        assert METHOD_HEADER_PLAIN in composed

    def test_plain_compose_excludes_scitex_method_header(self):
        # Arrange
        base_text = BASE.read_text()
        # Act
        composed = GEN._compose_prompt(REPO_ROOT, "plain", base_text)
        # Assert
        assert METHOD_HEADER_SCITEX not in composed

    def test_compose_is_noop_without_method_slot(self):
        # Arrange
        standalone = "no slot here — a fully standalone legacy template\n"
        # Act
        composed = GEN._compose_prompt(REPO_ROOT, "scitex", standalone)
        # Assert
        assert composed == standalone

    def test_compose_missing_partial_fails_loud(self):
        # Arrange
        base_with_slot = "head\n" + METHOD_TOKEN + "\ntail\n"
        raised = False
        # Act
        try:
            GEN._compose_prompt(REPO_ROOT, "nonexistent-arm", base_with_slot)
        except FileNotFoundError:
            raised = True
        # Assert
        assert raised, "missing method partial must raise FileNotFoundError"


# ---------------------------------------------------------------------------
# Drift guard — the standalone files ARE the composed base+partial
# ---------------------------------------------------------------------------


class TestStandaloneFilesMatchComposed(unittest.TestCase):
    def test_prompt_tmpl_matches_composed_scitex(self):
        # Arrange
        composed = _compose("scitex")
        # Act
        on_disk = STANDALONE_SCITEX.read_text()
        # Assert
        assert on_disk == composed, "prompt.tmpl drifted from base+method_scitex"

    def test_prompt_plain_matches_composed_plain(self):
        # Arrange
        composed = _compose("plain")
        # Act
        on_disk = STANDALONE_PLAIN.read_text()
        # Assert
        assert on_disk == composed, "prompt_plain.tmpl drifted from base+method_plain"


if __name__ == "__main__":
    unittest.main()

# EOF
