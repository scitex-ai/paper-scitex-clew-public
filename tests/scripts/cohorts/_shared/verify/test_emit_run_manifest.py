#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/verify/emit_run_manifest.py.

stdlib unittest framework + REAL fixtures (tmp dirs, a real throwaway git
repo, real SKILL.md files, injected env dicts). NO mocks — build_manifest
takes an explicit ``env`` mapping + ``skills_dirs`` so fakes are dependency
-injected, never patched.

Bare ``assert`` (one per test) + AAA markers are used deliberately: the
house test-quality linter (STX-TQ001/002/007) counts only bare asserts and
enforces one-assertion-per-test with Arrange/Act/Assert structure. Helper
methods keep every call site short so the formatter never wraps a line.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env

REPO_ROOT = Path(__file__).resolve().parents[5]
EMIT_PATH = (
    REPO_ROOT / "scripts" / "cohorts" / "_shared" / "verify" / "emit_run_manifest.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("emit_run_manifest", str(EMIT_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MOD = _load_module()


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=child_env(),
    )


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test Author")
    (repo / "file.txt").write_text("hello\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "initial")


def _make_skill(dirpath: Path, *, version: str | None = None) -> Path:
    dirpath.mkdir(parents=True, exist_ok=True)
    frontmatter = "---\nname: x\n"
    if version is not None:
        frontmatter += f"version: {version}\n"
    frontmatter += "---\n"
    (dirpath / "SKILL.md").write_text(frontmatter + "content\n")
    return dirpath


def _write_json(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj))  # stx-allow: STX-IO006 (test fixture writer)


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text())  # stx-allow: STX-IO006 (test artefact reader)


def _discovery_with_secrets() -> dict:
    """A discovery dict with compound secret-ish keys + legit fields."""
    return {
        "job_id": "j1",
        "node": "n1",
        "max_model_len": 131072,
        "litellm_master_key": "S1",
        "vllm_api_token": "S2",
        "proxy_secret": "S3",
    }


class _Harness(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)
        self.rundir = self.tmp / "capsule-001"
        self.rundir.mkdir()
        self.out_dir = self.rundir / "submission"
        self.repo = self.tmp / "repo"

    def _skills(self) -> dict:
        base = self.tmp / "skills"
        return {
            "scitexification": _make_skill(base / "scitexification"),
            "scitex-clew": _make_skill(base / "scitex-clew"),
        }

    def _build(self, env, skills, repo=None):
        return MOD.build_manifest(
            capsule_rundir=self.rundir,
            repo_root=self.repo if repo is None else repo,
            env=env,
            skills_dirs=skills,
        )

    def _argv(self, repo):
        return [
            "--capsule-rundir",
            str(self.rundir),
            "--out-dir",
            str(self.out_dir),
            "--repo-root",
            str(repo),
        ]

    def _discovery(self, payload):
        path = self.tmp / "qwen-endpoint.json"
        _write_json(path, payload)
        return MOD._engine_info({}, discovery_path=path)

    def _write_spec(self, *, skills, model) -> Path:
        """A minimal emitted-spec-shaped spec.yaml (the subset read back)."""
        import yaml

        payload = {"spec": {"claude": {"model": model, "skills": list(skills)}}}
        path = self.tmp / "spec.yaml"
        path.write_text(yaml.safe_dump(payload))  # stx-allow: STX-IO010
        return path


class TestGitInfo(_Harness):
    def test_git_commit_is_forty_hex(self):
        # Arrange
        _init_git_repo(self.repo)
        # Act
        commit = MOD._git_info(self.repo)["commit"]
        # Assert
        assert re.fullmatch(r"[0-9a-f]{40}", commit)

    def test_git_dirty_false_when_clean(self):
        # Arrange
        _init_git_repo(self.repo)
        # Act
        dirty = MOD._git_info(self.repo)["dirty"]
        # Assert
        assert dirty is False

    def test_git_dirty_true_after_edit(self):
        # Arrange
        _init_git_repo(self.repo)
        (self.repo / "file.txt").write_text("changed\n")
        # Act
        dirty = MOD._git_info(self.repo)["dirty"]
        # Assert
        assert dirty is True

    def test_git_commit_none_for_non_repo(self):
        # Arrange
        missing = self.tmp / "no-such-repo"
        # Act
        info = MOD._git_info(missing)
        # Assert
        assert info["commit"] is None


