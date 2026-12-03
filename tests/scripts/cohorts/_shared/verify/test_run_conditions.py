#!/usr/bin/env python3
"""Tests for the run-conditions assertions (_run_conditions / _arm_policy).

These cover the two cards that share one disease — the harness declared an
intent and never verified it took effect:

  * harness-plain-arm-carries-treatment-skill — the plain BASELINE requested
    ``scitexification``, the very skill the experiment measures.
  * harness-model-provenance-unasserted — the spec pinned haiku while the API
    served ``claude-opus-4-8`` for three days, and nothing compared them.

Every check is exercised in all THREE states — matched, mismatched, and
could-not-determine — for BOTH the model and the skill-set assertions,
because collapsing "could not determine" into "matched" IS the bug.

stdlib unittest + REAL fixtures (tmp dirs, a real synthetic session JSONL, a
real emitted-shape spec.yaml). NO mocks: every function under test takes its
inputs explicitly. Bare ``assert`` (one per test) + AAA markers per the house
test-quality linter (STX-TQ001/002/007).
"""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
VERIFY_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "verify"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RC = _load("_run_conditions", VERIFY_DIR / "_run_conditions.py")
ASSERTER = _load("assert_run_conditions", VERIFY_DIR / "assert_run_conditions.py")


def _spec_dict(*, arm_skills, model="haiku", binds=None, prompt="mission"):
    """An emitted-spec-shaped dict (the subset the checks read)."""
    return {
        "apiVersion": "scitex-agent-container/v3",
        "kind": "Agent",
        "spec": {
            "apptainer": {"binds": list(binds or ["/a:/input:ro", "/b:/workdir"])},
            "claude": {"model": model, "skills": list(arm_skills)},
            "startup_prompts": [prompt],
        },
    }


def _write_spec(path: Path, payload: dict) -> Path:
    import yaml

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False))  # stx-allow: STX-IO010
    return path


def _jsonl(path: Path, records: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(r) for r in records)  # stx-allow: STX-IO006
    path.write_text(body + "\n")
    return path


def _assistant(model: str) -> dict:
    return {"type": "assistant", "message": {"role": "assistant", "model": model}}


class _Harness(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)
        self.rundir = self.tmp / "capsule-001"
        self.sessions = self.rundir / "sessions"
        self.sessions.mkdir(parents=True)

    def _spec_file(self, **kwargs) -> Path:
        return _write_spec(self.tmp / "spec.yaml", _spec_dict(**kwargs))

    def _harvest(self, models: list[str]) -> dict:
        _jsonl(self.sessions / "s.jsonl", [_assistant(m) for m in models])
        return RC.harvest_served_models(self.sessions)

    def _skills_check(self, *, arm, spec):
        return RC.check_skills(arm=arm, spec=spec, source="spec.yaml")

    def _separation(self, *, arm, spec):
        return RC.check_arm_separation(
            arm=arm, spec=spec, repo_root=REPO_ROOT, source="spec.yaml"
        )


