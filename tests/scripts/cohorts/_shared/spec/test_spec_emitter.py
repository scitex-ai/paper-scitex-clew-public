#!/usr/bin/env python3
"""Tests for scripts/cohorts/_shared/spec/* — the per-capsule spec emitter.

stdlib unittest only (no pytest); the cohort-A/B/C dataset tests follow
the same convention.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from scripts._shared._subenv import child_env


REPO_ROOT = Path(__file__).resolve().parents[5]
SPEC_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "spec"


def _load(name: str):
    # Make sibling modules importable by absolute name within the test load.
    if str(SPEC_DIR) not in sys.path:
        sys.path.insert(0, str(SPEC_DIR))
    spec = importlib.util.spec_from_file_location(name, SPEC_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    # Register before exec so dataclass's __module__ resolution (and
    # any other introspection) sees the module in sys.modules.
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


CFG = _load("_config")
GUARD = _load("_guard")
EMIT = _load("_emit")
GEN = _load("generate")


# ---------------------------------------------------------------------------
# _config
# ---------------------------------------------------------------------------


class TestCohortConfig(unittest.TestCase):
    def test_three_cohorts_registered(self):
        self.assertEqual(set(CFG.COHORTS.keys()), {"A", "B", "C"})

    def test_get_cohort_case_insensitive(self):
        self.assertEqual(CFG.get_cohort("a").letter, "A")
        self.assertEqual(CFG.get_cohort("B").letter, "B")
        self.assertEqual(CFG.get_cohort(" c ").letter, "C")

    def test_get_cohort_unknown_raises(self):
        with self.assertRaises(ValueError):
            CFG.get_cohort("Z")

    def test_capsule_id_pattern_a(self):
        a = CFG.get_cohort("A")
        CFG.validate_capsule_id(a, "capsule-001")
        with self.assertRaises(ValueError):
            CFG.validate_capsule_id(a, "capsule-12")  # too few digits
        with self.assertRaises(ValueError):
            CFG.validate_capsule_id(a, "capsule-7038571")  # pre-for_solver 7-digit
        with self.assertRaises(ValueError):
            CFG.validate_capsule_id(a, "bix-01")  # wrong cohort shape

    def test_capsule_id_pattern_b(self):
        b = CFG.get_cohort("B")
        CFG.validate_capsule_id(b, "capsule-001")
        CFG.validate_capsule_id(b, "capsule-099")
        with self.assertRaises(ValueError):
            CFG.validate_capsule_id(b, "capsule-1")  # missing zero-pad
        with self.assertRaises(ValueError):
            # Regression for 7dad3c2: the old ^bix-\d{2}$ pattern rejected the
            # materialized capsule-NNN ids that for_solver actually ships.
            CFG.validate_capsule_id(b, "bix-01")

    def test_capsule_id_pattern_c(self):
        c = CFG.get_cohort("C")
        CFG.validate_capsule_id(c, "capsule-001")
        with self.assertRaises(ValueError):
            CFG.validate_capsule_id(c, "capsule-1")
        with self.assertRaises(ValueError):
            # Regression for 573c9fd: for_solver holds capsule-001..099, not
            # the pre-migration problem-NN ids.
            CFG.validate_capsule_id(c, "problem-01")


# ---------------------------------------------------------------------------
# _guard
# ---------------------------------------------------------------------------


class TestMountDiscipline(unittest.TestCase):
    def test_clean_paths_pass(self):
        GUARD.assert_safe_bind(
            "capsule",
            "/work/data/cohort_a_corebench/src/inputs_extracted/input-7038571",
        )
        GUARD.assert_safe_bind(
            "questions",
            "/work/data/cohort_a_corebench/src/benchmark",
        )
        GUARD.assert_safe_bind(
            "prompts",
            "/work/scripts/cohorts/_shared/prompts",
        )
        GUARD.assert_safe_bind("workdir", "/work/runs/cohort_a/input-7038571")

    def test_oracles_path_rejected(self):
        for bad in [
            "/home/ywatanabe/.scitex/oracles/cohort_a_corebench/dataset/core_train.json",
            "/work/data/oracles/cohort_a.json",
            "/tmp/oracle/answer.json",
            "/work/score.json",
            "/work/results/score_summary.json",
            "/work/runs/ground_truth.txt",
            "/work/answer_key.csv",
        ]:
            with self.subTest(bad=bad):
                with self.assertRaises(GUARD.MountDisciplineError):
                    GUARD.assert_safe_bind("test", bad)

    def test_assert_safe_bind_set_aggregates(self):
        # Mix of clean + dirty — should fail on the dirty one.
        with self.assertRaises(GUARD.MountDisciplineError):
            GUARD.assert_safe_bind_set(
                {
                    "capsule": "/work/data/cohort_a_corebench/src/inputs_extracted/x",
                    "questions": "/home/x/.scitex/oracles/cohort_a/",  # bad
                }
            )


# ---------------------------------------------------------------------------
# _emit (build_spec)
# ---------------------------------------------------------------------------


class _SpecHarness(unittest.TestCase):
    """Real fixtures (no mocks): tmp repo tree + tmp SIF stub + real prompt
    template inlined in setUp.
    """

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmpdir.name) / "repo"
        # Minimal repo layout the emitter expects.
        for rel in [
            "data/cohort_a_corebench/src/inputs_extracted/input-7038571",
            "data/cohort_a_corebench/src/benchmark",
            "data/cohort_b_bixbench/src/inputs_extracted/bix-01",
            "data/cohort_b_bixbench/src/benchmark",
            "data/cohort_c_biomysterybench/src/inputs_extracted/problem-01",
            "data/cohort_c_biomysterybench/src/benchmark",
            "scripts/cohorts/_shared/prompts",
            "runs/cohort_a",
            "runs/cohort_b",
            "runs/cohort_c",
        ]:
            (self.repo / rel).mkdir(parents=True, exist_ok=True)
        # Place a stub SIF (just a file; the emitter doesn't read it).
        self.sif = self.repo / "stub.sif"
        self.sif.write_text("")
        # Real prompt template — small but with all the placeholders.
        self.prompt_tmpl = (
            "CTX: capsule={{CAPSULE_ID}} cohort={{COHORT}} "
            "bench={{BENCHMARK}}\n"
            "FILES:\n{{QUESTION_FILES_BLOCK}}\n"
            "END\n"
        )

    def tearDown(self):
        self.tmpdir.cleanup()


class TestBuildSpec(_SpecHarness):
    def _build(self, cohort_letter: str, capsule_id: str):
        cohort = CFG.get_cohort(cohort_letter)
        return EMIT.build_spec(
            cohort=cohort,
            capsule_id=capsule_id,
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs" / f"cohort_{cohort.letter.lower()}",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            claude_model="haiku",
        )

    def _build_arm(self, cohort_letter: str, capsule_id: str, arm: str):
        cohort = CFG.get_cohort(cohort_letter)
        return EMIT.build_spec(
            cohort=cohort,
            capsule_id=capsule_id,
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs" / f"cohort_{cohort.letter.lower()}",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            arm=arm,
            claude_model="haiku",
        )

    def test_agent_name_is_arm_aware(self):
        # Default arm is scitex; the plain arm gets a DISTINCT name so
        # the two arms never share SAC state.db / /state/<name>/ / creds
        # when run concurrently on Spartan (first full cohort-A wave
        # 2026-07-02 collision).
        _, scitex_name = self._build_arm("A", "capsule-001", "scitex")
        _, plain_name = self._build_arm("A", "capsule-001", "plain")
        self.assertEqual(scitex_name, "clew-cohort-a-scitex-capsule-001")
        self.assertEqual(plain_name, "clew-cohort-a-plain-capsule-001")
        self.assertNotEqual(scitex_name, plain_name)
        # Default (no arm passed) matches the scitex arm.
        _, default_name = self._build("A", "capsule-001")
        self.assertEqual(default_name, scitex_name)

    def test_scitex_arm_requests_the_treatment_skill(self):
        # Arrange
        arm = "scitex"
        # Act
        spec, _ = self._build_arm("A", "capsule-001", arm)
        # Assert
        assert spec["spec"]["claude"]["skills"] == ["scitexification"]

    def test_plain_arm_requests_no_skill(self):
        # Arrange: the no-skill BASELINE. Until 2026-07-28 this line was the
        # hardcoded literal ["scitexification"] with no arm conditional, so
        # the baseline carried the very skill the experiment measures — a
        # contaminated control.
        arm = "plain"
        # Act
        spec, _ = self._build_arm("A", "capsule-001", arm)
        # Assert
        assert spec["spec"]["claude"]["skills"] == []

    def test_plain_arm_emits_skills_key_explicitly(self):
        # Arrange: emitted (not omitted), so the opt-out is visible in the
        # artefact and assertable offline — the run-start check distinguishes
        # "declared none" from "declared nothing".
        arm = "plain"
        # Act
        spec, _ = self._build_arm("A", "capsule-001", arm)
        # Assert
        assert "skills" in spec["spec"]["claude"]

    def test_unknown_arm_refuses_to_default_to_the_treatment(self):
        # Arrange: silently defaulting an unknown arm to the treatment set is
        # the failure mode the arm gate exists to prevent.
        bad_arm = "sciteX-typo"
        raised = None
        # Act
        try:
            self._build_arm("A", "capsule-001", bad_arm)
        except ValueError as exc:
            raised = exc
        # Assert
        assert raised is not None

    def test_spec_host_is_hostname_env_not_local(self):
        # Arrange: any cohort-A capsule spec. capsule-001 matches the
        # CURRENT cohort-A id pattern (^capsule-\d{3}$) — most sibling
        # tests still carry pre-pattern-change 7-digit fixture ids and
        # fail at validate_capsule_id (suite rot, carded separately).
        spec, _ = self._build("A", "capsule-001")
        # Act
        host = spec["spec"]["host"]
        # Assert: literal "local" is rejected fail-loud by sac >=0.21.13;
        # the sac-prescribed portable form is ${HOSTNAME}, resolved at
        # load on the launching compute node (works on 0.21.9 too).
        assert host == "${HOSTNAME}"

    def test_cohort_a_spec_shape(self):
        spec, name = self._build("A", "capsule-001")
        self.assertEqual(name, "clew-cohort-a-scitex-capsule-001")
        self.assertEqual(spec["apiVersion"], "scitex-agent-container/v3")
        self.assertEqual(spec["kind"], "Agent")
        self.assertEqual(spec["metadata"]["labels"]["cohort"], "A")
        self.assertEqual(spec["metadata"]["labels"]["capsule"], "capsule-001")
        ap = spec["spec"]["apptainer"]
        self.assertEqual(ap["image"], str(self.sif.resolve()))
        self.assertEqual(ap["relaxed"], False)
        # 6 binds (updated 2026-11-18: the for_solver layout carries
        # task.jsonl INSIDE the capsule, so the /questions bind is gone;
        # the workdir identity bind and the sessions bind (f814491) were
        # added): input, prompts, workdir, workdir identity, the /opt/tmp
        # host-disk bind (#112), sessions.
        wd = str(self.repo / "runs/cohort_a/capsule-001")
        self.assertEqual(
            [b.replace(str(self.repo), "R") for b in ap["binds"]],
            [
                "R/.scitex/dataset/ai-for-science/corebench/for_solver/capsule-001:/input:ro",
                "R/scripts/cohorts/_shared/prompts:/prompts:ro",
                "R/runs/cohort_a/capsule-001:/workdir",
                f"{wd}:{wd}:rw".replace(str(self.repo), "R"),
                "R/runs/cohort_a/capsule-001/.opt-tmp:/opt/tmp:rw",
                "R/runs/cohort_a/capsule-001/sessions:/home/agent/.claude/projects:rw",
            ],
        )
        # claude.model is haiku per request
        self.assertEqual(spec["spec"]["claude"]["model"], "haiku")
        # startup_prompts has one stamped mission (the agent prompt
        # belongs in startup_prompts, NOT startup_commands — putting
        # the mission text into startup_commands sends it through
        # bash and dies with "command not found"; verified live
        # 2026-06-03 with capsule-0201225)
        prompts = spec["spec"]["startup_prompts"]
        self.assertEqual(len(prompts), 1)
        self.assertIn("capsule-001", prompts[0])
        self.assertIn("CORE-Bench", prompts[0])
        # No unsubstituted placeholders
        self.assertNotIn("{{", prompts[0])
        # startup_commands must NOT carry the mission (defensive pin):
        # if anything ends up there it would be a shell-execed script,
        # which would re-introduce the "command not found" FATAL.
        # (SAC 0.39.3 requires the key explicitly; it must stay empty.)
        self.assertEqual(spec["spec"]["startup_commands"], [])

    # Updated 2026-11-18: every cohort is on the for_solver layout
    # (capsule-NNN ids, 573c9fd / 7dad3c2 / f814491) whose task lives in
    # the capsule's own task.jsonl; the shared /questions bind and its
    # questions.json(l) files are gone (questions_dir_rel=None), so the
    # prompt's question block points at /input/task.jsonl.
    def test_cohort_b_spec_points_at_capsule_task_jsonl(self):
        spec, _ = self._build("B", "capsule-001")
        prompt = spec["spec"]["startup_prompts"][0]
        self.assertIn("/input/task.jsonl", prompt)
        self.assertIn("BixBench", prompt)

    def test_cohort_c_spec_points_at_capsule_task_jsonl(self):
        spec, _ = self._build("C", "capsule-001")
        prompt = spec["spec"]["startup_prompts"][0]
        self.assertIn("/input/task.jsonl", prompt)
        self.assertIn("BioMysteryBench", prompt)

    def test_cohort_a_question_block_points_at_capsule_task_jsonl(self):
        """No /questions bind and no questions file: the block names the
        capsule's own task.jsonl."""
        spec, _ = self._build("A", "capsule-001")
        prompt = spec["spec"]["startup_prompts"][0]
        self.assertIn("/input/task.jsonl", prompt)
        self.assertNotIn("/questions/", prompt)

    def test_oracle_in_repo_root_is_rejected(self):
        bad_repo = self.repo.parent / "oracles"  # contains "oracles"
        bad_repo.mkdir(parents=True, exist_ok=True)
        cohort = CFG.get_cohort("A")
        with self.assertRaises(GUARD.MountDisciplineError):
            EMIT.build_spec(
                cohort=cohort,
                capsule_id="capsule-001",
                repo_root=bad_repo,
                sif_path=self.sif,
                runs_root=bad_repo / "runs",
                prompts_dir=bad_repo / "prompts",
                prompt_tmpl=self.prompt_tmpl,
            )

    def test_invalid_capsule_id_rejected(self):
        cohort = CFG.get_cohort("A")
        with self.assertRaises(ValueError):
            EMIT.build_spec(
                cohort=cohort,
                capsule_id="not-a-capsule",
                repo_root=self.repo,
                sif_path=self.sif,
                runs_root=self.repo / "runs/cohort_a",
                prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
                prompt_tmpl=self.prompt_tmpl,
            )

    def test_a2a_port_optional(self):
        # Updated 2026-11-18: the emitter now ALWAYS emits ``a2a`` — by
        # default ``{port: null}`` (sidecar disabled: a one-shot solver has
        # no inbound turns and a leaked auto-port collided on re-runs; see
        # _emit.py). An explicit port still emits it.
        spec, _ = self._build("A", "capsule-001")
        # host: written explicitly at SAC's default (SAC 0.39.3 ruling).
        self.assertEqual(spec["spec"]["a2a"], {"port": None, "host": "127.0.0.1"})
        # Explicit port emits it.
        cohort = CFG.get_cohort("A")
        spec2, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            a2a_port=8901,
        )
        self.assertEqual(spec2["spec"]["a2a"]["port"], 8901)

    # Updated 2026-11-18: SAC removed ``spec.access`` (2026-06-23: "whatever
    # binds lists is exactly what mounts"), so the emitter no longer emits
    # it; capsule isolation is the restricted bind set (_binds.py, asserted
    # by test_cohort_a_spec_shape). The ``access`` argument is accepted for
    # CLI back-compat only. Placement/lifecycle keys (host/health/restart,
    # REQUIRED by SAC >= 0.21.12) now lead the spec block.
    def test_default_emits_runtime_tui(self):
        spec, _ = self._build("A", "capsule-001")
        self.assertEqual(spec["spec"]["runtime"], "tui")

    def test_access_is_not_emitted_even_when_passed(self):
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            access="full",
        )
        self.assertNotIn("access", spec["spec"])

    def test_runtime_override_flows_through(self):
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            runtime="claude-agent-sdk",
        )
        self.assertEqual(spec["spec"]["runtime"], "claude-agent-sdk")

    def test_placement_keys_lead_the_spec_block(self):
        spec, _ = self._build("A", "capsule-001")
        self.assertEqual(list(spec["spec"])[:3], ["host", "health", "restart"])

    def test_runtime_yaml_roundtrip(self):
        spec, _ = self._build("A", "capsule-001")
        import yaml

        parsed = yaml.safe_load(EMIT.emit_yaml(spec))
        self.assertEqual(parsed["spec"]["runtime"], "tui")

    def test_no_channels_default_writes_sac_default(self):
        """Default behaviour: ``channels`` is written at SAC's default (an
        empty list; SAC 0.39.3 rejects an omitted field) and, unlike
        ``no_channels=True``, WITHOUT the ``sac-builtin: off`` opt-out
        label, so SAC still adds its builtin control-plane channel.
        """
        spec, _ = self._build("A", "capsule-001")
        self.assertEqual(spec["spec"]["claude"]["channels"], [])
        self.assertNotIn("sac-builtin", spec["metadata"]["labels"])

    def test_no_channels_flag_emits_explicit_empty_list(self):
        """With ``no_channels=True``: ``spec.claude.channels: []`` is
        emitted explicitly. This is the Spartan SLURM-array stopgap —
        the server:sac bus token isn't valid on Spartan compute, and a
        future SAC default change could regress an absent-key spec to
        a non-empty fleet of channels (silent push failures). Pinning
        to ``[]`` makes the lockout part of the spec contract.
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            no_channels=True,
        )
        self.assertIn("channels", spec["spec"]["claude"])
        self.assertEqual(spec["spec"]["claude"]["channels"], [])

    def test_engine_unset_omits_provider_block(self):
        """Default: no ``provider`` key under spec.claude. The agent
        runs under SAC's OAuth path against Anthropic, unchanged from
        prior behaviour. Backwards-compat invariant for every existing
        user of the spec emitter.
        """
        spec, _ = self._build("A", "capsule-001")
        # SAC 0.39.3 requires the key explicitly; null = no provider.
        self.assertIsNone(spec["spec"]["claude"]["provider"])

    def test_engine_set_emits_provider_block(self):
        """``engine_url`` set: SAC v0.21.0 ProviderSpec block emitted
        with ``base_url`` populated and ``auth_token_env`` defaulted
        to ``CLEW_VLLM_TOKEN``. SAC then injects ANTHROPIC_BASE_URL +
        bridges $CLEW_VLLM_TOKEN -> ANTHROPIC_API_KEY at start.
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            engine_url="http://spartan-gpgpu011:4000",
        )
        provider = spec["spec"]["claude"]["provider"]
        self.assertEqual(provider["base_url"], "http://spartan-gpgpu011:4000")
        self.assertEqual(provider["auth_token_env"], "CLEW_VLLM_TOKEN")

    def test_engine_custom_auth_token_env(self):
        """A non-default ``auth_token_env`` name flows through. Lets
        the operator point at e.g. ``DEEPSEEK_API_KEY`` without
        retraining the SAC env discipline.
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            engine_url="https://api.deepseek.com/anthropic",
            auth_token_env="DEEPSEEK_API_KEY",
        )
        provider = spec["spec"]["claude"]["provider"]
        self.assertEqual(
            provider["base_url"],
            "https://api.deepseek.com/anthropic",
        )
        self.assertEqual(provider["auth_token_env"], "DEEPSEEK_API_KEY")

    def test_engine_with_qwen_model_and_no_channels_combo(self):
        """The Spartan production combo: provider block + Qwen36 model
        + channels lockout, all in one spec.claude block. This is the
        full Spartan-launch shape; verify all three coexist without
        either overwriting the other.
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            claude_model="qwen36-35b-a3b",
            engine_url="http://spartan-gpgpu011:4000",
            no_channels=True,
        )
        claude = spec["spec"]["claude"]
        self.assertEqual(claude["model"], "qwen36-35b-a3b")
        self.assertEqual(claude["channels"], [])
        self.assertEqual(
            claude["provider"]["base_url"],
            "http://spartan-gpgpu011:4000",
        )

    def test_engine_yaml_roundtrip(self):
        """``yaml.safe_load`` must round-trip the provider block."""
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            engine_url="http://spartan-gpgpu011:4000",
        )
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not available for roundtrip check")
        parsed = yaml.safe_load(rendered)
        self.assertEqual(
            parsed["spec"]["claude"]["provider"]["base_url"],
            "http://spartan-gpgpu011:4000",
        )

    def test_no_channels_yaml_roundtrip(self):
        """Belt-and-suspenders: the emitted YAML must parse back to
        the same ``channels: []`` after ``yaml.safe_load`` — guards
        against any quirk of the stdlib YAML fallback or PyYAML's
        empty-list rendering (``[]`` vs ``\\n`` indented form).
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            no_channels=True,
        )
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not available for roundtrip check")
        parsed = yaml.safe_load(rendered)
        self.assertEqual(parsed["spec"]["claude"]["channels"], [])
        # Sanity: the channels: [] line is visible in the rendered text
        # too, not just hidden as a dataclass default during parsing.
        self.assertIn("channels", rendered)

    # ------------------------------------------------------------------
    # M2 stall mitigations — per-response output cap + autonomous max_turns
    # (operator brief msg cdaaeae9, 2026-06-06). The defaults mirror the
    # v0 honor runner (scripts/clew_real_runner.py) and the explicit
    # SAC v0.21 schema fields:
    #   - apptainer.env survives --cleanenv (ApptainerSpec.env)
    #   - autonomous.{enabled,drive_until,max_turns,kick_text} is
    #     threaded into the runner (AutonomousSpec) via
    #     _apptainer_inner_argv._agent_runner_argv -> --autonomous-*
    #     CLI flags on the inner runner.
    # ------------------------------------------------------------------

    def test_default_emits_max_output_tokens_via_apptainer_env(self):
        """Default: CLAUDE_CODE_MAX_OUTPUT_TOKENS=8192 is present in
        spec.apptainer.env so apptainer's --env passthrough survives
        --cleanenv. Without this the var is stripped before the SDK
        starts and the per-response token cap is implicitly unlimited
        (stall-prone on 131k YaRN models)."""
        spec, _ = self._build("A", "capsule-001")
        ap = spec["spec"]["apptainer"]
        self.assertIn("env", ap, "apptainer.env missing (default cap not emitted)")
        self.assertEqual(
            ap["env"].get("CLAUDE_CODE_MAX_OUTPUT_TOKENS"),
            "8192",
        )

    def test_max_output_tokens_override(self):
        """Custom max_output_tokens flows through as a string under
        apptainer.env. SAC's ApptainerSpec.env is ``dict[str, str]``
        (config/_types.py:141) so the value MUST be coerced to str —
        emitting an int would round-trip cleanly through PyYAML but
        SAC's parser type-checks the env dict.
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            max_output_tokens=4096,
        )
        ap = spec["spec"]["apptainer"]
        self.assertEqual(
            ap["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"],
            "4096",
        )

    def test_max_output_tokens_none_omits_apptainer_env(self):
        """Passing None suppresses the env block entirely so the YAML
        stays minimal for the explicit "no cap" debug case.
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            max_output_tokens=None,
        )
        ap = spec["spec"]["apptainer"]
        # max_output_tokens=None suppresses the CLAUDE_CODE_MAX_OUTPUT_TOKENS
        # cap. The env block is no longer empty in this case because T1
        # (TMPDIR=/opt/tmp, #112) is unconditional — assert the cap key is
        # absent rather than the whole block.
        self.assertIn("env", ap)
        self.assertNotIn("CLAUDE_CODE_MAX_OUTPUT_TOKENS", ap["env"])
        self.assertEqual(ap["env"].get("TMPDIR"), "/opt/tmp")

    def test_default_emits_autonomous_block(self):
        """Default: spec.autonomous with enabled=true, max_turns=60,
        drive_until='DONE'. SAC's _apptainer_inner_argv translates this
        to --autonomous-enabled / --autonomous-max-turns 60 / --autonomous-
        drive-until DONE / --autonomous-kick-text on the inner runner.
        """
        spec, _ = self._build("A", "capsule-001")
        self.assertIn("autonomous", spec["spec"])
        auto = spec["spec"]["autonomous"]
        self.assertTrue(auto["enabled"])
        self.assertEqual(auto["max_turns"], 60)
        self.assertEqual(auto["drive_until"], "DONE")
        self.assertIn("Continue", auto["kick_text"])
        self.assertIn("DONE", auto["kick_text"])

    def test_max_turns_override(self):
        """Custom max_turns flows through to spec.autonomous.max_turns
        and is emitted as an int (SAC's AutonomousSpec.max_turns is
        ``int``; config/_types.py:234).
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            max_turns=30,
        )
        self.assertEqual(spec["spec"]["autonomous"]["max_turns"], 30)

    def test_max_turns_none_omits_autonomous_block(self):
        """Passing None suppresses the turn cap and drive_until so SAC
        falls back to its default unconstrained drive-until-natural-
        completion behaviour (explicit opt-out path).
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            max_turns=None,
        )
        # Only SAC's required idle-kick default remains (SAC 0.39.3 rejects
        # an omitted spec.autonomous): no turn cap, no drive_until token.
        self.assertEqual(spec["spec"]["autonomous"], {"idle_kick_after_s": 120})

    def test_stall_mitigations_yaml_roundtrip(self):
        """Belt-and-suspenders: both caps round-trip through
        ``yaml.safe_load`` so the emitted YAML actually parses back to
        the same shape SAC will see (guards against a fallback-
        serializer quirk and against the YAML emitter re-serializing
        the string "8192" as the int 8192 in a way that SAC's env-dict
        type check would reject).
        """
        spec, _ = self._build("A", "capsule-001")
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not available for roundtrip check")
        parsed = yaml.safe_load(rendered)
        # apptainer.env survives
        self.assertEqual(
            parsed["spec"]["apptainer"]["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"],
            "8192",
        )
        # autonomous survives with the right shape
        auto = parsed["spec"]["autonomous"]
        self.assertTrue(auto["enabled"])
        self.assertEqual(auto["max_turns"], 60)
        self.assertEqual(auto["drive_until"], "DONE")
        # Visible in the raw text too (not just hidden by parser
        # tolerance of absent keys with dataclass defaults).
        self.assertIn("CLAUDE_CODE_MAX_OUTPUT_TOKENS", rendered)
        self.assertIn("autonomous", rendered)
        self.assertIn("max_turns", rendered)


# ---------------------------------------------------------------------------
# host_sac_src — bind-overlay editable sac on top of SIF venv
#
# Standard Spartan cohort wiring (lead msg 6e615462f5bd, 2026-06-05): the
# in-SIF sac always runs current host code so any code-only PR landed on
# develop reaches the inner runner without rebuilding the 6.6 GB SIF.
# Bind is APPENDED last (after /workdir) so the cohort-data binds stay
# contiguous at the front for at-a-glance mount-discipline review.
# ---------------------------------------------------------------------------
class TestHostSacSrcBind(_SpecHarness):
    """The host_sac_src overlay: a 5th/6th ro bind that lives on top of
    SIF's /opt/venv-sac/lib/python3.12/site-packages/scitex_agent_container."""

    def _build(self, cohort_letter: str, capsule_id: str, **extra):
        cohort = CFG.get_cohort(cohort_letter)
        return EMIT.build_spec(
            cohort=cohort,
            capsule_id=capsule_id,
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs" / f"cohort_{cohort.letter.lower()}",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            claude_model="haiku",
            **extra,
        )

    def test_default_omits_host_sac_src_bind(self):
        """Back-compat: no host_sac_src arg → no extra bind. The base
        spec is now 5 binds (input, questions, prompts, workdir,
        .opt-tmp from #112) instead of 4."""
        spec, _ = self._build("A", "capsule-001")
        binds = spec["spec"]["apptainer"]["binds"]
        self.assertEqual(len(binds), 6)
        for b in binds:
            self.assertNotIn(
                "/opt/venv-sac/lib/python3.12/site-packages/scitex_agent_container",
                b,
                f"host_sac_src bind leaked into default spec: {b!r}",
            )

    def test_host_sac_src_emits_overlay_bind(self):
        """With host_sac_src=<path>: extra ro bind appended whose
        container target defaults to the canonical sac-base/sac-scitex
        Python-3.12 venv layout."""
        cohort = CFG.get_cohort("A")
        host_src = Path(
            "/data/gpfs/projects/punim0264/ywatanabe/"
            "scitex-agent-container/src/scitex_agent_container"
        )
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_sac_src=host_src,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # 6 = 6 base binds (incl. .opt-tmp #112 and the sessions bind, f814491) + the
        # host_sac_src overlay appended last.
        self.assertEqual(len(binds), 7)
        # The overlay must be the LAST bind so the cohort-data binds
        # stay contiguous at the front for at-a-glance review.
        overlay = binds[-1]
        self.assertEqual(
            overlay,
            f"{host_src}:/opt/venv-sac/lib/python3.12/site-packages/"
            "scitex_agent_container:ro",
        )

    def test_host_sac_src_with_workdir_example_appends_after(self):
        """When /workdir-example is also bound, host_sac_src still
        lands last — order: capsule, questions, prompts,
        workdir-example, workdir, host_sac_src."""
        cohort = CFG.get_cohort("A")
        host_src = Path("/data/gpfs/sac/src/scitex_agent_container")
        workdir_example = self.repo / "data/cohort_a_corebench/example"
        workdir_example.mkdir(parents=True, exist_ok=True)
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            workdir_example_dir=workdir_example,
            host_sac_src=host_src,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # 8 (updated 2026-11-18: no /questions bind on the for_solver
        # layout): capsule, prompts, workdir-example, workdir, workdir
        # identity, .opt-tmp (#112), sessions, host_sac_src.
        self.assertEqual(len(binds), 8)
        self.assertTrue(binds[2].endswith(":/workdir-example:ro"))
        self.assertTrue(binds[3].endswith(":/workdir"))
        self.assertTrue(binds[5].endswith("/.opt-tmp:/opt/tmp:rw"))
        self.assertEqual(
            binds[7],
            f"{host_src}:/opt/venv-sac/lib/python3.12/site-packages/"
            "scitex_agent_container:ro",
        )

    def test_host_sac_target_override(self):
        """Custom container-side target survives the bind emission —
        for SIF rebuilds on a non-3.12 Python (e.g. 3.13 future)."""
        cohort = CFG.get_cohort("A")
        host_src = Path("/data/sac/src/scitex_agent_container")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_sac_src=host_src,
            host_sac_target="/opt/venv-sac/lib/python3.13/site-packages/scitex_agent_container",
        )
        overlay = spec["spec"]["apptainer"]["binds"][-1]
        self.assertEqual(
            overlay,
            f"{host_src}:/opt/venv-sac/lib/python3.13/"
            "site-packages/scitex_agent_container:ro",
        )

    def test_host_sac_src_subject_to_mount_discipline(self):
        """The new bind goes through assert_safe_bind_set with the
        other source binds — an oracle-shaped host_sac_src path must
        be rejected by the guard, same as any other bind source."""
        cohort = CFG.get_cohort("A")
        with self.assertRaises(GUARD.MountDisciplineError):
            EMIT.build_spec(
                cohort=cohort,
                capsule_id="capsule-001",
                repo_root=self.repo,
                sif_path=self.sif,
                runs_root=self.repo / "runs/cohort_a",
                prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
                prompt_tmpl=self.prompt_tmpl,
                host_sac_src=Path("/opt/oracles/sac/scitex_agent_container"),
            )

    def test_host_sac_src_yaml_roundtrip(self):
        """The new bind survives ``yaml.safe_load`` so the emitted YAML
        actually parses back to a 5-bind list SAC will accept."""
        cohort = CFG.get_cohort("A")
        host_src = Path(
            "/data/gpfs/projects/punim0264/ywatanabe/"
            "scitex-agent-container/src/scitex_agent_container"
        )
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_sac_src=host_src,
        )
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not available for roundtrip check")
        parsed = yaml.safe_load(rendered)
        binds = parsed["spec"]["apptainer"]["binds"]
        # 6 = 6 base binds (incl. .opt-tmp #112 + sessions f814491) + host_sac_src overlay.
        self.assertEqual(len(binds), 7)
        self.assertTrue(
            any(
                str(host_src) in b
                and "/opt/venv-sac/lib/python3.12/site-packages/scitex_agent_container"
                in b
                and b.endswith(":ro")
                for b in binds
            )
        )