class TestCohortArmCapsule(_Harness):
    def test_cohort_derived_from_name(self):
        # Arrange
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        # Act
        cohort, _arm, _cap = MOD._cohort_arm_capsule(env)
        # Assert
        assert cohort == "a"

    def test_arm_derived_from_name(self):
        # Arrange
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        # Act
        _cohort, arm, _cap = MOD._cohort_arm_capsule(env)
        # Assert
        assert arm == "plain"

    def test_capsule_derived_from_name(self):
        # Arrange
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        # Act
        _cohort, _arm, capsule = MOD._cohort_arm_capsule(env)
        # Assert
        assert capsule == "capsule-001"

    def test_arm_falls_back_to_cohort_arm_env(self):
        # Arrange
        env = {"COHORT_ARM": "scitex"}
        # Act
        _cohort, arm, _cap = MOD._cohort_arm_capsule(env)
        # Assert
        assert arm == "scitex"


class TestSifInfo(_Harness):
    def test_sif_build_timestamp_parsed_from_name(self):
        # Arrange
        path = "/data/containers/sac-scitex-2026-0708-0746.sif"
        # Act
        info = MOD._sif_info(path)
        # Assert
        assert info["build_timestamp"] == "2026-0708-0746"

    def test_resolve_sif_derives_scitex_sibling(self):
        # Arrange
        env = {"SINGULARITY_CONTAINER": "/c/x/sac-base/sac-base.sif"}
        # Act
        resolved = MOD._resolve_sif_path(env)
        # Assert
        assert resolved.endswith("/sac-scitex/sac-scitex.sif")


class TestEngineInfo(_Harness):
    def test_env_override_recorded_under_its_own_name(self):
        # Arrange: schema v2 renamed this field. v1 called it `model`, which
        # made a null (= no override, i.e. the default) look like "unknown
        # model" — that is why engine.model was null in all 177 manifests.
        env = {"CLEW_CLAUDE_MODEL": "qwen36-35b-a3b"}
        # Act
        info = MOD._engine_info(env)
        # Assert
        assert info["model_requested_env"] == "qwen36-35b-a3b"

    def test_served_model_is_null_at_run_start(self):
        # Arrange: nothing has been served yet; guessing here is the bug.
        env = {"CLEW_CLAUDE_MODEL": "qwen36-35b-a3b"}
        # Act
        info = MOD._engine_info(env)
        # Assert
        assert info["model"] is None

    def test_pinned_model_read_from_the_spec(self):
        # Arrange
        env: dict = {}
        # Act
        info = MOD._engine_info(env, model_pinned="haiku")
        # Assert
        assert info["model_pinned"] == "haiku"

    def test_discovery_is_marked_non_authoritative(self):
        # Arrange
        payload = {"node": "n1", "model": "qwen36-35b-a3b"}
        # Act
        info = self._discovery(payload)
        # Assert
        assert info["discovery"]["authoritative"] is False

    def test_discovery_not_probed_without_an_engine(self):
        # Arrange: on the Anthropic-direct path v1 picked up a stale Qwen
        # record from a per-user default path and recorded it as this run's
        # engine. No engine configured -> nothing to discover.
        env = {"CLEW_QWEN_ENDPOINT_GPFS": "/nope/qwen-endpoint.json"}
        # Act
        resolved = MOD._resolve_discovery_path(env)
        # Assert
        assert resolved is None

    def test_discovery_probed_in_provider_mode(self):
        # Arrange
        env = {
            "CLEW_ENGINE_URL": "http://127.0.0.1:4000",
            "CLEW_QWEN_ENDPOINT_GPFS": "/some/qwen-endpoint.json",
        }
        # Act
        resolved = MOD._resolve_discovery_path(env)
        # Assert
        assert str(resolved) == "/some/qwen-endpoint.json"

    def test_engine_base_url_read_from_env(self):
        # Arrange
        env = {"CLEW_ENGINE_URL": "http://127.0.0.1:4000"}
        # Act
        info = MOD._engine_info(env)
        # Assert
        assert info["base_url"] == "http://127.0.0.1:4000"

    def test_engine_discovery_updated_stamp_read(self):
        # Arrange
        payload = {"node": "n1", "updated": "2026-07-08T07:46:00Z"}
        # Act
        info = self._discovery(payload)
        # Assert
        assert info["discovery"]["updated"] == "2026-07-08T07:46:00Z"

    def test_engine_discovery_job_id_read(self):
        # Arrange
        payload = {"node": "n1", "job_id": "26821393"}
        # Act
        info = self._discovery(payload)
        # Assert
        assert info["discovery"]["job_id"] == "26821393"

    def test_engine_max_model_len_from_discovery(self):
        # Arrange
        payload = {"node": "n1", "max_model_len": 131072}
        # Act
        info = self._discovery(payload)
        # Assert
        assert info["max_model_len"] == 131072

    def test_engine_discovery_scrubs_secret_key(self):
        # Arrange
        payload = {"node": "n1", "key": "SECRET"}
        # Act
        info = self._discovery(payload)
        # Assert
        assert "key" not in info["discovery"]["raw"]

    def test_discovery_redacts_compound_secret_keys(self):
        # Arrange
        secrets = {"litellm_master_key", "vllm_api_token", "proxy_secret"}
        # Act
        raw = self._discovery(_discovery_with_secrets())["discovery"]["raw"]
        # Assert
        assert secrets.isdisjoint(raw)

    def test_discovery_records_redacted_key_names(self):
        # Arrange
        expected = ["litellm_master_key", "proxy_secret", "vllm_api_token"]
        # Act
        info = self._discovery(_discovery_with_secrets())["discovery"]
        # Assert
        assert info["raw_redacted_keys"] == expected

    def test_discovery_legit_fields_survive_scrub(self):
        # Arrange
        legit = {"job_id", "node", "max_model_len"}
        # Act
        raw = self._discovery(_discovery_with_secrets())["discovery"]["raw"]
        # Assert
        assert legit <= set(raw)