# --- The model assertion: matched / mismatched / could-not-determine. --
class TestModelServed(_Harness):
    def test_served_model_matching_pin_is_matched(self):
        # Arrange
        harvest = self._harvest(["claude-haiku-4-5-20251001"] * 3)
        # Act
        result = RC.check_model_served(pinned="haiku", harvest=harvest, source="s")
        # Assert
        assert result["status"] == RC.MATCHED

    def test_opus_served_against_haiku_pin_is_mismatched(self):
        # Arrange — the live July cohort-A failure, reproduced as a fixture.
        harvest = self._harvest(["claude-opus-4-8"] * 5)
        # Act
        result = RC.check_model_served(pinned="haiku", harvest=harvest, source="s")
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_mismatch_detail_names_the_served_model(self):
        # Arrange
        harvest = self._harvest(["claude-opus-4-8"])
        # Act
        result = RC.check_model_served(pinned="haiku", harvest=harvest, source="s")
        # Assert
        assert "claude-opus-4-8" in result["detail"]

    def test_absent_session_jsonl_is_could_not_determine(self):
        # Arrange — sessions dir exists but holds no transcript.
        harvest = RC.harvest_served_models(self.sessions)
        # Act
        result = RC.check_model_served(pinned="haiku", harvest=harvest, source="s")
        # Assert
        assert result["status"] == RC.UNKNOWN

    def test_missing_sessions_dir_is_could_not_determine(self):
        # Arrange
        harvest = RC.harvest_served_models(self.tmp / "no-such-dir")
        # Act
        result = RC.check_model_served(pinned="haiku", harvest=harvest, source="s")
        # Assert
        assert result["status"] == RC.UNKNOWN

    def test_synthetic_only_transcript_is_could_not_determine(self):
        # Arrange — <synthetic> turns are injected, never API-served.
        harvest = self._harvest(["<synthetic>", "<synthetic>"])
        # Act
        result = RC.check_model_served(pinned="haiku", harvest=harvest, source="s")
        # Assert
        assert result["status"] == RC.UNKNOWN

    def test_unpinned_model_is_could_not_determine(self):
        # Arrange
        harvest = self._harvest(["claude-haiku-4-5"])
        # Act
        result = RC.check_model_served(pinned=None, harvest=harvest, source="s")
        # Assert
        assert result["status"] == RC.UNKNOWN

    def test_one_bad_model_among_many_is_mismatched(self):
        # Arrange
        harvest = self._harvest(["claude-haiku-4-5", "claude-opus-4-8"])
        # Act
        result = RC.check_model_served(pinned="haiku", harvest=harvest, source="s")
        # Assert
        assert result["status"] == RC.MISMATCHED


class TestModelHarvest(_Harness):
    def test_synthetic_turns_counted_separately(self):
        # Arrange
        harvest = self._harvest(["claude-opus-4-8", "<synthetic>"])
        # Act
        synthetic = harvest["synthetic_messages"]
        # Assert
        assert synthetic == 1

    def test_served_counts_are_per_model(self):
        # Arrange
        harvest = self._harvest(["claude-opus-4-8"] * 4 + ["claude-sonnet-5"])
        # Act
        counts = harvest["counts"]
        # Assert
        assert counts == {"claude-opus-4-8": 4, "claude-sonnet-5": 1}

    def test_served_model_is_none_when_several(self):
        # Arrange
        harvest = self._harvest(["claude-opus-4-8", "claude-sonnet-5"])
        # Act
        single = RC.served_model(harvest)
        # Assert
        assert single is None

    def test_bracketed_pin_matches_family(self):
        # Arrange
        pin, served = "opus[1m]", "claude-opus-4-8"
        # Act
        matched = RC.models_match(pin, served)
        # Assert
        assert matched is True

    def test_family_pin_rejects_other_family(self):
        # Arrange
        pin, served = "haiku", "claude-opus-4-8"
        # Act
        matched = RC.models_match(pin, served)
        # Assert
        assert matched is False


# --- The skill-set assertion: matched / mismatched / unknown. ----------
class TestSkillsResolved(_Harness):
    def test_plain_arm_with_empty_skills_is_matched(self):
        # Arrange
        spec = _spec_dict(arm_skills=[])
        # Act
        result = self._skills_check(arm="plain", spec=spec)
        # Assert
        assert result["status"] == RC.MATCHED

    def test_plain_arm_carrying_treatment_skill_is_mismatched(self):
        # Arrange — the exact defect: the baseline requesting the treatment.
        spec = _spec_dict(arm_skills=["scitexification"])
        # Act
        result = self._skills_check(arm="plain", spec=spec)
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_scitex_arm_with_treatment_skill_is_matched(self):
        # Arrange
        spec = _spec_dict(arm_skills=["scitexification"])
        # Act
        result = self._skills_check(arm="scitex", spec=spec)
        # Assert
        assert result["status"] == RC.MATCHED

    def test_scitex_arm_missing_treatment_skill_is_mismatched(self):
        # Arrange
        spec = _spec_dict(arm_skills=[])
        # Act
        result = self._skills_check(arm="scitex", spec=spec)
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_unreadable_spec_is_could_not_determine(self):
        # Arrange
        spec, _reason = RC.read_spec(self.tmp / "no-such-spec.yaml")
        # Act
        result = self._skills_check(arm="plain", spec=spec)
        # Assert
        assert result["status"] == RC.UNKNOWN

    def test_absent_skills_key_is_could_not_determine(self):
        # Arrange — declaring nothing is not the same as declaring none.
        spec = {"spec": {"claude": {"model": "haiku"}}}
        # Act
        result = self._skills_check(arm="plain", spec=spec)
        # Assert
        assert result["status"] == RC.UNKNOWN

    def test_unknown_arm_is_could_not_determine(self):
        # Arrange
        spec = _spec_dict(arm_skills=[])
        # Act
        result = self._skills_check(arm=None, spec=spec)
        # Assert
        assert result["status"] == RC.UNKNOWN