class TestGenerateCliHostSacSrc(unittest.TestCase):
    """CLI-level: --host-sac-src flag + env fallback both produce the
    extra bind in the rendered spec.yaml. End-to-end check that the
    plumb through main() is intact."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        for rel in [
            "data/cohort_a_corebench/src/inputs_extracted/input-7038571",
            "data/cohort_a_corebench/src/benchmark",
            "scripts/cohorts/_shared/prompts",
            "runs/cohort_a",
        ]:
            (self.repo / rel).mkdir(parents=True, exist_ok=True)
        prompt_tmpl_path = self.repo / "scripts/cohorts/_shared/prompt.tmpl"
        prompt_tmpl_path.write_text(
            "capsule={{CAPSULE_ID}} cohort={{COHORT}} "
            "bench={{BENCHMARK}}\n{{QUESTION_FILES_BLOCK}}\n"
        )
        self.sif = Path(self.tmp.name) / "fake.sif"
        self.sif.write_bytes(b"\x00")

    def _run_generate(self, extra_args, env_overrides=None):
        import subprocess

        out_dir = Path(self.tmp.name) / "agents"
        env = child_env()
        if env_overrides:
            env.update(env_overrides)
        argv = (
            [
                sys.executable,  # the test interpreter (the pinned test env), not the solver image venv
                str(SPEC_DIR / "generate.py"),
                "--cohort",
                "A",
                "--capsule",
                "capsule-001",
                "--repo-root",
                str(self.repo),
                "--sif",
                str(self.sif),
                "--out-dir",
                str(out_dir),
            ]
            + extra_args
        )
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env)
        return r, out_dir / "clew-cohort-a-scitex-capsule-001" / "spec.yaml"

    def test_cli_flag_emits_overlay_bind(self):
        host_src = (
            "/data/gpfs/projects/punim0264/ywatanabe/"
            "scitex-agent-container/src/scitex_agent_container"
        )
        r, spec_yaml = self._run_generate(["--host-sac-src", host_src])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(host_src, text)
        self.assertIn(
            "/opt/venv-sac/lib/python3.12/site-packages/scitex_agent_container",
            text,
        )

    def test_env_fallback_emits_overlay_bind(self):
        host_src = (
            "/data/gpfs/projects/punim0264/ywatanabe/"
            "scitex-agent-container/src/scitex_agent_container"
        )
        r, spec_yaml = self._run_generate(
            [],
            env_overrides={"PAPER_SCITEX_CLEW_HOST_SAC_SRC": host_src},
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(host_src, text)

    def test_cli_flag_wins_over_env(self):
        env_src = "/env/path/scitex_agent_container"
        cli_src = "/cli/path/scitex_agent_container"
        r, spec_yaml = self._run_generate(
            ["--host-sac-src", cli_src],
            env_overrides={"PAPER_SCITEX_CLEW_HOST_SAC_SRC": env_src},
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(cli_src, text)
        self.assertNotIn(env_src, text)

    def test_neither_omits_overlay_bind(self):
        """Back-compat: no flag, no env → no overlay bind in the YAML."""
        r, spec_yaml = self._run_generate([])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertNotIn(
            "/opt/venv-sac/lib/python3.12/site-packages/scitex_agent_container",
            text,
        )


# ---------------------------------------------------------------------------
# host_scitex_src + host_scitex_clew_src — bind-overlay editable Python
# packages on top of SIF venv. Parallel to host_sac_src but for the
# scitex + scitex_clew packages the scitex arm needs.
#
# Standard Spartan cohort wiring (lead msg ff6b6953 + SAC owner relay
# 0fe078b0, 2026-06-06): the sac-base.sif workaround for sac-scitex.sif's
# squashfuse_ll FATAL (task #25) requires these binds so the agent's
# `import scitex` / `import scitex_clew` work natively without paying
# the ~30s/input `pip install` cost (v5 derisk observation). Also
# removes pip-network failure mode for the 49-array.
#
# Both binds APPENDED last (after host_sac_src) so all three "host code
# overlay" binds cluster at the end, distinct from cohort-data binds.
# ---------------------------------------------------------------------------
class TestHostScitexSrcBind(_SpecHarness):
    """host_scitex_src overlay: ro bind on top of SIF's
    /opt/venv-sac/lib/python3.12/site-packages/scitex."""

    def test_sessions_bind_is_present_by_name(self):
        """The sessions bind exists, asserted by NAME rather than by count.

        Fourteen assertions in this file pinned the bind list only by its
        LENGTH. When f814491 added the sessions-persistence bind (Claude Code's
        jsonl transcript -> runs/<arm>/<capsule>/sessions/, operator directive
        2026-07-01) every one of them broke with "6 != 5" -- a message that says
        a number changed and nothing about WHICH bind or WHY. A count also
        cannot distinguish "sessions was added" from "sessions was removed and
        something else added", which is the failure mode that matters: losing
        this bind loses post-hoc solver traceability silently.
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        sessions = [b for b in binds if b.endswith(":/home/agent/.claude/projects:rw")]
        self.assertEqual(
            len(sessions), 1, f"expected exactly one sessions bind in {binds}"
        )
        self.assertTrue(
            sessions[0].startswith(
                str(self.repo / "runs/cohort_a/capsule-001/sessions")
            ),
            f"sessions bind must source from the capsule's run dir: {sessions[0]}",
        )

    def test_default_omits_host_scitex_src_bind(self):
        """Back-compat: no host_scitex_src arg → no extra bind."""
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # 6 base binds incl. .opt-tmp (#112) and sessions (f814491); host_scitex_src omitted.
        self.assertEqual(len(binds), 6)
        for b in binds:
            self.assertNotIn(
                "/opt/venv-sac/lib/python3.12/site-packages/scitex",
                b,
                f"host_scitex_src bind leaked into default spec: {b!r}",
            )

    def test_host_scitex_src_emits_overlay_bind(self):
        """With host_scitex_src=<path>: extra ro bind appended whose
        container target defaults to /opt/venv-sac/.../scitex."""
        cohort = CFG.get_cohort("A")
        host_src = Path(
            "/data/gpfs/projects/punim2354/ywatanabe/SciTeX-Code/src/scitex"
        )
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_scitex_src=host_src,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # 6 = 6 base binds (incl. .opt-tmp #112 + sessions f814491) + host_scitex_src.
        self.assertEqual(len(binds), 7)
        overlay = binds[-1]
        self.assertEqual(
            overlay,
            f"{host_src}:/opt/venv-sac/lib/python3.12/site-packages/scitex:ro",
        )

    def test_host_scitex_src_appends_after_host_sac_src(self):
        """When both host_sac_src AND host_scitex_src are set, order
        in the binds list: ...workdir, host_sac_src, host_scitex_src."""
        cohort = CFG.get_cohort("A")
        sac_src = Path("/data/gpfs/sac/src/scitex_agent_container")
        scitex_src = Path("/data/gpfs/SciTeX-Code/src/scitex")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_sac_src=sac_src,
            host_scitex_src=scitex_src,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # 8 = 6 base binds (input, prompts, workdir, workdir identity,
        # .opt-tmp #112, sessions f814491) + host_sac_src + host_scitex_src.
        self.assertEqual(len(binds), 8)
        self.assertTrue(binds[2].endswith(":/workdir"))
        self.assertIn("scitex_agent_container", binds[-2])
        self.assertEqual(
            binds[-1],
            f"{scitex_src}:/opt/venv-sac/lib/python3.12/site-packages/scitex:ro",
        )

    def test_host_scitex_target_override(self):
        """Custom container-side target survives — for SIF rebuilds on
        a non-3.12 Python."""
        cohort = CFG.get_cohort("A")
        host_src = Path("/data/SciTeX-Code/src/scitex")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_scitex_src=host_src,
            host_scitex_target="/opt/venv-sac/lib/python3.13/site-packages/scitex",
        )
        overlay = spec["spec"]["apptainer"]["binds"][-1]
        self.assertEqual(
            overlay,
            f"{host_src}:/opt/venv-sac/lib/python3.13/site-packages/scitex:ro",
        )

    def test_host_scitex_src_subject_to_mount_discipline(self):
        """The new bind goes through assert_safe_bind_set with the other
        source binds — an oracle-shaped host_scitex_src path must be
        rejected by the guard."""
        cohort = CFG.get_cohort("A")
        with self.assertRaises(GUARD.MountDisciplineError):
            EMIT.build_spec(
                cohort=cohort,
                capsule_id="capsule-001",
                repo_root=self.repo,
                sif_path=self.sif,
                runs_root=self.repo / "runs/cohort_a",
                prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
                prompt_tmpl=self.prompt_tmpl,
                host_scitex_src=Path("/opt/oracles/scitex/src/scitex"),
            )

    def test_host_scitex_src_yaml_roundtrip(self):
        """The new bind survives ``yaml.safe_load``."""
        cohort = CFG.get_cohort("A")
        host_src = Path(
            "/data/gpfs/projects/punim2354/ywatanabe/SciTeX-Code/src/scitex"
        )
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_scitex_src=host_src,
        )
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not available for roundtrip check")
        parsed = yaml.safe_load(rendered)
        binds = parsed["spec"]["apptainer"]["binds"]
        # 6 = 6 base (incl. .opt-tmp #112 + sessions f814491) + host_scitex_src overlay.
        self.assertEqual(len(binds), 7)
        self.assertTrue(
            any(
                str(host_src) in b
                and "/opt/venv-sac/lib/python3.12/site-packages/scitex:" in b
                and b.endswith(":ro")
                for b in binds
            )
        )