class TestSlurmInfo(_Harness):
    def test_slurm_job_id_read_from_env(self):
        # Arrange
        env = {"SLURM_JOB_ID": "12345"}
        # Act
        info = MOD._slurm_info(env)
        # Assert
        assert info["job_id"] == "12345"

    def test_slurm_array_task_read_from_env(self):
        # Arrange
        env = {"SLURM_ARRAY_TASK_ID": "7"}
        # Act
        info = MOD._slurm_info(env)
        # Assert
        assert info["array_task_id"] == "7"

    def test_slurm_node_from_nodename_env(self):
        # Arrange
        env = {"SLURMD_NODENAME": "spartan-bm172"}
        # Act
        info = MOD._slurm_info(env)
        # Assert
        assert info["node"] == "spartan-bm172"


class TestSkillHashes(_Harness):
    def test_skill_hash_is_stable_across_calls(self):
        # Arrange
        d = _make_skill(self.tmp / "sk")
        first = MOD._skill_dir_sha256(d)
        # Act
        second = MOD._skill_dir_sha256(d)
        # Assert
        assert first == second

    def test_skill_hash_changes_after_file_edit(self):
        # Arrange
        d = _make_skill(self.tmp / "sk")
        before = MOD._skill_dir_sha256(d)
        (d / "SKILL.md").write_text("---\nname: x\n---\nDIFFERENT BODY\n")
        # Act
        after = MOD._skill_dir_sha256(d)
        # Assert
        assert before != after

    def test_skill_version_read_from_frontmatter(self):
        # Arrange
        d = _make_skill(self.tmp / "sk", version="1.2.3")
        # Act
        version = MOD._skill_version(d)
        # Assert
        assert version == "1.2.3"

    def test_skill_missing_dir_marked_absent(self):
        # Arrange
        skills = {"gone": self.tmp / "does-not-exist"}
        # Act
        hashes = MOD._skill_hashes(skills)
        # Assert
        assert hashes["gone"]["present"] is False