# --- The POSITIVE CONTROL: a plain capsule must fail a scitex-only probe.
class TestArmSeparation(_Harness):
    def _scitex_prompt(self) -> str:
        return RC.scitex_method_marker(REPO_ROOT) + "\nbody\n"

    def test_clean_plain_capsule_carries_zero_markers(self):
        # Arrange
        spec = _spec_dict(arm_skills=[], prompt="neutral method block")
        # Act
        result = self._separation(arm="plain", spec=spec)
        # Assert
        assert result["status"] == RC.MATCHED

    def test_plain_capsule_with_treatment_skill_fails_the_probe(self):
        # Arrange
        spec = _spec_dict(arm_skills=["scitexification"], prompt="neutral")
        # Act
        result = self._separation(arm="plain", spec=spec)
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_plain_capsule_with_prompts_bind_fails_the_probe(self):
        # Arrange
        binds = ["/a:/input:ro", "/p:/prompts:ro", "/b:/workdir"]
        spec = _spec_dict(arm_skills=[], binds=binds, prompt="neutral")
        # Act
        result = self._separation(arm="plain", spec=spec)
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_plain_capsule_with_scitex_method_block_fails_the_probe(self):
        # Arrange
        spec = _spec_dict(arm_skills=[], prompt=self._scitex_prompt())
        # Act
        result = self._separation(arm="plain", spec=spec)
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_scitex_capsule_passes_the_probe(self):
        # Arrange
        spec = _spec_dict(arm_skills=["scitexification"], prompt=self._scitex_prompt())
        # Act
        result = self._separation(arm="scitex", spec=spec)
        # Assert
        assert result["status"] == RC.MATCHED

    def test_scitex_capsule_without_the_method_block_is_mismatched(self):
        # Arrange
        spec = _spec_dict(arm_skills=["scitexification"], prompt="neutral")
        # Act
        result = self._separation(arm="scitex", spec=spec)
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_unreadable_method_partial_is_could_not_determine(self):
        # Arrange — no repo root => the prompt probe cannot be evaluated.
        spec = _spec_dict(arm_skills=[], prompt="neutral")
        # Act
        result = RC.check_arm_separation(
            arm="plain", spec=spec, repo_root=None, source="spec.yaml"
        )
        # Assert
        assert result["status"] == RC.UNKNOWN


# --- The model PIN pre-flight check. ----------------------------------
class TestModelPin(_Harness):
    def test_pin_matching_declared_model_is_matched(self):
        # Arrange
        spec = _spec_dict(arm_skills=[], model="haiku")
        # Act
        result = RC.check_model_pin(spec=spec, declared="haiku", source="s")
        # Assert
        assert result["status"] == RC.MATCHED

    def test_pin_drifted_from_declared_model_is_mismatched(self):
        # Arrange
        spec = _spec_dict(arm_skills=[], model="opus[1m]")
        # Act
        result = RC.check_model_pin(spec=spec, declared="haiku", source="s")
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_absent_pin_is_mismatched(self):
        # Arrange
        spec = {"spec": {"claude": {"skills": []}}}
        # Act
        result = RC.check_model_pin(spec=spec, declared="haiku", source="s")
        # Assert
        assert result["status"] == RC.MISMATCHED

    def test_no_declared_model_is_could_not_determine(self):
        # Arrange
        spec = _spec_dict(arm_skills=[], model="haiku")
        # Act
        result = RC.check_model_pin(spec=spec, declared=None, source="s")
        # Assert
        assert result["status"] == RC.UNKNOWN