class TestHostScitexClewSrcBind(_SpecHarness):
    """host_scitex_clew_src overlay: ro bind on top of SIF's
    /opt/venv-sac/lib/python3.12/site-packages/scitex_clew."""

    def test_default_omits_host_scitex_clew_src_bind(self):
        """Back-compat: no host_scitex_clew_src arg → no extra bind."""
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # 6 base binds incl. .opt-tmp (#112) and sessions (f814491); host_scitex_clew_src omitted.
        self.assertEqual(len(binds), 6)
        for b in binds:
            self.assertNotIn(
                "/opt/venv-sac/lib/python3.12/site-packages/scitex_clew",
                b,
                f"host_scitex_clew_src bind leaked into default spec: {b!r}",
            )

    def test_host_scitex_clew_src_emits_overlay_bind(self):
        """With host_scitex_clew_src=<path>: extra ro bind appended."""
        cohort = CFG.get_cohort("A")
        host_src = Path(
            "/data/gpfs/projects/punim0264/ywatanabe/scitex-clew/src/scitex_clew"
        )
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_scitex_clew_src=host_src,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # 6 = 6 base (incl. .opt-tmp #112 + sessions f814491) + host_scitex_clew_src overlay.
        self.assertEqual(len(binds), 7)
        overlay = binds[-1]
        self.assertEqual(
            overlay,
            f"{host_src}:/opt/venv-sac/lib/python3.12/site-packages/scitex_clew:ro",
        )

    def test_all_three_overlays_order(self):
        """host_sac_src + host_scitex_src + host_scitex_clew_src all set:
        order in binds: ...workdir, host_sac_src, host_scitex_src,
        host_scitex_clew_src."""
        cohort = CFG.get_cohort("A")
        sac_src = Path("/data/sac/src/scitex_agent_container")
        scitex_src = Path("/data/SciTeX-Code/src/scitex")
        clew_src = Path("/data/scitex-clew/src/scitex_clew")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_sac_src=sac_src,
            host_scitex_src=scitex_src,
            host_scitex_clew_src=clew_src,
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # 9 = 6 base (input, prompts, workdir, workdir identity, .opt-tmp
        # #112, sessions f814491) + sac + scitex + scitex_clew.
        self.assertEqual(len(binds), 9)
        self.assertTrue(binds[2].endswith(":/workdir"))
        self.assertIn("scitex_agent_container", binds[-3])
        self.assertTrue(
            binds[-2].endswith(":/opt/venv-sac/lib/python3.12/site-packages/scitex:ro")
        )
        self.assertTrue(
            binds[-1].endswith(
                ":/opt/venv-sac/lib/python3.12/site-packages/scitex_clew:ro"
            )
        )

    def test_host_scitex_clew_target_override(self):
        """Custom container-side target survives."""
        cohort = CFG.get_cohort("A")
        host_src = Path("/data/scitex-clew/src/scitex_clew")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_scitex_clew_src=host_src,
            host_scitex_clew_target="/opt/venv-sac/lib/python3.13/site-packages/scitex_clew",
        )
        overlay = spec["spec"]["apptainer"]["binds"][-1]
        self.assertEqual(
            overlay,
            f"{host_src}:/opt/venv-sac/lib/python3.13/site-packages/scitex_clew:ro",
        )

    def test_host_scitex_clew_src_subject_to_mount_discipline(self):
        """Oracle-shaped host_scitex_clew_src must be rejected."""
        cohort = CFG.get_cohort("A")
        with self.assertRaises(GUARD.MountDisciplineError):
            EMIT.build_spec(
                cohort=cohort,
                capsule_id="capsule-001",
                repo_root=self.repo,
                sif_path=self.sif,
                runs_root=self.repo / "runs/cohort_a",
                prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
                prompt_tmpl=self.prompt_tmpl,
                host_scitex_clew_src=Path("/opt/oracles/scitex-clew/src/scitex_clew"),
            )

    def test_host_scitex_clew_src_yaml_roundtrip(self):
        """The new bind survives ``yaml.safe_load``."""
        cohort = CFG.get_cohort("A")
        host_src = Path(
            "/data/gpfs/projects/punim0264/ywatanabe/scitex-clew/src/scitex_clew"
        )
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            host_scitex_clew_src=host_src,
        )
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not available for roundtrip check")
        parsed = yaml.safe_load(rendered)
        binds = parsed["spec"]["apptainer"]["binds"]
        # 6 = 6 base (incl. .opt-tmp #112 + sessions f814491) + host_scitex_clew_src overlay.
        self.assertEqual(len(binds), 7)
        self.assertTrue(
            any(
                str(host_src) in b
                and "/opt/venv-sac/lib/python3.12/site-packages/scitex_clew:" in b
                and b.endswith(":ro")
                for b in binds
            )
        )