class TestBuildManifest(_Harness):
    def test_manifest_schema_version_is_two(self):
        # Arrange: v2 (2026-07-28) rebuilt the engine block and added
        # arm_config — see the module docstring for what v1 got wrong.
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        # Act
        m = self._build(env, self._skills())
        # Assert
        assert m["schema_version"] == 2

    def test_manifest_records_the_resolved_skill_set(self):
        # Arrange: the resolved set is read back out of the EMITTED spec, so
        # the record says what the capsule actually requested.
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        spec_path = self._write_spec(skills=[], model="haiku")
        # Act
        m = MOD.build_manifest(
            capsule_rundir=self.rundir,
            repo_root=self.repo,
            env=env,
            skills_dirs={},
            spec_path=spec_path,
        )
        # Assert
        assert m["arm_config"]["skills_requested"] == []

    def test_manifest_records_the_arm_policy_expectation(self):
        # Arrange
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        spec_path = self._write_spec(skills=["scitexification"], model="haiku")
        # Act
        m = MOD.build_manifest(
            capsule_rundir=self.rundir,
            repo_root=self.repo,
            env=env,
            skills_dirs={},
            spec_path=spec_path,
        )
        # Assert
        assert m["arm_config"]["skills_expected"] == []

    def test_manifest_records_the_model_pin_from_the_spec(self):
        # Arrange
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        spec_path = self._write_spec(skills=[], model="haiku")
        # Act
        m = MOD.build_manifest(
            capsule_rundir=self.rundir,
            repo_root=self.repo,
            env=env,
            skills_dirs={},
            spec_path=spec_path,
        )
        # Assert
        assert m["engine"]["model_pinned"] == "haiku"

    def test_absent_spec_records_null_skills_not_empty(self):
        # Arrange: "could not read the spec" and "declared no skills" are
        # different facts; conflating them is the bug being fixed.
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        # Act
        m = self._build(env, {})
        # Assert
        assert m["arm_config"]["skills_requested"] is None

    def test_manifest_capsule_falls_back_to_rundir(self):
        # Arrange
        env: dict = {}
        # Act
        m = self._build(env, {})
        # Assert
        assert m["capsule"] == "capsule-001"

    def test_manifest_deferred_value_is_null(self):
        # Arrange
        env: dict = {}
        # Act
        m = self._build(env, {})
        # Assert
        assert m["_deferred"]["slurm_exit"]["value"] is None

    def test_manifest_deferred_solver_versions_null(self):
        # Arrange
        env: dict = {}
        # Act
        m = self._build(env, {})
        # Assert
        assert m["_deferred"]["solver_env_scitex_versions"]["value"] is None

    def test_manifest_non_git_commit_is_none(self):
        # Arrange
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        # Act
        m = self._build(env, {}, repo=self.tmp / "nope")
        # Assert
        assert m["harness"]["commit"] is None

    def test_manifest_json_round_trips(self):
        # Arrange
        env = {"NAME": "clew-cohort-a-plain-capsule-001"}
        m = self._build(env, self._skills())
        # Act
        restored = json.loads(json.dumps(m))  # stx-allow: STX-IO006 (round-trip)
        # Assert
        assert restored["capsule"] == "capsule-001"

    def test_default_skills_include_scitexification(self):
        # Arrange
        env = {"NAME": "clew-cohort-a-scitex-capsule-x"}
        # Act
        m = MOD.build_manifest(capsule_rundir=self.rundir, repo_root=REPO_ROOT, env=env)
        # Assert
        assert "scitexification" in m["skills"]


class TestMain(_Harness):
    def test_main_returns_zero_with_repo(self):
        # Arrange
        _init_git_repo(self.repo)
        # Act
        rc = MOD.main(self._argv(self.repo))
        # Assert
        assert rc == 0

    def test_main_status_says_manifest_written(self):
        # Arrange
        _init_git_repo(self.repo)
        MOD.main(self._argv(self.repo))
        # Act
        status = (self.out_dir / "run_manifest_status.txt").read_text()
        # Assert
        assert "manifest_written" in status

    def test_main_non_git_repo_returns_zero(self):
        # Arrange
        argv = self._argv(self.tmp / "nope")
        # Act
        rc = MOD.main(argv)
        # Assert
        assert rc == 0

    def test_main_non_git_writes_status_file(self):
        # Arrange
        MOD.main(self._argv(self.tmp / "nope"))
        # Act
        payload = _load_json(self.out_dir / "run_manifest.json")
        # Assert
        assert payload["harness"]["commit"] is None


if __name__ == "__main__":
    unittest.main()

# EOF