class TestSummarize(_Harness):
    def test_all_matched_passes(self):
        # Arrange
        checks = [{"check": "a", "status": RC.MATCHED}]
        # Act
        summary = RC.summarize(checks)
        # Assert
        assert summary["ok"] is True

    def test_could_not_determine_does_not_pass(self):
        # Arrange
        checks = [
            {"check": "a", "status": RC.MATCHED},
            {"check": "b", "status": RC.UNKNOWN},
        ]
        # Act
        summary = RC.summarize(checks)
        # Assert
        assert summary["ok"] is False

    def test_mismatch_does_not_pass(self):
        # Arrange
        checks = [{"check": "a", "status": RC.MISMATCHED}]
        # Act
        summary = RC.summarize(checks)
        # Assert
        assert summary["ok"] is False


# --- The CLI: exit codes + manifest merge. ----------------------------
class TestAsserterCli(_Harness):
    def _argv(self, stage: str, spec: Path, arm: str) -> list[str]:
        return [
            "--stage",
            stage,
            "--capsule-rundir",
            str(self.rundir),
            "--spec",
            str(spec),
            "--arm",
            arm,
            "--repo-root",
            str(REPO_ROOT),
        ]

    def _manifest(self) -> dict:
        path = self.rundir / "submission" / "run_manifest.json"
        return json.loads(path.read_text())  # stx-allow: STX-IO006

    def test_contaminated_baseline_exits_eight(self):
        # Arrange
        spec = self._spec_file(arm_skills=["scitexification"], prompt="neutral")
        # Act
        rc = ASSERTER.main(self._argv("preflight", spec, "plain"))
        # Assert
        assert rc == ASSERTER.PREFLIGHT_RC

    def test_clean_baseline_preflight_exits_zero(self):
        # Arrange
        spec = self._spec_file(arm_skills=[], prompt="neutral")
        # Act
        rc = ASSERTER.main(self._argv("preflight", spec, "plain"))
        # Assert
        assert rc == 0

    def test_preflight_records_verdicts_in_the_manifest(self):
        # Arrange
        spec = self._spec_file(arm_skills=[], prompt="neutral")
        ASSERTER.main(self._argv("preflight", spec, "plain"))
        # Act
        statuses = {
            c["check"]: c["status"]
            for c in self._manifest()["assertions"]["preflight"]["checks"]
        }
        # Assert
        assert statuses["skills_resolved"] == RC.MATCHED

    def test_postflight_wrong_model_exits_nine(self):
        # Arrange
        spec = self._spec_file(arm_skills=[], model="haiku")
        _jsonl(self.sessions / "s.jsonl", [_assistant("claude-opus-4-8")])
        # Act
        rc = ASSERTER.main(self._argv("postflight", spec, "plain"))
        # Assert
        assert rc == ASSERTER.POSTFLIGHT_RC

    def test_postflight_no_transcript_exits_nine(self):
        # Arrange — unknown must not green the run.
        spec = self._spec_file(arm_skills=[], model="haiku")
        # Act
        rc = ASSERTER.main(self._argv("postflight", spec, "plain"))
        # Assert
        assert rc == ASSERTER.POSTFLIGHT_RC

    def test_postflight_records_served_model_in_engine(self):
        # Arrange
        spec = self._spec_file(arm_skills=[], model="haiku")
        _jsonl(self.sessions / "s.jsonl", [_assistant("claude-opus-4-8")])
        ASSERTER.main(self._argv("postflight", spec, "plain"))
        # Act
        served = self._manifest()["engine"]["model"]
        # Assert
        assert served == "claude-opus-4-8"

    def test_postflight_right_model_exits_zero(self):
        # Arrange
        spec = self._spec_file(arm_skills=[], model="haiku")
        _jsonl(self.sessions / "s.jsonl", [_assistant("claude-haiku-4-5")])
        # Act
        rc = ASSERTER.main(self._argv("postflight", spec, "plain"))
        # Assert
        assert rc == 0


if __name__ == "__main__":
    unittest.main()

# EOF