class TestGenerateCliHostScitexSrc(unittest.TestCase):
    """CLI-level for --host-scitex-src + --host-scitex-clew-src: both
    flags emit overlay binds; env fallbacks honored; CLI > env priority.
    Combined into one class because the two flags behave identically and
    duplicating the harness adds no signal."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        for rel in [
            "data/cohort_a_corebench/src/inputs_extracted/input-7038571",
            "data/cohort_a_corebench/src/benchmark",
            "scripts/cohorts/_shared/prompts",
            "runs/cohort_a",
        ]:
            (self.repo / rel).mkdir(parents=True, exist_ok=True)
        prompt_tmpl_path = self.repo / "scripts/cohorts/_shared/prompt.tmpl"
        prompt_tmpl_path.write_text(
            "capsule={{CAPSULE_ID}} cohort={{COHORT}} "
            "bench={{BENCHMARK}}\n{{QUESTION_FILES_BLOCK}}\n"
        )
        self.sif = Path(self.tmp.name) / "fake.sif"
        self.sif.write_bytes(b"\x00")

    def _run_generate(self, extra_args, env_overrides=None):
        import subprocess

        out_dir = Path(self.tmp.name) / "agents"
        env = child_env()
        if env_overrides:
            env.update(env_overrides)
        argv = (
            [
                sys.executable,  # the test interpreter (the pinned test env), not the solver image venv
                str(SPEC_DIR / "generate.py"),
                "--cohort",
                "A",
                "--capsule",
                "capsule-001",
                "--repo-root",
                str(self.repo),
                "--sif",
                str(self.sif),
                "--out-dir",
                str(out_dir),
            ]
            + extra_args
        )
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env)
        return r, out_dir / "clew-cohort-a-scitex-capsule-001" / "spec.yaml"

    def test_scitex_cli_flag_emits_overlay_bind(self):
        host_src = "/data/gpfs/projects/punim2354/ywatanabe/SciTeX-Code/src/scitex"
        r, spec_yaml = self._run_generate(["--host-scitex-src", host_src])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(host_src, text)
        self.assertIn(
            "/opt/venv-sac/lib/python3.12/site-packages/scitex:",
            text,
        )

    def test_scitex_clew_cli_flag_emits_overlay_bind(self):
        host_src = "/data/gpfs/projects/punim0264/ywatanabe/scitex-clew/src/scitex_clew"
        r, spec_yaml = self._run_generate(["--host-scitex-clew-src", host_src])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(host_src, text)
        self.assertIn(
            "/opt/venv-sac/lib/python3.12/site-packages/scitex_clew:",
            text,
        )

    def test_scitex_env_fallback_emits_overlay_bind(self):
        host_src = "/data/SciTeX-Code/src/scitex"
        r, spec_yaml = self._run_generate(
            [],
            env_overrides={"PAPER_SCITEX_CLEW_HOST_SCITEX_SRC": host_src},
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(host_src, text)

    def test_scitex_clew_env_fallback_emits_overlay_bind(self):
        host_src = "/data/scitex-clew/src/scitex_clew"
        r, spec_yaml = self._run_generate(
            [],
            env_overrides={"PAPER_SCITEX_CLEW_HOST_SCITEX_CLEW_SRC": host_src},
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(host_src, text)

    def test_scitex_cli_flag_wins_over_env(self):
        env_src = "/env/path/scitex"
        cli_src = "/cli/path/scitex"
        r, spec_yaml = self._run_generate(
            ["--host-scitex-src", cli_src],
            env_overrides={"PAPER_SCITEX_CLEW_HOST_SCITEX_SRC": env_src},
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(cli_src, text)
        self.assertNotIn(env_src, text)

    def test_neither_omits_both_overlay_binds(self):
        """Back-compat: no flags, no env → no scitex/scitex_clew binds."""
        r, spec_yaml = self._run_generate([])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertNotIn(
            "/opt/venv-sac/lib/python3.12/site-packages/scitex:",
            text,
        )
        self.assertNotIn(
            "/opt/venv-sac/lib/python3.12/site-packages/scitex_clew:",
            text,
        )


# ---------------------------------------------------------------------------
# gate_venv — submission-gate container-python venv passthrough.
#
# The cohort-A submission gate CLI (`scitex-dev gate ...`) is invoked
# INSIDE the capsule SIF by clew_submit.py, resolved via PATH and
# overridable by env CLEW_GATE_CLI. The baked SIF scitex-dev predates the
# `gate` subcommand, so bare resolution fails; a working container-python
# gate venv on the host must be (1) bind-mounted ro into the capsule at
# its SAME host path (the bind list is an ALLOWLIST) AND (2) surfaced via
# CLEW_GATE_CLI in the apptainer env (apptainer strips host env). BOTH
# are gated on the new --gate-venv / $CLEW_GATE_VENV launcher knob; UNSET
# is strictly back-compat (no bind, no env).
# ---------------------------------------------------------------------------
class TestGateVenvPassthrough(_SpecHarness):
    """build_spec-level: gate_venv emits the identity ro bind + the
    CLEW_GATE_CLI apptainer env, and omits both when unset.

    Assertions are delta-based (compare against a no-gate build) rather
    than hardcoding a base bind count, so they stay valid across the
    cohort-layout drift that already governs the base bind set.
    """

    GATE_VENV = Path("/data/gpfs/projects/punim0264/ywatanabe/gate-venv-c312")
    CAPSULE = "capsule-001"

    def _build(self, **extra):
        cohort = CFG.get_cohort("A")
        return EMIT.build_spec(
            cohort=cohort,
            capsule_id=self.CAPSULE,
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            **extra,
        )

    def test_default_omits_gate_venv_bind_and_env(self):
        """Back-compat: no gate_venv arg → no gate-venv bind, and no
        CLEW_GATE_CLI key in apptainer.env."""
        spec, _ = self._build()
        binds = spec["spec"]["apptainer"]["binds"]
        for b in binds:
            self.assertNotIn(str(self.GATE_VENV), b)
        self.assertNotIn("CLEW_GATE_CLI", spec["spec"]["apptainer"]["env"])

    def test_gate_venv_emits_identity_bind(self):
        """With gate_venv=<path>: exactly one extra ro bind is appended
        last, and it is the identity bind ``<venv>:<venv>:ro`` (same host
        path both sides so CLEW_GATE_CLI resolves inside the capsule)."""
        base, _ = self._build()
        spec, _ = self._build(gate_venv=self.GATE_VENV)
        binds = spec["spec"]["apptainer"]["binds"]
        self.assertEqual(len(binds), len(base["spec"]["apptainer"]["binds"]) + 1)
        self.assertEqual(binds[-1], f"{self.GATE_VENV}:{self.GATE_VENV}:ro")

    def test_gate_venv_emits_env(self):
        """With gate_venv=<path>: CLEW_GATE_CLI=<venv>/bin/scitex-dev is
        injected into spec.apptainer.env so it survives --cleanenv and
        the in-capsule clew_submit.py resolves the gate to this venv."""
        spec, _ = self._build(gate_venv=self.GATE_VENV)
        env = spec["spec"]["apptainer"]["env"]
        self.assertEqual(
            env["CLEW_GATE_CLI"],
            f"{self.GATE_VENV}/bin/scitex-dev",
        )

    def test_gate_venv_appends_after_host_overlays(self):
        """The gate-venv bind lands last, AFTER the host-code overlays,
        so both clusters stay contiguous at the end and the front
        cohort-data binds are untouched."""
        sac_src = Path("/data/sac/src/scitex_agent_container")
        spec, _ = self._build(host_sac_src=sac_src, gate_venv=self.GATE_VENV)
        binds = spec["spec"]["apptainer"]["binds"]
        self.assertIn("scitex_agent_container", binds[-2])
        self.assertEqual(binds[-1], f"{self.GATE_VENV}:{self.GATE_VENV}:ro")

    def test_gate_venv_subject_to_mount_discipline(self):
        """The gate-venv source goes through assert_safe_bind_set with the
        other bind sources — an oracle-shaped path must be rejected."""
        with self.assertRaises(GUARD.MountDisciplineError):
            self._build(gate_venv=Path("/opt/oracles/gate-venv-c312"))

    def test_gate_venv_yaml_roundtrip(self):
        """Both the bind and the env survive ``yaml.safe_load`` so the
        emitted YAML parses back to exactly what SAC will see."""
        spec, _ = self._build(gate_venv=self.GATE_VENV)
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml  # type: ignore
        except ImportError:
            self.skipTest("PyYAML not available for roundtrip check")
        parsed = yaml.safe_load(rendered)
        binds = parsed["spec"]["apptainer"]["binds"]
        self.assertIn(f"{self.GATE_VENV}:{self.GATE_VENV}:ro", binds)
        self.assertEqual(
            parsed["spec"]["apptainer"]["env"]["CLEW_GATE_CLI"],
            f"{self.GATE_VENV}/bin/scitex-dev",
        )


class TestGenerateCliGateVenv(unittest.TestCase):
    """CLI-level: --gate-venv flag + $CLEW_GATE_VENV env fallback both
    produce the identity ro bind AND the CLEW_GATE_CLI apptainer env in
    the rendered spec.yaml; neither → both absent (back-compat)."""

    GATE_VENV = "/data/gpfs/projects/punim0264/ywatanabe/gate-venv-c312"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        for rel in [
            "data/cohort_a_corebench/src/inputs_extracted/input-7038571",
            "data/cohort_a_corebench/src/benchmark",
            "scripts/cohorts/_shared/prompts",
            "runs/cohort_a",
        ]:
            (self.repo / rel).mkdir(parents=True, exist_ok=True)
        prompt_tmpl_path = self.repo / "scripts/cohorts/_shared/prompt.tmpl"
        prompt_tmpl_path.write_text(
            "capsule={{CAPSULE_ID}} cohort={{COHORT}} "
            "bench={{BENCHMARK}}\n{{QUESTION_FILES_BLOCK}}\n"
        )
        self.sif = Path(self.tmp.name) / "fake.sif"
        self.sif.write_bytes(b"\x00")

    def _run_generate(self, extra_args, env_overrides=None):
        import subprocess

        out_dir = Path(self.tmp.name) / "agents"
        env = child_env()
        if env_overrides:
            env.update(env_overrides)
        argv = (
            [
                sys.executable,  # the test interpreter (the pinned test env), not the solver image venv
                str(SPEC_DIR / "generate.py"),
                "--cohort",
                "A",
                "--capsule",
                "capsule-001",
                "--repo-root",
                str(self.repo),
                "--sif",
                str(self.sif),
                "--out-dir",
                str(out_dir),
            ]
            + extra_args
        )
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env)
        return r, out_dir / "clew-cohort-a-scitex-capsule-001" / "spec.yaml"

    def test_cli_flag_emits_bind_and_env(self):
        r, spec_yaml = self._run_generate(["--gate-venv", self.GATE_VENV])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(f"{self.GATE_VENV}:{self.GATE_VENV}:ro", text)
        self.assertIn(f"CLEW_GATE_CLI: {self.GATE_VENV}/bin/scitex-dev", text)

    def test_env_fallback_emits_bind_and_env(self):
        r, spec_yaml = self._run_generate(
            [], env_overrides={"CLEW_GATE_VENV": self.GATE_VENV}
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(f"{self.GATE_VENV}:{self.GATE_VENV}:ro", text)
        self.assertIn(f"{self.GATE_VENV}/bin/scitex-dev", text)

    def test_cli_flag_wins_over_env(self):
        env_venv = "/env/path/gate-venv"
        cli_venv = "/cli/path/gate-venv"
        r, spec_yaml = self._run_generate(
            ["--gate-venv", cli_venv],
            env_overrides={"CLEW_GATE_VENV": env_venv},
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(cli_venv, text)
        self.assertNotIn(env_venv, text)

    def test_neither_omits_bind_and_env(self):
        """Back-compat: no flag, no env → no gate-venv bind, no
        CLEW_GATE_CLI env in the rendered YAML."""
        r, spec_yaml = self._run_generate([])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertNotIn("CLEW_GATE_CLI", text)
        self.assertNotIn("gate-venv", text)


# ---------------------------------------------------------------------------
# solver_venv — full-scitex-stack ANALYSIS venv passthrough.
#
# The cohort-A solver runs its analysis via Bash `python script.py`, which
# resolves to the SIF's stripped /opt/venv-sac python — it cannot
# `import scitex`, so a solver following the scitexification playbook
# (@stx.session / stx.io / stx.plt) dies at import. A full-scitex-stack
# venv on the host must be (1) bind-mounted ro into the capsule at its SAME
# host path (the bind list is an ALLOWLIST; the venv identity bind ALONE
# suffices for `import scitex` — no broad punim bind, which would breach
# capsule isolation) AND (2) surfaced via SOLVER_PYTHON + PYTHONNOUSERSITE=1
# / PYTHONPATH= / MPLCONFIGDIR in the apptainer env (apptainer strips host
# env). The prompt tells the solver to invoke $SOLVER_PYTHON, so bare
# `python` is left untouched and SAC's own boot python is unaffected. BOTH
# the bind and the env are gated on the new --solver-venv / $CLEW_SOLVER_VENV
# launcher knob; UNSET is strictly back-compat (no bind, no env).
# ---------------------------------------------------------------------------
class TestSolverVenvPassthrough(_SpecHarness):
    """build_spec-level: solver_venv emits the identity ro bind + the
    SOLVER_PYTHON / PYTHONNOUSERSITE / PYTHONPATH / MPLCONFIGDIR apptainer
    env, and omits both when unset.

    Delta-based assertions (compare against a no-solver build) so they stay
    valid across the cohort-layout drift that governs the base bind set.
    """

    SOLVER_VENV = Path("/data/gpfs/projects/punim0264/ywatanabe/solver-venv")
    CAPSULE = "capsule-001"

    def _build(self, **extra):
        cohort = CFG.get_cohort("A")
        return EMIT.build_spec(
            cohort=cohort,
            capsule_id=self.CAPSULE,
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            **extra,
        )

    def test_default_omits_solver_venv_bind_and_env(self):
        """Back-compat: no solver_venv arg → no solver-venv bind, and no
        SOLVER_PYTHON key in apptainer.env."""
        spec, _ = self._build()
        binds = spec["spec"]["apptainer"]["binds"]
        for b in binds:
            self.assertNotIn(str(self.SOLVER_VENV), b)
        self.assertNotIn("SOLVER_PYTHON", spec["spec"]["apptainer"]["env"])

    def test_solver_venv_emits_identity_bind(self):
        """With solver_venv=<path>: exactly one extra ro bind is appended
        last, and it is the identity bind ``<venv>:<venv>:ro`` (same host
        path both sides so SOLVER_PYTHON resolves inside the capsule)."""
        base, _ = self._build()
        spec, _ = self._build(solver_venv=self.SOLVER_VENV)
        binds = spec["spec"]["apptainer"]["binds"]
        self.assertEqual(len(binds), len(base["spec"]["apptainer"]["binds"]) + 1)
        self.assertEqual(binds[-1], f"{self.SOLVER_VENV}:{self.SOLVER_VENV}:ro")

    def test_solver_venv_emits_env(self):
        """With solver_venv=<path>: SOLVER_PYTHON=<venv>/bin/python plus the
        PYTHONNOUSERSITE / PYTHONPATH / MPLCONFIGDIR trio are injected into
        spec.apptainer.env so they survive --cleanenv and the solver's
        analysis python can `import scitex`."""
        spec, _ = self._build(solver_venv=self.SOLVER_VENV)
        env = spec["spec"]["apptainer"]["env"]
        self.assertEqual(env["SOLVER_PYTHON"], f"{self.SOLVER_VENV}/bin/python")
        self.assertEqual(env["PYTHONNOUSERSITE"], "1")
        self.assertEqual(env["PYTHONPATH"], "")
        self.assertEqual(env["MPLCONFIGDIR"], "/workdir/.mplconfig")

    def test_solver_venv_leaves_bare_python_untouched(self):
        """No PATH key is injected — the routing is via SOLVER_PYTHON only,
        so bare `python` (SAC's own boot python) is never rebound."""
        spec, _ = self._build(solver_venv=self.SOLVER_VENV)
        self.assertNotIn("PATH", spec["spec"]["apptainer"]["env"])

    def test_solver_venv_appends_after_host_overlays(self):
        """The solver-venv bind lands last, AFTER the host-code overlays,
        so both clusters stay contiguous at the end and the front
        cohort-data binds are untouched."""
        sac_src = Path("/data/sac/src/scitex_agent_container")
        spec, _ = self._build(host_sac_src=sac_src, solver_venv=self.SOLVER_VENV)
        binds = spec["spec"]["apptainer"]["binds"]
        self.assertIn("scitex_agent_container", binds[-2])
        self.assertEqual(binds[-1], f"{self.SOLVER_VENV}:{self.SOLVER_VENV}:ro")

    def test_solver_and_gate_venv_coexist(self):
        """gate_venv + solver_venv together: two extra binds, solver last
        (appended after gate), and both envs present."""
        gate = Path("/data/gpfs/projects/punim0264/ywatanabe/gate-venv-c312")
        base, _ = self._build()
        spec, _ = self._build(gate_venv=gate, solver_venv=self.SOLVER_VENV)
        binds = spec["spec"]["apptainer"]["binds"]
        self.assertEqual(len(binds), len(base["spec"]["apptainer"]["binds"]) + 2)
        self.assertEqual(binds[-2], f"{gate}:{gate}:ro")
        self.assertEqual(binds[-1], f"{self.SOLVER_VENV}:{self.SOLVER_VENV}:ro")
        env = spec["spec"]["apptainer"]["env"]
        self.assertIn("CLEW_GATE_CLI", env)
        self.assertIn("SOLVER_PYTHON", env)

    def test_solver_venv_subject_to_mount_discipline(self):
        """The solver-venv source goes through assert_safe_bind_set with the
        other bind sources — an oracle-shaped path must be rejected."""
        with self.assertRaises(GUARD.MountDisciplineError):
            self._build(solver_venv=Path("/opt/oracles/solver-venv"))

    def test_solver_venv_yaml_roundtrip(self):
        """Both the bind and the env survive ``yaml.safe_load`` so the
        emitted YAML parses back to exactly what SAC will see."""
        spec, _ = self._build(solver_venv=self.SOLVER_VENV)
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml  # type: ignore
        except ImportError:
            self.skipTest("PyYAML not available for roundtrip check")
        parsed = yaml.safe_load(rendered)
        binds = parsed["spec"]["apptainer"]["binds"]
        self.assertIn(f"{self.SOLVER_VENV}:{self.SOLVER_VENV}:ro", binds)
        env = parsed["spec"]["apptainer"]["env"]
        self.assertEqual(env["SOLVER_PYTHON"], f"{self.SOLVER_VENV}/bin/python")
        self.assertEqual(env["MPLCONFIGDIR"], "/workdir/.mplconfig")


class TestGenerateCliSolverVenv(unittest.TestCase):
    """CLI-level: --solver-venv flag + $CLEW_SOLVER_VENV env fallback both
    produce the identity ro bind AND the SOLVER_PYTHON apptainer env in the
    rendered spec.yaml; neither → both absent (back-compat)."""

    SOLVER_VENV = "/data/gpfs/projects/punim0264/ywatanabe/solver-venv"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        for rel in [
            "data/cohort_a_corebench/src/inputs_extracted/input-7038571",
            "data/cohort_a_corebench/src/benchmark",
            "scripts/cohorts/_shared/prompts",
            "runs/cohort_a",
        ]:
            (self.repo / rel).mkdir(parents=True, exist_ok=True)
        prompt_tmpl_path = self.repo / "scripts/cohorts/_shared/prompt.tmpl"
        prompt_tmpl_path.write_text(
            "capsule={{CAPSULE_ID}} cohort={{COHORT}} "
            "bench={{BENCHMARK}}\n{{QUESTION_FILES_BLOCK}}\n"
        )
        self.sif = Path(self.tmp.name) / "fake.sif"
        self.sif.write_bytes(b"\x00")

    def _run_generate(self, extra_args, env_overrides=None):
        import subprocess

        out_dir = Path(self.tmp.name) / "agents"
        env = child_env()
        if env_overrides:
            env.update(env_overrides)
        argv = (
            [
                sys.executable,  # the test interpreter (the pinned test env), not the solver image venv
                str(SPEC_DIR / "generate.py"),
                "--cohort",
                "A",
                "--capsule",
                "capsule-001",
                "--repo-root",
                str(self.repo),
                "--sif",
                str(self.sif),
                "--out-dir",
                str(out_dir),
            ]
            + extra_args
        )
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env)
        return r, out_dir / "clew-cohort-a-scitex-capsule-001" / "spec.yaml"

    def test_cli_flag_emits_bind_and_env(self):
        r, spec_yaml = self._run_generate(["--solver-venv", self.SOLVER_VENV])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(f"{self.SOLVER_VENV}:{self.SOLVER_VENV}:ro", text)
        self.assertIn(f"SOLVER_PYTHON: {self.SOLVER_VENV}/bin/python", text)

    def test_env_fallback_emits_bind_and_env(self):
        r, spec_yaml = self._run_generate(
            [], env_overrides={"CLEW_SOLVER_VENV": self.SOLVER_VENV}
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(f"{self.SOLVER_VENV}:{self.SOLVER_VENV}:ro", text)
        self.assertIn(f"{self.SOLVER_VENV}/bin/python", text)

    def test_cli_flag_wins_over_env(self):
        env_venv = "/env/path/solver-venv"
        cli_venv = "/cli/path/solver-venv"
        r, spec_yaml = self._run_generate(
            ["--solver-venv", cli_venv],
            env_overrides={"CLEW_SOLVER_VENV": env_venv},
        )
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertIn(cli_venv, text)
        self.assertNotIn(env_venv, text)

    def test_neither_omits_bind_and_env(self):
        """Back-compat: no flag, no env → no solver-venv bind, no
        SOLVER_PYTHON env in the rendered YAML."""
        r, spec_yaml = self._run_generate([])
        self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
        text = spec_yaml.read_text()
        self.assertNotIn("SOLVER_PYTHON", text)
        self.assertNotIn("solver-venv", text)


class TestEmitYaml(_SpecHarness):
    def test_yaml_roundtrips_through_safe_load(self):
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
        )
        rendered = EMIT.emit_yaml(spec)
        try:
            import yaml  # type: ignore
        except ImportError:
            self.skipTest("PyYAML not available for round-trip check")
        parsed = yaml.safe_load(rendered)
        self.assertEqual(parsed["apiVersion"], "scitex-agent-container/v3")
        self.assertEqual(parsed["spec"]["claude"]["model"], "haiku")
        # 6 base binds (updated 2026-11-18): input, prompts, workdir,
        # workdir identity, .opt-tmp (#112), sessions.
        self.assertEqual(len(parsed["spec"]["apptainer"]["binds"]), 6)

    def test_account_hint_present_as_comment(self):
        """Operator-requested 2026-05-25: surface spec.claude.account as
        a discoverable commented hint in the rendered YAML so the
        operator sees exactly where to flip on multi-account 429
        distribution. The comment must NOT alter the active spec
        (parsed model is still 'haiku', account at SAC's empty default).
        """
        cohort = CFG.get_cohort("A")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs/cohort_a",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
        )
        rendered = EMIT.emit_yaml(spec)
        # Comment line is present in the text
        self.assertIn("# account: ", rendered)
        self.assertIn("v0.20.0", rendered)
        # ... and is positioned right after the active model: line
        lines = rendered.splitlines()
        model_idx = next(
            i for i, ln in enumerate(lines) if ln.strip().startswith("model:")
        )
        # The next non-empty line should start with `#` (the hint block)
        next_non_empty = next(ln for ln in lines[model_idx + 1 :] if ln.strip())
        self.assertTrue(
            next_non_empty.lstrip().startswith("#"),
            f"expected comment after model:, got {next_non_empty!r}",
        )
        # Parser ignores comments → active spec unchanged
        try:
            import yaml  # type: ignore
        except ImportError:
            self.skipTest("PyYAML not available for parser-ignores-comment check")
        parsed = yaml.safe_load(rendered)
        self.assertEqual(parsed["spec"]["claude"]["model"], "haiku")
        # SAC 0.39.3 requires the key; it stays at the empty default.
        self.assertEqual(parsed["spec"]["claude"]["account"], "")


# ---------------------------------------------------------------------------
# Live `sac agents check` smoke (skip if sac binary not on PATH)
# ---------------------------------------------------------------------------


class TestLiveSacAgentsCheck(_SpecHarness):
    def setUp(self):
        super().setUp()
        import shutil

        # the pinned test env carries SAC (requirements-dev.in); prefer it
        # over whatever `sac` the host PATH resolves
        pinned = Path(sys.executable).parent / "sac"
        self.sac_bin = (
            str(pinned)
            if pinned.is_file()
            else (shutil.which("sac") or "/opt/venv-sac/bin/sac")
        )
        if not Path(self.sac_bin).is_file():
            self.skipTest("sac binary not visible from test env")

    def _write_one_spec(self, cohort_letter, capsule_id, out_root):
        cohort = CFG.get_cohort(cohort_letter)
        spec, name = EMIT.build_spec(
            cohort=cohort,
            capsule_id=capsule_id,
            repo_root=self.repo,
            sif_path=self.sif,
            runs_root=self.repo / "runs" / f"cohort_{cohort.letter.lower()}",
            prompts_dir=self.repo / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl,
            claude_model="haiku",
        )
        rendered = EMIT.emit_yaml(spec)
        agent_dir = out_root / name
        agent_dir.mkdir(parents=True, exist_ok=True)
        # SAC v0.21+ resolve_config expects the fixed name `spec.yaml`
        # under the per-agent dir (dir-as-SSoT). Mirror that here so the
        # test helper matches the production generate.py output shape.
        spec_path = agent_dir / "spec.yaml"
        spec_path.write_text(rendered)
        return spec_path

    def test_each_cohort_passes_v3_schema(self):
        """`sac agents check` is allowed to fail at the runtime probe
        (apptainer not found inside the SAC SIF). The schema check
        must pass — i.e. no `spec.X must be Y` validation errors.
        """
        import subprocess

        agents_root = self.repo / ".scitex/agent-container/agents"
        for letter, cap in [
            ("A", "capsule-001"),
            ("B", "capsule-001"),  # for_solver ids (573c9fd / 7dad3c2)
            ("C", "capsule-001"),
        ]:
            with self.subTest(cohort=letter, capsule=cap):
                spec_path = self._write_one_spec(letter, cap, agents_root)
                r = subprocess.run(
                    [self.sac_bin, "agents", "check", str(spec_path)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    env=child_env(),
                )
                # Combined output (sac emits some checks to stderr).
                blob = (r.stdout or "") + (r.stderr or "")
                # Schema-level rejections look like "spec.<field> must be"
                # or "spec.<field> is no longer accepted" — fail loud if
                # any appear.
                self.assertNotIn("must be", blob, f"schema reject: {blob}")
                self.assertNotIn(
                    "is no longer accepted", blob, f"schema reject: {blob}"
                )
                self.assertNotIn("not allowed", blob, f"schema reject: {blob}")


# ---------------------------------------------------------------------------
# generate.py CLI — pin the SAC-resolvable output filename
# ---------------------------------------------------------------------------


class TestGenerateCliWritesSpecYaml(unittest.TestCase):
    """Pin generate.py to write ``<agent_dir>/spec.yaml`` exactly.

    Regression for the 2026-06-02 cohort-A SAC-from-SAC smoke: the
    older `<agent_name>.yaml` filename caused SAC v0.21+ to raise
    FileNotFoundError on ``sac agents start <agent_name>`` because
    ``config/_resolve.py`` only searches for ``spec.yaml``. The fix
    moved the SSoT to the directory name and pinned the file name.
    """

    def test_generate_cli_emits_spec_yaml(self):
        import subprocess

        repo_root = REPO_ROOT
        generate_py = SPEC_DIR / "generate.py"
        capsule_id = "capsule-001"
        agent_name = f"clew-cohort-a-scitex-{capsule_id}"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "agents"
            r = subprocess.run(
                [
                    sys.executable,  # the test interpreter (the pinned test env), not the solver image venv
                    str(generate_py),
                    "--cohort",
                    "A",
                    "--capsule",
                    capsule_id,
                    "--repo-root",
                    str(repo_root),
                    "--sif",
                    "/tmp/nonexistent.sif",
                    "--out-dir",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                env=child_env(),
            )
            self.assertEqual(
                r.returncode,
                0,
                f"generate.py failed: stdout={r.stdout!r} stderr={r.stderr!r}",
            )
            agent_dir = out_dir / agent_name
            spec_yaml = agent_dir / "spec.yaml"
            legacy_yaml = agent_dir / f"{agent_name}.yaml"
            self.assertTrue(
                spec_yaml.exists(),
                f"expected {spec_yaml} to exist; agent_dir contents: "
                f"{list(agent_dir.iterdir()) if agent_dir.exists() else 'no dir'}",
            )
            self.assertFalse(
                legacy_yaml.exists(),
                f"legacy filename {legacy_yaml} must NOT be written — SAC "
                f"v0.21+ resolve_config only finds spec.yaml.",
            )
            # And the emitted content must be a valid v3 spec on quick check.
            text = spec_yaml.read_text()
            self.assertIn("apiVersion: scitex-agent-container/v3", text)
            self.assertIn(f"capsule: {capsule_id}", text)


# ---------------------------------------------------------------------------
# Host-vs-SIF bind-source root — regression for capsule-0201225 silent
# FATAL (2026-06-03)
# ---------------------------------------------------------------------------


class TestHostRepoRootBindSources(unittest.TestCase):
    """Pin the ``--host-repo-root`` separation.

    Bind sources in the emitted spec MUST be prefixed with the host
    root, not the SIF-local ``--repo-root``. Failing this caused the
    capsule-0201225 silent FATAL on 2026-06-03: SIF-local ``/work``
    binds were passed verbatim to the bare-host apptainer, which
    cannot see ``/work`` and FATAL'd before the SDK even started.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo-sif-view"
        (self.repo / "scripts/cohorts/_shared").mkdir(parents=True)
        (self.repo / "scripts/cohorts/_shared/prompts").mkdir()
        prompt_tmpl_path = self.repo / "scripts/cohorts/_shared/prompt.tmpl"
        prompt_tmpl_path.write_text(
            "capsule={{CAPSULE_ID}} cohort={{COHORT}} "
            "bench={{BENCHMARK}}\n{{QUESTION_FILES_BLOCK}}\n"
        )
        self.prompt_tmpl_path = prompt_tmpl_path
        self.sif = Path(self.tmp.name) / "fake.sif"
        self.sif.write_bytes(b"\x00")

    def test_build_spec_with_host_root_uses_it_for_bind_sources(self):
        """API-level: passing host_repo_root (via the repo_root arg in
        build_spec, since the emitter's `repo_root` IS the bind root —
        see _emit._resolve_paths docstring) should produce binds
        prefixed with that root, NOT the script's local repo path.
        """
        cohort = CFG.get_cohort("A")
        host_root = Path("/HOST/ywatanabe/proj/paper-scitex-clew")
        spec, _ = EMIT.build_spec(
            cohort=cohort,
            capsule_id="capsule-001",
            repo_root=host_root,
            sif_path=self.sif,
            runs_root=host_root / "runs/cohort_a",
            prompts_dir=host_root / "scripts/cohorts/_shared/prompts",
            prompt_tmpl=self.prompt_tmpl_path.read_text(),
        )
        binds = spec["spec"]["apptainer"]["binds"]
        # All 4 binds must be prefixed with the host root, NOT contain
        # any SIF-local /work or /home/agent prefix that would FATAL.
        # Only the bind SOURCE is a host path: the sessions bind's target
        # (/home/agent/.claude/projects, f814491) is container-side by design.
        for b in binds:
            src = b.split(":", 1)[0]
            self.assertTrue(
                src.startswith(str(host_root) + "/"),
                f"bind {b!r} not prefixed with host_root {host_root!r} — "
                "would FATAL bare-host apptainer",
            )
            self.assertNotIn("/work/", src, f"SIF-local /work leaked into bind {b!r}")
            self.assertNotIn(
                "/home/agent/", src, f"SIF-local /home/agent leaked into bind {b!r}"
            )

    def test_generate_cli_passes_host_repo_root_through(self):
        """CLI: --host-repo-root override emits binds prefixed with it."""
        import subprocess

        capsule_id = "capsule-001"
        sif_local_repo = self.repo
        host_root = Path("/HOST/ywatanabe/proj/paper-scitex-clew")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "agents"
            r = subprocess.run(
                [
                    sys.executable,  # the test interpreter (the pinned test env), not the solver image venv
                    str(SPEC_DIR / "generate.py"),
                    "--cohort",
                    "A",
                    "--capsule",
                    capsule_id,
                    "--repo-root",
                    str(sif_local_repo),
                    "--host-repo-root",
                    str(host_root),
                    "--sif",
                    str(self.sif),
                    "--out-dir",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                env=child_env(),
            )
            self.assertEqual(
                r.returncode,
                0,
                f"generate.py failed: stdout={r.stdout!r} stderr={r.stderr!r}",
            )
            spec_yaml = out_dir / f"clew-cohort-a-scitex-{capsule_id}" / "spec.yaml"
            text = spec_yaml.read_text()
            # Every bind source must be under host_root, never under
            # the SIF-local repo path.
            for line in text.splitlines():
                line = line.strip()
                if not line.startswith("- ") or ":/" not in line:
                    continue
                source = line[2:].split(":", 1)[0]
                self.assertTrue(
                    source.startswith(str(host_root)),
                    f"bind source {source!r} not under host_root "
                    f"{host_root!r}; line: {line!r}",
                )
                self.assertFalse(
                    source.startswith(str(sif_local_repo)),
                    f"bind source {source!r} leaked the SIF-local repo "
                    f"path {sif_local_repo!r} — would FATAL bare-host "
                    "apptainer",
                )

    def test_generate_cli_env_fallback_paper_scitex_clew_host_root(self):
        """CLI: without --host-repo-root, fall back to env var."""
        import subprocess

        capsule_id = "capsule-001"
        sif_local_repo = self.repo
        host_root = Path("/HOST/ywatanabe/proj/paper-scitex-clew")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "agents"
            env = child_env(extra={"PAPER_SCITEX_CLEW_HOST_ROOT": str(host_root)})
            r = subprocess.run(
                [
                    sys.executable,  # the test interpreter (the pinned test env), not the solver image venv
                    str(SPEC_DIR / "generate.py"),
                    "--cohort",
                    "A",
                    "--capsule",
                    capsule_id,
                    "--repo-root",
                    str(sif_local_repo),
                    "--sif",
                    str(self.sif),
                    "--out-dir",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
            spec_yaml = out_dir / f"clew-cohort-a-scitex-{capsule_id}" / "spec.yaml"
            text = spec_yaml.read_text()
            self.assertIn(
                str(host_root),
                text,
                "PAPER_SCITEX_CLEW_HOST_ROOT env did not "
                "propagate to emitted bind sources",
            )
            self.assertNotIn(
                str(sif_local_repo) + "/data",
                text,
                "SIF-local repo path leaked despite env "
                "PAPER_SCITEX_CLEW_HOST_ROOT being set",
            )

    def test_generate_cli_back_compat_no_host_root_uses_repo_root(self):
        """CLI: omitting both flag + env falls back to --repo-root.

        Back-compat for bare-host invocations where the SIF/host
        distinction does not exist.
        """
        import subprocess

        capsule_id = "capsule-001"
        repo_root = self.repo
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "agents"
            env = child_env()
            r = subprocess.run(
                [
                    sys.executable,  # the test interpreter (the pinned test env), not the solver image venv
                    str(SPEC_DIR / "generate.py"),
                    "--cohort",
                    "A",
                    "--capsule",
                    capsule_id,
                    "--repo-root",
                    str(repo_root),
                    "--sif",
                    str(self.sif),
                    "--out-dir",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            self.assertEqual(r.returncode, 0, f"generate.py failed: {r.stderr!r}")
            spec_yaml = out_dir / f"clew-cohort-a-scitex-{capsule_id}" / "spec.yaml"
            text = spec_yaml.read_text()
            # Bind sources reference repo_root (back-compat); the capsule
            # corpus root is the cohort's for_solver tree (_config SSoT).
            corpus = str(repo_root / CFG.get_cohort("A").capsule_root_rel)
            self.assertIn(corpus, text)


# ---------------------------------------------------------------------------
# generate._default_sif_path — child-capsule SIF derivation
#
# Cohort agents need `scitex` in /opt/venv-sac (per CLEW_EVAL_ADAPTER.md
# @stx.session / stx.io.save usage). `scitex` is baked into sac-scitex.sif,
# NOT sac-base.sif. So when the generator runs inside sac-base.sif (the
# common dev case), inheriting $SINGULARITY_CONTAINER verbatim would give
# every child capsule the wrong layer and the agent would die at
# `import scitex`. The default deliberately swaps to the sac-scitex sibling.
# ---------------------------------------------------------------------------


class TestDefaultSifPath(unittest.TestCase):
    def setUp(self):
        # Snapshot env so we can restore between cases. Each test sets
        # SINGULARITY_CONTAINER deliberately or unsets it.
        self._saved = os.environ.get("SINGULARITY_CONTAINER")

    def tearDown(self):
        if self._saved is None:
            os.environ.pop("SINGULARITY_CONTAINER", None)
        else:
            os.environ["SINGULARITY_CONTAINER"] = self._saved

    def test_sac_base_path_derives_sac_scitex_sibling(self):
        """The canonical case: generator runs in sac-base.sif, child
        capsule should run in sac-scitex.sif. String transform only —
        no filesystem touch (the path typically isn't resolvable from
        inside the SAC SIF anyway).
        """
        os.environ["SINGULARITY_CONTAINER"] = (
            "/home/op/.dotfiles/src/.scitex/agent-container/"
            "containers/sac-base/sac-base.sif"
        )
        got = GEN._default_sif_path()
        self.assertEqual(
            str(got),
            "/home/op/.dotfiles/src/.scitex/agent-container/"
            "containers/sac-scitex/sac-scitex.sif",
        )

    def test_already_on_sac_scitex_passes_through(self):
        """If the operator is already running the generator on
        sac-scitex.sif (e.g. a different shell), don't double-substitute.
        Pass the path through unchanged so they can keep iterating.
        """
        os.environ["SINGULARITY_CONTAINER"] = (
            "/srv/containers/sac-scitex/sac-scitex.sif"
        )
        got = GEN._default_sif_path()
        self.assertEqual(str(got), "/srv/containers/sac-scitex/sac-scitex.sif")

    def test_unrelated_custom_sif_passes_through(self):
        """Any path that doesn't match the sac-base layout is treated
        as 'operator knows what they're doing' — pass through. They
        can still override with --sif if they want.
        """
        os.environ["SINGULARITY_CONTAINER"] = "/opt/custom-images/my-pinned-v0.20.0.sif"
        got = GEN._default_sif_path()
        self.assertEqual(str(got), "/opt/custom-images/my-pinned-v0.20.0.sif")

    def test_sac_base_segment_but_different_filename_passes_through(self):
        """Guard against a partial-match false positive. If the path
        has /sac-base/ in it but the filename isn't sac-base.sif, the
        operator has a custom layout — pass through, don't mangle.
        """
        os.environ["SINGULARITY_CONTAINER"] = (
            "/opt/containers/sac-base/custom-build.sif"
        )
        got = GEN._default_sif_path()
        self.assertEqual(str(got), "/opt/containers/sac-base/custom-build.sif")

    def test_unset_env_raises(self):
        """If apptainer didn't set $SINGULARITY_CONTAINER (e.g. the
        generator is being invoked on a bare host outside any SIF),
        the operator must pass --sif explicitly. Don't silently guess.
        """
        os.environ.pop("SINGULARITY_CONTAINER", None)
        with self.assertRaises(RuntimeError) as ctx:
            GEN._default_sif_path()
        self.assertIn("SINGULARITY_CONTAINER", str(ctx.exception))


# ---------------------------------------------------------------------------
# PR #79 — prompt_plain.tmpl, the Q2 paired-arm "no-skill" baseline
#
# The plain template must:
#  - Carry exactly the same 4 placeholders the spec emitter substitutes
#    ({{CAPSULE_ID}}, {{COHORT}}, {{BENCHMARK}}, {{QUESTION_FILES_BLOCK}}),
#    so the same generate.py invocation works against either arm via
#    --prompt-tmpl.
#  - Carry the same DELIVERABLES contract (claims.json shape, DONE
#    marker, no-oracle constraint) so the verifier scores both arms
#    against the same rubric.
#  - NOT mention scitex / scitex_clew / @stx / CLEW_EVAL_ADAPTER.md.
#    The whole point is to baseline the agent without the SciTeX
#    playbook — any leakage would bias the comparison.
# ---------------------------------------------------------------------------

REAL_PROMPTS_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared"


class TestPromptPlainTemplate(unittest.TestCase):
    """Tests against the REAL prompt_plain.tmpl in the repo (not a
    temp-fixture stand-in), so the published template is the one
    under test.
    """

    @classmethod
    def setUpClass(cls):
        cls.path = REAL_PROMPTS_DIR / "prompt_plain.tmpl"
        if not cls.path.is_file():
            raise unittest.SkipTest(f"prompt_plain.tmpl not found at {cls.path}")
        cls.text = cls.path.read_text(encoding="utf-8")

    def test_plain_template_carries_required_placeholders(self):
        """{{SOURCE_TREE}} and {{OUTPUT_TREE}} are the placeholders the
        spec emitter is required to substitute in the current
        published template (operator brief msg 680, 2026-06-04 — the
        single Directory Structure tree was split into two sections,
        one under ## Source > ### Tree and one under ## Outputs >
        ### Tree).

        The substitution helper still accepts {{CAPSULE_ID}},
        {{COHORT}}, {{BENCHMARK}}, {{QUESTION_FILES_BLOCK}}, and the
        legacy composite {{DIRECTORY_TREE}} for back-compat with
        stub-prompt fixtures elsewhere; they just aren't in the
        published template anymore.
        """
        # v21+ (operator brief msg 701, 2026-06-04) uses per-bind
        # tree placeholders, one tree co-located with its
        # description under ### /bind subsections, instead of a
        # single multi-root tree under ### Tree.
        for tag in ("{{TREE_INPUT}}", "{{TREE_QUESTIONS}}", "{{TREE_WORKDIR}}"):
            self.assertIn(tag, self.text, f"missing placeholder {tag}")

    def test_plain_template_does_not_mention_scitex_or_clew(self):
        """The paired comparison only works if the plain arm does NOT
        leak SciTeX/Clew hints. Specific tokens that would bias the
        agent toward the SciTeX playbook are checked here; the test
        catches accidental copy-paste of scitex guidance into the
        plain template during a future edit.
        """
        forbidden = [
            "scitex",
            "SciTeX",
            "scitex_clew",
            "stx.io",
            "stx.plt",
            "stx.session",
            "@stx",
            "scitexification",
            "CLEW_EVAL_ADAPTER",
            "clew.add_claim",
            "clew.verify_claim",
            "validity gate",
            "validity-gate",
        ]
        # Both arms run the SAME submission gate (ffb3b13 / 428c5f6: only the
        # method block differs between arms); its fixed command path under
        # /workdir/.scitex is shared infrastructure, not SciTeX guidance.
        shared_gate_cmd = "python /workdir/.scitex/clew_submit.py /workdir"
        text = self.text.replace(shared_gate_cmd, "")
        for token in forbidden:
            self.assertNotIn(
                token,
                text,
                f"plain template must not reference '{token}' "
                "(would bias the paired comparison)",
            )

    def test_plain_template_substitution_runs_clean(self):
        """End-to-end: feed the real plain template through the
        emitter and confirm the substituted prompt has no leftover
        ``{{...}}`` markers, and DOES contain the multi-root
        Directory Structure section (so the substitution helper
        wired the {{DIRECTORY_TREE}} placeholder).

        The simplified template (operator brief msg 612) no longer
        references {{CAPSULE_ID}} / {{COHORT}} / {{BENCHMARK}} /
        {{QUESTION_FILES_BLOCK}}, so we don't assert their
        substituted values.

        Passing the host-side paths as None makes the multi-root
        tree renderer emit per-root placeholder markers — sufficient
        to confirm the {{DIRECTORY_TREE}} substitution happened
        without plumbing a real capsule fs.
        """
        cohort = CFG.get_cohort("A")
        stamped = EMIT._stamp_prompt(
            self.text,
            capsule_id="capsule-001",
            cohort=cohort,
            capsule_dir=None,
            questions_dir=None,
            prompts_dir=None,
            workdir=None,
        )
        self.assertNotIn("{{", stamped)
        self.assertNotIn("}}", stamped)
        # Directory Structure section is present (multi-root tree
        # rendered, even if all roots are None placeholders).
        self.assertIn("/input/", stamped)
        self.assertIn("/questions/", stamped)
        self.assertIn("/workdir/", stamped)


# ---------------------------------------------------------------------------
# generate._default_sif_path — env-unset canonical-fallback (PR for item 3
# of the cohort-infra hardening series, closes the 2026-06-06 wrapper retry
# #4 "could not auto-detect SIF path" failure mode at the source of truth).
# ---------------------------------------------------------------------------


class TestDefaultSifPathFallback(unittest.TestCase):
    """Walks the canonical SIF search list when SINGULARITY_CONTAINER unset."""

    def setUp(self):
        # Pristine env per test — no inherited SINGULARITY_CONTAINER or
        # CLEW_SIF_SEARCH_PATHS leaking in from the developer's shell.
        for k in ("SINGULARITY_CONTAINER", "CLEW_SIF_SEARCH_PATHS"):
            os.environ.pop(k, None)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)

    def test_env_set_passthrough_keeps_existing_behaviour(self):
        # Passthrough leg unchanged — set env to a path that doesn't
        # match the /sac-base/ derivation pattern; it must come back
        # untouched.
        sif = self.tmp / "custom-image.sif"
        os.environ["SINGULARITY_CONTAINER"] = str(sif)
        self.assertEqual(GEN._default_sif_path(), Path(str(sif)))

    def test_env_set_sac_base_derives_sac_scitex_sibling(self):
        # The sac-base -> sac-scitex string-transform leg unchanged.
        env = "/data/sac/containers/sac-base/sac-base.sif"
        os.environ["SINGULARITY_CONTAINER"] = env
        self.assertEqual(
            GEN._default_sif_path(),
            Path("/data/sac/containers/sac-scitex/sac-scitex.sif"),
        )

    def test_env_unset_walks_clew_search_paths_first_existing_wins(self):
        # CLEW_SIF_SEARCH_PATHS takes priority; first existing path wins;
        # later candidates are not tried even if they exist.
        missing = self.tmp / "missing.sif"
        first = self.tmp / "first.sif"
        first.write_bytes(b"")
        second = self.tmp / "second.sif"
        second.write_bytes(b"")
        os.environ["CLEW_SIF_SEARCH_PATHS"] = f"{missing}:{first}:{second}"
        self.assertEqual(GEN._default_sif_path(), first)

    def test_env_unset_no_candidates_exist_raises_with_full_list(self):
        # Override with paths that DEFINITELY don't exist, then assert
        # the error message includes every candidate so the operator
        # sees what we searched.
        ghost_a = self.tmp / "definitely-not-here-a.sif"
        ghost_b = self.tmp / "definitely-not-here-b.sif"
        os.environ["CLEW_SIF_SEARCH_PATHS"] = f"{ghost_a}:{ghost_b}"
        with self.assertRaises(RuntimeError) as ctx:
            GEN._default_sif_path()
        msg = str(ctx.exception)
        self.assertIn("could not auto-detect SIF path", msg)
        self.assertIn(str(ghost_a), msg)
        self.assertIn(str(ghost_b), msg)
        self.assertIn("CLEW_SIF_SEARCH_PATHS", msg)

    def test_env_unset_default_candidate_list_uses_username(self):
        # No CLEW_SIF_SEARCH_PATHS — the default-candidate list should
        # contain the canonical punim2354 path with $USER expanded.
        os.environ.pop("CLEW_SIF_SEARCH_PATHS", None)
        os.environ["USER"] = "testuser"
        candidates = GEN._default_sif_search_paths()
        self.assertTrue(
            any("punim2354/testuser" in str(c) for c in candidates),
            f"expected punim2354/testuser in candidate list; got "
            f"{[str(c) for c in candidates]}",
        )
        self.assertTrue(
            any("punim0264/testuser" in str(c) for c in candidates),
            f"expected punim0264/testuser in candidate list; got "
            f"{[str(c) for c in candidates]}",
        )


if __name__ == "__main__":
    unittest.main()

# EOF
